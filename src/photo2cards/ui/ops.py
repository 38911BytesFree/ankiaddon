"""Background work and collection writes.

Anki's UI is single-threaded; a blocking HTTPS call on the main thread freezes
the whole app. Everything network-bound goes through QueryOp, and every write to
the collection goes through CollectionOp so it lands in the undo history.
"""

from __future__ import annotations

import contextlib
import html
import os
from dataclasses import dataclass, replace

from anki.collection import Collection, OpChanges, SearchNode
from aqt import mw
from aqt.operations import CollectionOp, QueryOp

from ..core.dedupe import normalize, normalize_plain
from ..core.errors import Photo2CardsError
from ..core.imaging import annotate_image_region, load_image_file
from ..core.mathfmt import dollars_to_mathjax
from ..core.models import (
    Card,
    CardContext,
    ChatMessage,
    GenerationResult,
    SourceImage,
    TextBox,
)
from ..core.provider import build_provider
from ..core.ratelimit import RateLimiter
from ..core.render import append_deck_summary, build_back_field
from .store import get_config


@dataclass
class PendingAdd:
    """An approved card that will become a new note."""

    card: Card
    source: SourceImage | None


@dataclass
class PendingUpdate:
    """An approved card that will overwrite the back of a note already in the deck."""

    note_id: int
    card: Card
    source: SourceImage | None


def generate_in_background(
    images: list[SourceImage] | list[str] | list[SourceImage | str],
    deck_hint: str,
    on_done,
    parent=None,
) -> None:
    """Run generation off the main thread, then hand results to `on_done`.

    Accepts either pre-loaded `SourceImage` instances or file paths (`str`).
    Paths are loaded and downscaled in the background thread to keep the UI responsive.
    Per-image failures are collected into the results rather than raised, so one
    unreadable photo in a batch of ten doesn't discard the other nine. Only
    setup-level failures (bad config, no key) reach the failure handler.
    """
    config = get_config()
    provider = build_provider(config)  # raises ConfigError early, before any work
    limiter = RateLimiter(int(config.get("requests_per_minute", 15)))

    def work(_col) -> tuple[list[GenerationResult], str]:
        results: list[GenerationResult] = []
        total = len(images)

        for index, item in enumerate(images, start=1):
            mw.taskman.run_on_main(
                lambda i=index, t=total: mw.progress.update(
                    label=f"Reading image {i} of {t}…", value=i - 1, max=t
                )
            )

            if mw.progress.want_cancel():
                break

            path = (
                item
                if isinstance(item, str)
                else (item.original_path if not item.data and item.original_path else None)
            )
            if path:
                try:
                    data, mime = load_image_file(
                        path,
                        max_edge=int(config.get("max_image_edge", 1600)),
                        quality=int(config.get("jpeg_quality", 85)),
                    )
                    image = SourceImage(data=data, mime_type=mime, original_path=path)
                except Exception as exc:  # noqa: BLE001
                    results.append(
                        GenerationResult(
                            source=SourceImage(data=b"", mime_type="", original_path=path),
                            error=f"Could not load image: {exc}",
                        )
                    )
                    continue
            else:
                image = item

            if not image.data:
                results.append(
                    GenerationResult(
                        source=image,
                        error="Cannot generate cards: image data is empty.",
                    )
                )
                continue

            try:
                limiter.acquire(should_cancel=lambda: mw.progress.want_cancel())
            except InterruptedError:
                break

            if mw.progress.want_cancel():
                break

            try:
                reading = provider.read_page(
                    image, deck_hint, should_cancel=lambda: mw.progress.want_cancel()
                )
                results.append(
                    GenerationResult(
                        source=image,
                        cards=reading.cards,
                        transcript=reading.transcript,
                        summary=reading.summary,
                    )
                )
            except InterruptedError:
                break
            except Photo2CardsError as exc:
                results.append(GenerationResult(source=image, error=str(exc)))
            except Exception as exc:  # noqa: BLE001 — one bad image must not kill the batch
                results.append(
                    GenerationResult(source=image, error=f"Unexpected error: {exc}")
                )

        overall_summary = _synthesize_batch_summary(
            provider, results, deck_hint, should_cancel=lambda: mw.progress.want_cancel()
        )
        return results, overall_summary

    def on_success(outcome: tuple[list[GenerationResult], str]) -> None:
        results, overall_summary = outcome
        on_done(results, overall_summary)

    def on_failure(exc: Exception) -> None:
        from aqt.utils import showWarning

        if isinstance(exc, Photo2CardsError):
            showWarning(str(exc), parent=parent or mw, title="Photo to Flashcards")
        else:
            showWarning(
                f"Unexpected error: {exc}",
                parent=parent or mw,
                title="Photo to Flashcards",
            )

    (
        QueryOp(parent=parent or mw, op=work, success=on_success)
        .failure(on_failure)
        .with_progress("Generating flashcards…")
        .run_in_background()
    )


