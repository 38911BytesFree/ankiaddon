"""Plain data types passed between the provider layer and the UI."""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from .mathfmt import dollars_to_mathjax


@dataclass(frozen=True)
class TextBox:
    """Normalized [0..1000] bounding box on a SourceImage: `(ymin, xmin, ymax, xmax)`."""

    ymin: int
    xmin: int
    ymax: int
    xmax: int

    @classmethod
    def from_raw(cls, raw: object) -> TextBox | None:
        """Parse `[ymin, xmin, ymax, xmax]` clamped to 0..1000, or None if invalid."""
        if not isinstance(raw, (list, tuple)) or len(raw) != 4:
            return None
        coords: list[int] = []
        for item in raw:
            if isinstance(item, bool) or not isinstance(item, (int, float)):
                return None
            coords.append(max(0, min(1000, int(round(item)))))
        ymin, xmin, ymax, xmax = coords
        if ymax <= ymin or xmax <= xmin:
            return None
        return cls(ymin=ymin, xmin=xmin, ymax=ymax, xmax=xmax)


@dataclass
class Card:
    """One proposed flashcard, before the user has approved it."""

    front: str
    back: str
    tags: list[str] = field(default_factory=list)
    source_quote: str = ""
    #: Unchecked rows are skipped when the user confirms. Defaults to on so the
    #: common case is "accept everything".
    selected: bool = True
    explanation: str = ""
    #: Normalized bounding boxes locating this card on its source image.
    boxes: list[TextBox] = field(default_factory=list)

    @classmethod
    def from_json(cls, raw: dict) -> Card:
        def _get_str(key: str) -> str:
            val = raw.get(key)
            if not isinstance(val, str):
                return ""
            return val.strip()

        raw_tags = raw.get("tags")
        tags: list[str] = []
        if isinstance(raw_tags, list):
            for t in raw_tags:
                if isinstance(t, str):
                    cleaned = re.sub(r"\s+", "_", t.strip())[:100]
                    if cleaned:
                        tags.append(cleaned)

        raw_boxes = raw.get("boxes")
        boxes: list[TextBox] = []
        if isinstance(raw_boxes, list):
            for entry in raw_boxes:
                box = TextBox.from_raw(entry)
                if box is not None:
                    boxes.append(box)

        return cls(
            front=dollars_to_mathjax(_get_str("front")),
            back=dollars_to_mathjax(_get_str("back")),
            tags=tags,
            source_quote=dollars_to_mathjax(_get_str("source_quote")),
            explanation=dollars_to_mathjax(_get_str("explanation")),
            boxes=boxes,
        )

    def is_usable(self) -> bool:
        return bool(self.front and self.back)


@dataclass
class SourceImage:
    """An image on its way to the provider.

    `data` is already downscaled and encoded; `original_path` is kept only so
    the review dialog can show where a card came from.
    """

    data: bytes
    mime_type: str
    original_path: str = ""

    @property
    def display_name(self) -> str:
        import os

        return os.path.basename(self.original_path) if self.original_path else "pasted image"


@dataclass
class PageReading:
    """Everything the provider read off one page."""

    cards: list[Card] = field(default_factory=list)
    #: The page's text, verbatim. Empty when the provider withheld it.
    transcript: str = ""
    summary: str = ""


@dataclass
class GenerationResult:
    """Outcome of one image. Errors are carried, not raised, so a batch of
    images can partially succeed."""

    source: SourceImage
    cards: list[Card] = field(default_factory=list)
    error: str = ""
    transcript: str = ""
    summary: str = ""

    @property
    def ok(self) -> bool:
        return not self.error


@dataclass
class ChatMessage:
    """One turn in the card study chat."""

    role: str  # "user" or "model"
    text: str


@dataclass
class CardContext:
    """Snapshot of the card the user is currently studying."""

    card_id: int
    note_id: int
    deck_name: str = ""
    deck_summary: str = ""
    notetype_name: str = ""
    tags: list[str] = field(default_factory=list)
    fields: list[tuple[str, str]] = field(default_factory=list)
    question_html: str = ""
    answer_html: str = ""
    answer_shown: bool = False
    image_paths: list[str] = field(default_factory=list)
    images: list[SourceImage] = field(default_factory=list)


def _same_source(a: SourceImage, b: SourceImage) -> bool:
    if a is b:
        return True
    if a.original_path and b.original_path and a.original_path == b.original_path:
        return True
    return a.data == b.data and a.mime_type == b.mime_type


def merge_results(
    original: list[GenerationResult], retried: list[GenerationResult]
) -> list[GenerationResult]:
    """Replace entries in `original` with newer results from `retried` for matching sources.

    Preserves the ordering of `original`. Any retried results not found in `original`
    are appended at the end.
    """
    out: list[GenerationResult] = list(original)
    used_retried: set[int] = set()

    for idx, orig in enumerate(out):
        for r_idx, retry_res in enumerate(retried):
            if r_idx not in used_retried and _same_source(orig.source, retry_res.source):
                out[idx] = retry_res
                used_retried.add(r_idx)
                break

    for r_idx, retry_res in enumerate(retried):
        if r_idx not in used_retried:
            out.append(retry_res)

    return out


def failed_results(results: list[GenerationResult]) -> list[GenerationResult]:
    """Return all failed generation results from a batch."""
    return [r for r in results if not r.ok]

