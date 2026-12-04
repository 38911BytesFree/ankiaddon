"""Dockable AI study chat window synced to the active card in Anki's reviewer."""

from __future__ import annotations

import html
import os
import threading

from aqt import gui_hooks, mw
from aqt.qt import (
    QCheckBox,
    QDockWidget,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QPushButton,
    Qt,
    QTextBrowser,
    QTextCursor,
    QVBoxLayout,
    QWidget,
    pyqtSignal,
)

from ..core.chat import (
    clean_card_html,
    extract_image_filenames,
    format_card_preview,
    markdown_to_html,
)
from ..core.errors import Photo2CardsError
from ..core.models import CardContext, ChatMessage
from .ops import chat_in_background

_DOCK_OBJECT_NAME = "photo2cards_card_chat_dock"
_MAX_IMAGE_PATHS = 3

_dock_instance: CardChatDock | None = None
_hooks_registered = False


def build_card_context(card, *, answer_shown: bool) -> CardContext | None:
    """Snapshot an Anki card into a pure-Python `CardContext`."""
    if card is None or mw.col is None:
        return None

    deck_name = ""
    deck_summary = ""
    try:
        deck_name = mw.col.decks.name(card.did)
        deck = mw.col.decks.get(card.did)
        if deck:
            deck_summary = clean_card_html(deck.get("desc", ""))
    except Exception:  # noqa: BLE001
        deck_name = ""
        deck_summary = ""

    note = card.note()
    notetype = note.note_type()
    notetype_name = str(notetype["name"]) if notetype and "name" in notetype else ""
    tags = list(note.tags)
    fields = list(note.items())

    question_html = card.question()
    answer_html = card.answer() if answer_shown else ""

    image_paths: list[str] = []
    try:
        media_dir = os.path.realpath(mw.col.media.dir())
    except Exception:  # noqa: BLE001
        media_dir = ""

    if media_dir:
        combined_html = question_html + ("\n" + answer_html if answer_html else "")
        for name in extract_image_filenames(combined_html):
            candidate = os.path.realpath(os.path.join(media_dir, name))
            try:
                within_media = os.path.commonpath([media_dir, candidate]) == media_dir
            except ValueError:
                within_media = False
            if within_media and os.path.isfile(candidate):
                image_paths.append(candidate)
                if len(image_paths) >= _MAX_IMAGE_PATHS:
                    break

    return CardContext(
        card_id=int(card.id),
        note_id=int(note.id),
        deck_name=deck_name,
        deck_summary=deck_summary,
        notetype_name=notetype_name,
        tags=tags,
        fields=fields,
        question_html=question_html,
        answer_html=answer_html,
        answer_shown=answer_shown,
        image_paths=image_paths,
    )


class _ChatInput(QPlainTextEdit):
    """Multi-line chat composer: Enter sends, Shift+Enter adds a newline, Esc blurs."""

    submit_requested = pyqtSignal()
    escape_requested = pyqtSignal()

    def keyPressEvent(self, event) -> None:  # noqa: N802 — Qt override
        key = event.key()
        mods = event.modifiers()
        if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and not (
            mods & Qt.KeyboardModifier.ShiftModifier
        ):
            event.accept()
            self.submit_requested.emit()
            return
        if key == Qt.Key.Key_Escape:
            event.accept()
            self.escape_requested.emit()
            return
        super().keyPressEvent(event)