def _synthesize_batch_summary(
    provider,
    results: list[GenerationResult],
    deck_hint: str,
    *,
    should_cancel=None,
) -> str:
    """Combine per-page summaries into one batch overview, falling back gracefully."""
    pairs = [
        (r.source.display_name, r.summary.strip())
        for r in results
        if r.ok and r.summary.strip()
    ]
    if not pairs:
        return ""
    if len(pairs) == 1:
        return pairs[0][1]

    mw.taskman.run_on_main(
        lambda: mw.progress.update(label="Summarizing uploaded material…")
    )
    try:
        summary = provider.summarize_batch(
            pairs, deck_hint=deck_hint, should_cancel=should_cancel
        )
        if summary.strip():
            return summary.strip()
    except InterruptedError:
        pass
    except Exception:  # noqa: BLE001 — never fail the batch over summary synthesis
        pass
    return "\n\n".join(text for _, text in pairs)


def write_card_from_image_in_background(
    source: SourceImage,
    box: TextBox,
    *,
    is_line: bool,
    deck_hint: str,
    question_hint: str,
    on_done,
    on_error=None,
    parent=None,
) -> None:
    """Mark `box` in red on `source` and ask Gemini to create one card from it."""
    config = get_config()
    provider = build_provider(config)
    quality = int(config.get("jpeg_quality", 85))

    def work(_col) -> Card:
        marked_bytes, mime = annotate_image_region(
            source.data, box, is_line=is_line, quality=quality
        )
        marked = SourceImage(
            data=marked_bytes,
            mime_type=mime,
            original_path=source.original_path,
        )
        return provider.write_card_from_image(
            marked,
            [box],
            deck_hint=deck_hint,
            question_hint=question_hint,
            is_line=is_line,
            should_cancel=lambda: mw.progress.want_cancel(),
        )

    def on_failure(exc: Exception) -> None:
        from aqt.utils import showWarning

        if on_error is not None:
            on_error()
        if isinstance(exc, InterruptedError):
            return
        message = str(exc) if isinstance(exc, Photo2CardsError) else f"Unexpected error: {exc}"
        showWarning(message, parent=parent or mw, title="Photo to Flashcards")

    (
        QueryOp(parent=parent or mw, op=work, success=on_done)
        .failure(on_failure)
        .with_progress("Writing card from picture…")
        .run_in_background()
    )


def summarize_batch_in_background(
    summaries: list[tuple[str, str]],
    deck_hint: str,
    on_done,
    parent=None,
) -> None:
    """Re-synthesize an overall summary in the background (e.g. after retrying pages)."""
    non_empty = [(name, text.strip()) for name, text in summaries if text.strip()]
    if not non_empty:
        on_done("")
        return
    if len(non_empty) == 1:
        on_done(non_empty[0][1])
        return

    provider = build_provider(get_config())

    def work(_col) -> str:
        try:
            text = provider.summarize_batch(
                non_empty,
                deck_hint=deck_hint,
                should_cancel=lambda: mw.progress.want_cancel(),
            )
            if text.strip():
                return text.strip()
        except Exception:  # noqa: BLE001
            pass
        return "\n\n".join(text for _, text in non_empty)

    (
        QueryOp(parent=parent or mw, op=work, success=on_done)
        .failure(lambda _exc: None)
        .run_in_background()
    )


