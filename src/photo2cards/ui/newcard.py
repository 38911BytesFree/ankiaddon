"""Asking how to turn an underlined passage into a card.

The passage the user selected becomes the card's answer and source. The only
open question is who writes the question: leave it blank and the provider
writes one, or type it and no request is made at all.
"""

from __future__ import annotations

from aqt import mw
from aqt.qt import (
    QColor,
    QDialog,
    QDialogButtonBox,
    QLabel,
    QLineEdit,
    QPainter,
    QPen,
    QPixmap,
    QPlainTextEdit,
    QRect,
    Qt,
    QVBoxLayout,
)

from ..core.anchors import box_to_pixel_rect
from ..core.models import TextBox


class NewCardDialog(QDialog):
    def __init__(self, passage: str, can_generate: bool, parent=None) -> None:
        super().__init__(parent or mw)
        self.setWindowTitle("New card from underline")
        self.resize(520, 260)
        self._can_generate = can_generate

        layout = QVBoxLayout(self)
        layout.addWidget(QLabel("Underlined text — this becomes the answer:"))

        shown = QPlainTextEdit(passage)
        shown.setReadOnly(True)
        shown.setMaximumHeight(110)
        layout.addWidget(shown)

        layout.addWidget(QLabel("Question:"))
        self.question_edit = QLineEdit()
        self.question_edit.setPlaceholderText(
            "Optional — leave blank and Gemini writes the question"
            if can_generate
            else "Type the question for this answer"
        )
        layout.addWidget(self.question_edit)

        hint = QLabel(
            "Gemini may shorten the answer to the part of the underlined text that "
            "answers its question. You can edit both in the table afterwards."
            if can_generate
            else "This backend cannot write questions, so type one yourself."
        )
        hint.setWordWrap(True)
        hint.setStyleSheet("color: gray; font-size: 11px;")
        layout.addWidget(hint)
        layout.addStretch(1)

        self.buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        layout.addWidget(self.buttons)

        self.question_edit.textChanged.connect(self._sync_ok)
        self._sync_ok()

    def _sync_ok(self) -> None:
        typed = bool(self.question().strip())
        ok = self.buttons.button(QDialogButtonBox.StandardButton.Ok)
        ok.setText("Add card" if typed else "Write question")
        ok.setEnabled(typed or self._can_generate)

    def question(self) -> str:
        return self.question_edit.text().strip()


def ask_new_card(passage: str, can_generate: bool, parent=None) -> str | None:
    """The question the user typed, `""` to have one written, or None if cancelled."""
    dialog = NewCardDialog(passage, can_generate, parent)
    if not dialog.exec():
        return None
    return dialog.question()


class NewCardImageDialog(QDialog):
    """Create a flashcard from an underlined/highlighted region on the photo."""

    def __init__(
        self,
        image_bytes: bytes,
        box: TextBox,
        *,
        is_line: bool,
        can_generate: bool,
        parent=None,
    ) -> None:
        super().__init__(parent or mw)
        self.setWindowTitle("New card from picture")
        self.resize(540, 360)
        self._can_generate = can_generate

        layout = QVBoxLayout(self)
        layout.addWidget(QLabel("Marked area on the picture:"))

        preview = QLabel()
        preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        preview.setMaximumHeight(160)
        pixmap = self._render_crop(image_bytes, box, is_line=is_line)
        if pixmap is not None:
            preview.setPixmap(
                pixmap.scaled(
                    500,
                    150,
                    Qt.AspectRatioMode.KeepAspectRatio,
                    Qt.TransformationMode.SmoothTransformation,
                )
            )
        else:
            preview.setText("(Preview unavailable)")
        layout.addWidget(preview)

        layout.addWidget(QLabel("Question:"))
        self.question_edit = QLineEdit()
        self.question_edit.setPlaceholderText(
            "Optional — leave blank and Gemini writes the question"
            if can_generate
            else "Type the question"
        )
        layout.addWidget(self.question_edit)

        layout.addWidget(QLabel("Answer:"))
        self.answer_edit = QLineEdit()
        self.answer_edit.setPlaceholderText(
            "Optional — leave blank and Gemini reads the underlined text"
            if can_generate
            else "Type the answer from the underlined region"
        )
        layout.addWidget(self.answer_edit)

        hint = QLabel(
            "Leave both blank to let Gemini read the marked region and write the card, "
            "or fill in both to add immediately without an API request."
            if can_generate
            else "This backend cannot read marked image regions, "
            "so type both question and answer."
        )
        hint.setWordWrap(True)
        hint.setStyleSheet("color: gray; font-size: 11px;")
        layout.addWidget(hint)
        layout.addStretch(1)

        self.buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        layout.addWidget(self.buttons)

        self.question_edit.textChanged.connect(self._sync_ok)
        self.answer_edit.textChanged.connect(self._sync_ok)
        self._sync_ok()

    @staticmethod
    def _render_crop(image_bytes: bytes, box: TextBox, *, is_line: bool) -> QPixmap | None:
        source = QPixmap()
        if not image_bytes or not source.loadFromData(image_bytes):
            return None

        w_img, h_img = source.width(), source.height()
        x, y, w, h = box_to_pixel_rect(box, w_img, h_img)

        painted = source.copy()
        painter = QPainter(painted)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        stroke = max(3.0, min(w_img, h_img) * 0.004)
        pen = QPen(QColor(229, 57, 53), stroke)
        painter.setPen(pen)
        painter.fillRect(
            int(round(x)),
            int(round(y)),
            int(round(w)),
            int(round(h)),
            QColor(229, 57, 53, 35),
        )
        if is_line:
            y_line = int(round(y + h))
            painter.drawLine(int(round(x)), y_line, int(round(x + w)), y_line)
        else:
            painter.drawRect(int(round(x)), int(round(y)), int(round(w)), int(round(h)))
        painter.end()

        pad_x = max(40, int(round(w * 0.25)))
        pad_y = max(32, int(round(h * 0.8)))
        cx = max(0, int(round(x)) - pad_x)
        cy = max(0, int(round(y)) - pad_y)
        cw = min(w_img - cx, int(round(w)) + 2 * pad_x)
        ch = min(h_img - cy, int(round(h)) + 2 * pad_y)
        return painted.copy(QRect(cx, cy, max(1, cw), max(1, ch)))

    def _sync_ok(self) -> None:
        q = self.question_edit.text().strip()
        a = self.answer_edit.text().strip()
        ok = self.buttons.button(QDialogButtonBox.StandardButton.Ok)
        if q and a:
            ok.setText("Add card")
            ok.setEnabled(True)
        elif self._can_generate:
            ok.setText("Extract answer" if q else "Write card")
            ok.setEnabled(True)
        else:
            ok.setText("Add card")
            ok.setEnabled(False)

    def values(self) -> tuple[str, str]:
        return self.question_edit.text().strip(), self.answer_edit.text().strip()


def ask_new_card_from_image(
    image_bytes: bytes,
    box: TextBox,
    *,
    is_line: bool,
    can_generate: bool,
    parent=None,
) -> tuple[str, str] | None:
    """Return `(question, answer)` (empty fields let AI fill them), or None if cancelled."""
    dialog = NewCardImageDialog(
        image_bytes,
        box,
        is_line=is_line,
        can_generate=can_generate,
        parent=parent,
    )
    if not dialog.exec():
        return None
    return dialog.values()