class CardChatDock(QDockWidget):
    """Side panel for chatting with Gemini about the card currently under review."""

    def __init__(self, parent=None) -> None:
        super().__init__("Card Chat — Photo to Flashcards", parent or mw)
        self.setObjectName(_DOCK_OBJECT_NAME)
        self.setAllowedAreas(
            Qt.DockWidgetArea.LeftDockWidgetArea
            | Qt.DockWidgetArea.RightDockWidgetArea
            | Qt.DockWidgetArea.BottomDockWidgetArea
        )

        self._context: CardContext | None = None
        #: Display items: (kind, text) where kind in {"user", "model", "divider", "error"}.
        self._history: list[tuple[str, str]] = []
        self._request_seq = 0
        self._active_cancel: threading.Event | None = None
        self._pending = False

        container = QWidget(self)
        root = QVBoxLayout(container)
        root.setContentsMargins(8, 8, 8, 8)
        root.setSpacing(6)

        # --- Card context banner -------------------------------------------
        banner = QFrame(container)
        banner.setFrameShape(QFrame.Shape.StyledPanel)
        banner_layout = QVBoxLayout(banner)
        banner_layout.setContentsMargins(8, 6, 8, 6)
        banner_layout.setSpacing(4)

        self.card_label = QLabel()
        self.card_label.setWordWrap(True)
        banner_layout.addWidget(self.card_label)

        controls = QHBoxLayout()
        controls.setContentsMargins(0, 0, 0, 0)
        self.state_label = QLabel()
        self.state_label.setStyleSheet("color: gray; font-size: 11px;")
        controls.addWidget(self.state_label, 1)

        self.keep_thread_check = QCheckBox("Keep thread")
        self.keep_thread_check.setToolTip(
            "Keep conversation history when moving to the next card.\n"
            "Unchecked starts a fresh chat for each card."
        )
        controls.addWidget(self.keep_thread_check)

        self.clear_btn = QPushButton("Clear")
        self.clear_btn.setToolTip("Clear chat history")
        self.clear_btn.clicked.connect(self.clear_chat)
        controls.addWidget(self.clear_btn)

        banner_layout.addLayout(controls)
        root.addWidget(banner)

        # --- Transcript ----------------------------------------------------
        self.transcript = QTextBrowser(container)
        self.transcript.setOpenExternalLinks(True)
        self.transcript.setReadOnly(True)
        root.addWidget(self.transcript, 1)

        # --- Composer ------------------------------------------------------
        composer = QHBoxLayout()
        composer.setSpacing(6)

        self.input_box = _ChatInput(container)
        self.input_box.setPlaceholderText(
            "Ask about this card… (Enter to send, Shift+Enter for newline, Esc for card)"
        )
        self.input_box.setMinimumHeight(48)
        self.input_box.setMaximumHeight(92)
        self.input_box.submit_requested.connect(self._on_send_or_stop)
        self.input_box.escape_requested.connect(self._return_focus_to_reviewer)
        composer.addWidget(self.input_box, 1)

        self.send_btn = QPushButton("Send")
        self.send_btn.setMinimumHeight(48)
        self.send_btn.clicked.connect(self._on_send_or_stop)
        composer.addWidget(self.send_btn)

        root.addLayout(composer)
        self.setWidget(container)

        self._refresh_banner()
        self._render_transcript()

    # ------------------------------------------------------------------ #
    # Card lifecycle
    # ------------------------------------------------------------------ #

    def set_card(self, card, *, answer_shown: bool) -> None:
        new_ctx = build_card_context(card, answer_shown=answer_shown)
        if new_ctx is None:
            self.clear_card()
            return

        same_review_turn = (
            self._context is not None
            and new_ctx.card_id == self._context.card_id
            and not (self._context.answer_shown and not answer_shown)
        )
        if same_review_turn:
            self._context = new_ctx
            self._refresh_banner()
            return

        self._cancel_pending()
        self._context = new_ctx

        has_turns = any(kind in ("user", "model") for kind, _ in self._history)
        if self.keep_thread_check.isChecked() and has_turns:
            self._history.append(("divider", f"Card: {format_card_preview(new_ctx, 56)}"))
        else:
            self._history.clear()

        self._refresh_banner()
        self._render_transcript()

    def clear_card(self) -> None:
        self._cancel_pending()
        self._context = None
        if not self.keep_thread_check.isChecked():
            self._history.clear()
        self._refresh_banner()
        self._render_transcript()

    def sync_from_reviewer(self) -> None:
        reviewer = getattr(mw, "reviewer", None)
        card = getattr(reviewer, "card", None) if reviewer is not None else None
        if card is not None and getattr(mw, "state", "") == "review":
            shown = getattr(reviewer, "state", "") == "answer"
            self.set_card(card, answer_shown=shown)
        else:
            self.clear_card()

    def clear_chat(self) -> None:
        self._cancel_pending()
        self._history.clear()
        self._render_transcript()

    def focus_input(self) -> None:
        self.input_box.setFocus()

    # ------------------------------------------------------------------ #
    # Sending / receiving
    # ------------------------------------------------------------------ #

    def _on_send_or_stop(self) -> None:
        if self._pending:
            self._cancel_pending()
            self._render_transcript()
            return
        self._send_message()

    def _send_message(self) -> None:
        text = self.input_box.toPlainText().strip()
        if not text:
            return

        self.input_box.clear()
        self._history.append(("user", text))

        api_messages = [
            ChatMessage(role=kind, text=body)
            for kind, body in self._history
            if kind in ("user", "model")
        ]

        self._request_seq += 1
        req_id = self._request_seq
        cancel_event = threading.Event()
        self._active_cancel = cancel_event
        self._set_pending(True)
        self._render_transcript()

        def on_done(reply: str) -> None:
            if req_id != self._request_seq:
                return
            self._active_cancel = None
            self._set_pending(False)
            self._history.append(("model", reply.strip()))
            self._render_transcript()

        def on_error(exc: Exception) -> None:
            if req_id != self._request_seq:
                return
            self._active_cancel = None
            self._set_pending(False)
            if isinstance(exc, InterruptedError):
                self._render_transcript()
                return
            msg = str(exc) if isinstance(exc, Photo2CardsError) else f"Unexpected error: {exc}"
            self._history.append(("error", msg))
            self._render_transcript()

        chat_in_background(
            api_messages,
            self._context,
            on_done,
            on_error,
            should_cancel=cancel_event.is_set,
            parent=self,
        )

    def _cancel_pending(self) -> None:
        if self._active_cancel is not None:
            self._active_cancel.set()
            self._active_cancel = None
        if self._pending:
            self._request_seq += 1
            self._set_pending(False)

    def _set_pending(self, pending: bool) -> None:
        self._pending = pending
        self.send_btn.setText("Stop" if pending else "Send")
        self.input_box.setReadOnly(pending)

    def _return_focus_to_reviewer(self) -> None:
        web = getattr(mw, "web", None)
        if web is not None:
            web.setFocus()

    # ------------------------------------------------------------------ #
    # Rendering
    # ------------------------------------------------------------------ #

    def _refresh_banner(self) -> None:
        if self._context is None:
            self.card_label.setText("<b>No card active</b>")
            self.state_label.setText(
                "Start reviewing a deck to attach card context automatically."
            )
            return

        preview = html.escape(format_card_preview(self._context, 90))
        self.card_label.setText(f"<b>Card:</b> {preview}")

        parts: list[str] = []
        if self._context.deck_name:
            parts.append(self._context.deck_name)
        parts.append("Front + Back" if self._context.answer_shown else "Front only")
        if self._context.image_paths:
            n_img = min(len(self._context.image_paths), _MAX_IMAGE_PATHS)
            parts.append(f"{n_img} image" + ("" if n_img == 1 else "s"))
        self.state_label.setText(" · ".join(parts))

    def _render_transcript(self) -> None:
        if not self._history and not self._pending:
            if self._context is None:
                placeholder = (
                    "<p style='color:gray'>Open a card in the reviewer, then ask any "
                    "question here. Your current card's content is included automatically.</p>"
                )
            else:
                placeholder = (
                    "<p style='color:gray'>Ask anything about this card — e.g. "
                    "<i>“Explain this simply”</i>, <i>“Give me a hint”</i>, or "
                    "<i>“Why does this happen?”</i>.</p>"
                )
            self.transcript.setHtml(placeholder)
            return

        chunks: list[str] = []
        for kind, text in self._history:
            if kind == "user":
                body = html.escape(text).replace("\n", "<br>")
                chunks.append(
                    "<div style='background-color:rgba(90,140,235,0.14); "
                    "padding:6px 8px; margin:4px 0; border-radius:6px;'>"
                    "<div style='font-size:11px; color:gray; margin-bottom:2px;'>"
                    "<b>You</b></div>"
                    f"<div>{body}</div></div>"
                )
            elif kind == "model":
                body = markdown_to_html(text)
                chunks.append(
                    "<div style='background-color:rgba(128,128,128,0.11); "
                    "padding:6px 8px; margin:4px 0; border-radius:6px;'>"
                    "<div style='font-size:11px; color:gray; margin-bottom:2px;'>"
                    "<b>Gemini</b></div>"
                    f"<div>{body}</div></div>"
                )
            elif kind == "divider":
                chunks.append(
                    "<div style='text-align:center; color:gray; font-size:11px; "
                    f"margin:8px 0;'>— {html.escape(text)} —</div>"
                )
            elif kind == "error":
                body = html.escape(text).replace("\n", "<br>")
                chunks.append(
                    "<div style='background-color:rgba(220,70,70,0.16); "
                    "padding:6px 8px; margin:4px 0; border-radius:6px;'>"
                    "<div style='font-size:11px; margin-bottom:2px;'>"
                    "<b>Error</b></div>"
                    f"<div>{body}</div></div>"
                )

        if self._pending:
            chunks.append(
                "<p style='color:gray; font-style:italic; margin:6px 4px;'>"
                "Thinking…</p>"
            )

        self.transcript.setHtml("".join(chunks))
        cursor = self.transcript.textCursor()
        cursor.movePosition(QTextCursor.MoveOperation.End)
        self.transcript.setTextCursor(cursor)