def write_card_in_background(
    transcript: str,
    passage: str,
    deck_hint: str,
    on_done,
    parent=None,
) -> None:
    """Ask the provider for one card about `passage`, then hand it to `on_done`.

    One request, so no rate limiter: the user triggers these one at a time by
    hand. A failure is shown and `on_done` is not called.
    """
    provider = build_provider(get_config())  # raises ConfigError before any work

    def work(_col) -> Card:
        return provider.write_card(
            transcript, passage, deck_hint, should_cancel=lambda: mw.progress.want_cancel()
        )

    def on_failure(exc: Exception) -> None:
        from aqt.utils import showWarning

        if isinstance(exc, InterruptedError):
            return
        message = str(exc) if isinstance(exc, Photo2CardsError) else f"Unexpected error: {exc}"
        showWarning(message, parent=parent or mw, title="Photo to Flashcards")

    (
        QueryOp(parent=parent or mw, op=work, success=on_done)
        .failure(on_failure)
        .with_progress("Writing a question…")
        .run_in_background()
    )


def _first_field(note_id: int) -> str:
    note = mw.col.get_note(note_id)
    names = list(note.keys())
    return note[names[0]] if names else ""


def find_duplicate_note_ids(front: str, deck_id: int, notetype_name: str) -> list[int]:
    """Notes already in `deck_id` that ask `front`.

    Scoped to the deck the user is about to add to — Anki's `deck:` search takes
    its subdecks with it — and to the chosen note type, since the same question
    under a different note type is a different card and must not be overwritten.

    Two searches, because neither alone agrees with `normalize` about what counts
    as the same question: `dupe:` checksums the HTML-stripped field but is
    case-sensitive, so it sees through `<b>` and misses a capital letter, while a
    field search ignores case but compares the markup literally. Their union is a
    superset and `normalize` is the arbiter, which also makes over-matching from
    a `*` in the text harmless.
    """
    front = dollars_to_mathjax(front.strip())
    if not front:
        return []

    notetype = mw.col.models.by_name(notetype_name)
    if notetype is None:
        return []

    field_names = [f["name"] for f in notetype["flds"]]
    if not field_names:
        return []

    scope = (
        SearchNode(deck=mw.col.decks.name(deck_id)),
        SearchNode(note=notetype_name),
    )
    candidates: list[int] = []
    escaped_front = html.escape(front, quote=False)
    for node in (
        SearchNode(
            dupe=SearchNode.Dupe(notetype_id=notetype["id"], first_field=escaped_front)
        ),
        SearchNode(field=SearchNode.Field(field_name=field_names[0], text=escaped_front)),
    ):
        for note_id in mw.col.find_notes(mw.col.build_search_string(*scope, node)):
            if note_id not in candidates:
                candidates.append(note_id)

    wanted = normalize_plain(front)
    return [n for n in candidates if normalize(_first_field(n)) == wanted]


def _undo_label(added: int, updated: int) -> str:
    if added and updated:
        return f"Add {added} and update {updated} generated card(s)"
    if updated:
        return f"Update {updated} generated card(s)"
    return f"Add {added} generated card(s)"


def apply_review_op(
    adds: list[PendingAdd],
    updates: list[PendingUpdate],
    deck_id: int,
    notetype_name: str,
    extra_tags: list[str],
    on_success,
    parent=None,
    attach_quote: bool = True,
    attach_image: bool = False,
    deck_summary: str = "",
    deck_summary_sources: list[str] | None = None,
) -> None:
    """Write a reviewed batch as one undoable operation.

    Adds, updates, and optional deck description updates share a single undo
    entry, so however many photos a review covered, it comes back out with one
    Ctrl+Z. `attach_image` and `attach_quote` are independent because the two
    answer different needs — the quote verifies the fact, the image shows the
    whole page. Summaries are attached to the target deck's description rather
    than individual cards.
    """

    def work(col: Collection) -> OpChanges:
        notetype = col.models.by_name(notetype_name)
        if notetype is None:
            raise Photo2CardsError(
                f"Note type '{notetype_name}' does not exist in this collection."
            )

        field_names = [f["name"] for f in notetype["flds"]]
        if len(field_names) < 2:
            raise Photo2CardsError(
                f"Note type '{notetype_name}' has fewer than two fields, so there is "
                "nowhere to put the front and back."
            )
        front_field, back_field = field_names[0], field_names[1]

        # One media write per photo, however many cards came off it.
        written: dict[int, str] = {}

        def media_for(source: SourceImage | None) -> str:
            if not attach_image or source is None or not source.data:
                return ""
            key = id(source)
            if key not in written:
                stem = os.path.splitext(source.display_name)[0] or "photo2cards"
                written[key] = col.media.write_data(f"{stem}.jpg", source.data)
            return written[key]

        def back_for(card: Card, source: SourceImage | None) -> str:
            return build_back_field(
                card.back,
                quote=card.source_quote if attach_quote else "",
                image_filename=media_for(source),
                explanation=card.explanation,
            )

        undo_pos = col.add_custom_undo_entry(_undo_label(len(adds), len(updates)))

        for pending in adds:
            note = col.new_note(notetype)
            note[front_field] = html.escape(
                dollars_to_mathjax(pending.card.front.strip()), quote=False
            )
            note[back_field] = back_for(pending.card, pending.source)
            note.tags = sorted(set(pending.card.tags) | set(extra_tags))
            col.add_note(note, deck_id)

        edited = []
        for pending in updates:
            note = col.get_note(pending.note_id)
            # Address the fields through the note's own note type rather than the
            # one selected in the dialog: writing to a field name it does not
            # have would raise, and the two can drift apart mid-review.
            its_fields = list(note.keys())
            if len(its_fields) < 2:
                continue
            note[its_fields[1]] = back_for(pending.card, pending.source)
            note.tags = sorted(set(note.tags) | set(pending.card.tags) | set(extra_tags))
            edited.append(note)

        if edited:
            col.update_notes(edited)

        if deck_summary.strip():
            deck = col.decks.get(deck_id)
            if deck is not None:
                deck["desc"] = append_deck_summary(
                    deck.get("desc", ""),
                    deck_summary,
                    source_names=deck_summary_sources,
                )
                col.decks.save(deck)

        return col.merge_undo_entries(undo_pos)

    CollectionOp(parent=parent or mw, op=work).success(on_success).run_in_background()


_MAX_CHAT_IMAGES = 3


def chat_in_background(
    messages: list[ChatMessage],
    card_context: CardContext | None,
    on_done,
    on_error,
    *,
    should_cancel=None,
    parent=None,
) -> None:
    """Run one study-chat turn off the main thread without a blocking progress dialog."""
    try:
        config = get_config()
        provider = build_provider(config)
    except Exception as exc:  # noqa: BLE001
        on_error(exc)
        return

    snapshot = list(messages)
    max_edge = int(config.get("max_image_edge", 1600))
    quality = int(config.get("jpeg_quality", 85))

    def work(_col) -> str:
        ctx = card_context
        if ctx is not None and ctx.image_paths and not ctx.images:
            loaded: list[SourceImage] = []
            for path in ctx.image_paths[:_MAX_CHAT_IMAGES]:
                if should_cancel is not None and should_cancel():
                    raise InterruptedError("Cancelled")
                with contextlib.suppress(Exception):
                    data, mime = load_image_file(path, max_edge=max_edge, quality=quality)
                    loaded.append(SourceImage(data=data, mime_type=mime, original_path=path))
            ctx = replace(ctx, images=loaded)

        return provider.chat(snapshot, card_context=ctx, should_cancel=should_cancel)

    (
        QueryOp(parent=parent or mw, op=work, success=on_done)
        .failure(on_error)
        .run_in_background()
    )