def get_chat_dock() -> CardChatDock:
    """Return the singleton `CardChatDock`, creating and docking it on first call."""
    global _dock_instance
    if _dock_instance is None:
        _dock_instance = CardChatDock(mw)
        mw.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, _dock_instance)
        _dock_instance.hide()
    return _dock_instance


def toggle_chat_dock(checked: bool | None = None) -> CardChatDock:
    """Show/hide the card chat dock and sync the active reviewer card when shown."""
    dock = get_chat_dock()
    show = (not dock.isVisible()) if checked is None else bool(checked)
    if show:
        dock.sync_from_reviewer()
        dock.show()
        dock.raise_()
        dock.focus_input()
    else:
        dock.hide()
    return dock


def _on_show_question(card) -> None:
    if _dock_instance is not None:
        _dock_instance.set_card(card, answer_shown=False)


def _on_show_answer(card) -> None:
    if _dock_instance is not None:
        _dock_instance.set_card(card, answer_shown=True)


def _on_reviewer_end() -> None:
    if _dock_instance is not None:
        _dock_instance.clear_card()


def register_chat_hooks() -> None:
    """Attach Anki reviewer lifecycle hooks once."""
    global _hooks_registered
    if _hooks_registered:
        return
    gui_hooks.reviewer_did_show_question.append(_on_show_question)
    gui_hooks.reviewer_did_show_answer.append(_on_show_answer)
    gui_hooks.reviewer_will_end.append(_on_reviewer_end)
    _hooks_registered = True
