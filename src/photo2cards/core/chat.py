"""Card-aware study chat helpers.

Pure Python (no `anki` or `aqt` imports) so context extraction, prompt
construction, payload formatting, and reply rendering are all unit-tested.
"""

from __future__ import annotations

import base64
import html
import re
from urllib.parse import unquote

from .mathfmt import (
    latex_to_readable_text,
    render_math_fragment_html,
    split_math_segments,
)
from .models import CardContext, ChatMessage, SourceImage
from .prompts import DEFAULT_LEVEL, _level

_STYLE_SCRIPT_RE = re.compile(r"<(style|script)\b[^>]*>.*?</\1>", re.IGNORECASE | re.DOTALL)
_SOUND_RE = re.compile(r"\[sound:[^\]]*\]")
_CLOZE_RE = re.compile(r"\{\{c\d+::(.*?)(?:::(.*?))?\}\}", re.DOTALL)
_BLOCK_END_RE = re.compile(
    r"<(?:br\s*/?|/(?:p|div|li|tr|h[1-6]|blockquote|section|summary|details))>",
    re.IGNORECASE,
)
_CELL_SEP_RE = re.compile(r"</(?:td|th)>", re.IGNORECASE)
_TAG_RE = re.compile(r"<[a-zA-Z/!][^>]*>")
_HR_ANSWER_RE = re.compile(r"<hr\b[^>]*\bid\s*=\s*[\"']?answer[\"']?[^>]*>", re.IGNORECASE)
_IMG_SRC_RE = re.compile(
    r"<img\b[^>]*?\bsrc\s*=\s*(?:\"([^\"]*)\"|'([^']*)'|([^\s>]+))",
    re.IGNORECASE,
)
_NBSP = chr(0xA0)

_CHAT_SYSTEM_TEMPLATE = """\
You are a concise, clear study tutor helping {reader} understand the flashcard \
they are currently reviewing in Anki.

Guidelines:
- Be direct and helpful. Focus on the underlying concept, reasoning, or clarification \
the student is asking for.
- Write formulas and mathematical notation in plain readable Unicode text (e.g. \
`0° < C < 180°`, `sin C = √3 / 2`, `a² + b² = c²`, `×`, `÷`, `≤`, `≥`, `±`, `π`, `θ`) — \
do not use `$...$`, `$$...$$`, `\\(...\\)`, or LaTeX commands such as `\\frac` or `\\circ`.
- If images from the card are attached, refer to them when relevant.
- Keep answers reasonably concise unless the student asks for a detailed breakdown.
"""


def clean_card_html(raw: str) -> str:
    """Convert Anki card HTML into readable plain text.

    Preserves line breaks across paragraphs/list items/table rows and strips
    `<style>`, `<script>`, and `[sound:...]` markers without swallowing `<` in
    plain text inequalities like `a < b`.
    """
    if not raw:
        return ""
    text = _STYLE_SCRIPT_RE.sub("", raw)
    text = _SOUND_RE.sub("", text)
    text = _CLOZE_RE.sub(r"\1", text)
    text = _CELL_SEP_RE.sub(" | ", text)
    text = _BLOCK_END_RE.sub("\n", text)
    text = _TAG_RE.sub("", text)
    text = html.unescape(text).replace(_NBSP, " ")

    lines = [re.sub(r"[ \t]+", " ", line).strip() for line in text.splitlines()]
    collapsed: list[str] = []
    blank_run = 0
    for line in lines:
        if not line:
            blank_run += 1
            if blank_run <= 1 and collapsed:
                collapsed.append("")
        else:
            blank_run = 0
            collapsed.append(line)
    return "\n".join(collapsed).strip()


def extract_answer_section(answer_html: str) -> str:
    """Return the back-only portion of `card.answer()` HTML when `<hr id=answer>` exists."""
    if not answer_html:
        return ""
    parts = _HR_ANSWER_RE.split(answer_html, maxsplit=1)
    return parts[1] if len(parts) == 2 else answer_html


def extract_image_filenames(raw_html: str) -> list[str]:
    """Extract unique local media filenames referenced by `<img src=...>` in `raw_html`."""
    if not raw_html:
        return []
    seen: set[str] = set()
    out: list[str] = []
    for match in _IMG_SRC_RE.finditer(raw_html):
        src = match.group(1) or match.group(2) or match.group(3) or ""
        src = unquote(html.unescape(src)).strip()
        if not src:
            continue
        lower = src.lower()
        if lower.startswith(("http://", "https://", "data:", "file:")):
            continue
        if src not in seen:
            seen.add(src)
            out.append(src)
    return out


def format_card_preview(context: CardContext | None, max_len: int = 80) -> str:
    """One-line summary of the active card for the chat header."""
    if context is None:
        return "No card open"
    front = latex_to_readable_text(clean_card_html(context.question_html))
    if not front and context.fields:
        front = latex_to_readable_text(clean_card_html(context.fields[0][1]))
    single_line = re.sub(r"\s+", " ", front).strip() or "(Empty card)"
    if len(single_line) > max_len:
        single_line = single_line[: max_len - 1].rstrip() + "…"
    return single_line


_MAX_DECK_SUMMARY_CHARS = 4000


def card_context_block(context: CardContext) -> str:
    """Format the active flashcard as structured context for the system prompt.

    When `context.answer_shown` is False, only the question side is included so
    the model does not accidentally leak the card's back field before flip.
    """
    lines: list[str] = ["## Current flashcard"]
    if context.deck_name:
        lines.append(f"Deck: {context.deck_name}")
    if context.deck_summary.strip():
        summary = context.deck_summary.strip()
        if len(summary) > _MAX_DECK_SUMMARY_CHARS:
            summary = "…\n" + summary[-_MAX_DECK_SUMMARY_CHARS:].lstrip()
        lines.append(f"Deck summary / study context:\n{summary}")
    if context.notetype_name:
        lines.append(f"Note type: {context.notetype_name}")
    if context.tags:
        lines.append(f"Tags: {', '.join(context.tags)}")

    question = clean_card_html(context.question_html)
    if not question and context.fields:
        question = clean_card_html(context.fields[0][1])
    if question:
        lines.append(f"\nFront / Question:\n{question}")

    if not context.answer_shown:
        lines.append(
            "\nCard state: The student has NOT flipped the card to see the back yet. "
            "Help with their question, clarify terms, or give a hint without revealing "
            "the card's answer unless they explicitly ask for it."
        )
        return "\n".join(lines)

    back_html = extract_answer_section(context.answer_html)
    back = clean_card_html(back_html)
    if back and back != question:
        lines.append(f"\nBack / Answer:\n{back}")

    shown_blobs = {question, back}
    extra_lines: list[str] = []
    for name, value in context.fields:
        cleaned = clean_card_html(value)
        if not cleaned or cleaned in shown_blobs:
            continue
        if any(cleaned in blob for blob in shown_blobs if blob):
            continue
        extra_lines.append(f"- {name}: {cleaned}")
    if extra_lines:
        lines.append("\nAdditional note fields:\n" + "\n".join(extra_lines))

    lines.append("\nCard state: The student has flipped the card and can see the answer.")
    return "\n".join(lines)


def chat_system_prompt(context: CardContext | None, level: str = DEFAULT_LEVEL) -> str:
    """System instruction for the card study chat."""
    spec = _level(level)
    base = _CHAT_SYSTEM_TEMPLATE.format(reader=spec["reader"])
    if context is None:
        return (
            base
            + "\nNo flashcard is currently open in the reviewer. Answer general study "
            "questions helpfully."
        )
    return base + "\n" + card_context_block(context)


def build_chat_contents(
    messages: list[ChatMessage],
    images: list[SourceImage] | None = None,
) -> list[dict]:
    """Build Gemini `contents` payload from conversation turns and visible card images.

    Card images are attached to the first user turn so the model has visual
    context throughout the conversation without resending bytes per turn.
    """
    if not messages:
        raise ValueError("Cannot send an empty chat message list.")

    contents: list[dict] = []
    attached_images = False

    for msg in messages:
        role = "model" if msg.role == "model" else "user"
        parts: list[dict] = []
        if role == "user" and not attached_images and images:
            for img in images:
                if img.data:
                    parts.append(
                        {
                            "inline_data": {
                                "mime_type": img.mime_type,
                                "data": base64.standard_b64encode(img.data).decode("ascii"),
                            }
                        }
                    )
            attached_images = True
        parts.append({"text": msg.text})
        contents.append({"role": role, "parts": parts})

    return contents


def _format_inline_markdown(raw: str) -> str:
    """Format inline code, LaTeX math, bold, and italic from raw text into safe HTML."""
    code_tokens: list[str] = []
    math_tokens: list[str] = []

    def _stash_code(match: re.Match[str]) -> str:
        code_tokens.append(
            "<code style='background-color:rgba(128,128,128,0.18); "
            f"padding:1px 4px; border-radius:3px;'>{html.escape(match.group(1))}</code>"
        )
        return f"\x00CODE{len(code_tokens) - 1}\x00"

    stashed = re.sub(r"`([^`]+)`", _stash_code, raw)

    parts: list[str] = []
    for kind, content in split_math_segments(stashed):
        if kind == "text":
            parts.append(html.escape(content))
        else:
            math_tokens.append(render_math_fragment_html(content))
            parts.append(f"\x00MATH{len(math_tokens) - 1}\x00")

    text = "".join(parts)
    text = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", text)
    text = re.sub(r"(?<!\*)\*([^*]+?)\*(?!\*)", r"<i>\1</i>", text)
    for idx, snippet in enumerate(math_tokens):
        text = text.replace(f"\x00MATH{idx}\x00", snippet)
    for idx, snippet in enumerate(code_tokens):
        text = text.replace(f"\x00CODE{idx}\x00", snippet)
    return text


def _try_display_math_block(lines: list[str], start: int) -> tuple[str, int] | None:
    """Consume a standalone `$$...$$` or `\\[...\\]` block if closed before EOF."""
    stripped = lines[start].strip()
    if stripped.startswith("$$"):
        open_delim, close_delim = "$$", "$$"
    elif stripped.startswith("\\["):
        open_delim, close_delim = "\\[", "\\]"
    else:
        return None

    def _display_block(inner_tex: str, next_idx: int) -> tuple[str, int]:
        rendered = render_math_fragment_html(inner_tex)
        return f"<p style='margin:4px 0 4px 12px;'>{rendered}</p>", next_idx

    after_open = stripped[len(open_delim) :]
    if close_delim in after_open:
        close_idx = after_open.find(close_delim)
        trailing = after_open[close_idx + len(close_delim) :].strip()
        if not trailing:
            inner = after_open[:close_idx].strip()
            if inner:
                return _display_block(inner, start + 1)
        return None

    inner_lines = [after_open] if after_open.strip() else []
    j = start + 1
    while j < len(lines):
        cur = lines[j].strip()
        if cur.endswith(close_delim):
            before_close = cur[: -len(close_delim)].strip()
            if before_close:
                inner_lines.append(before_close)
            inner = " ".join(inner_lines).strip()
            if not inner:
                return None
            return _display_block(inner, j + 1)
        inner_lines.append(cur)
        j += 1
    return None


def markdown_to_html(text: str) -> str:
    """Render common Markdown subset into safe HTML for QTextBrowser."""
    if not text:
        return ""

    blocks: list[str] = []
    lines = text.splitlines()
    i = 0
    while i < len(lines):
        line = lines[i]
        stripped = line.strip()

        if stripped.startswith("```"):
            code_lines: list[str] = []
            i += 1
            while i < len(lines) and not lines[i].strip().startswith("```"):
                code_lines.append(html.escape(lines[i]))
                i += 1
            if i < len(lines):
                i += 1
            blocks.append(
                "<pre style='background-color:rgba(128,128,128,0.14); "
                "padding:6px 8px; border-radius:4px; white-space:pre-wrap;'>"
                + "\n".join(code_lines)
                + "</pre>"
            )
            continue

        display_block = _try_display_math_block(lines, i)
        if display_block is not None:
            html_block, i = display_block
            blocks.append(html_block)
            continue

        if re.match(r"^[-*]\s+", stripped):
            items: list[str] = []
            while i < len(lines) and re.match(r"^\s*[-*]\s+", lines[i]):
                item_text = re.sub(r"^\s*[-*]\s+", "", lines[i])
                items.append(f"<li>{_format_inline_markdown(item_text)}</li>")
                i += 1
            blocks.append("<ul style='margin:4px 0 4px 18px;'>" + "".join(items) + "</ul>")
            continue

        if re.match(r"^\d+\.\s+", stripped):
            items = []
            while i < len(lines) and re.match(r"^\s*\d+\.\s+", lines[i]):
                item_text = re.sub(r"^\s*\d+\.\s+", "", lines[i])
                items.append(f"<li>{_format_inline_markdown(item_text)}</li>")
                i += 1
            blocks.append("<ol style='margin:4px 0 4px 18px;'>" + "".join(items) + "</ol>")
            continue

        heading_match = re.match(r"^(#{1,4})\s+(.+)$", stripped)
        if heading_match:
            content = _format_inline_markdown(heading_match.group(2))
            blocks.append(f"<p style='margin:4px 0;'><b>{content}</b></p>")
            i += 1
            continue

        if not stripped:
            i += 1
            continue

        para_lines: list[str] = []
        while i < len(lines):
            cur = lines[i]
            cur_stripped = cur.strip()
            if (
                not cur_stripped
                or cur_stripped.startswith("```")
                or re.match(r"^[-*]\s+", cur_stripped)
                or re.match(r"^\d+\.\s+", cur_stripped)
                or re.match(r"^#{1,4}\s+", cur_stripped)
                or _try_display_math_block(lines, i) is not None
            ):
                break
            para_lines.append(_format_inline_markdown(cur))
            i += 1
        blocks.append("<p style='margin:4px 0;'>" + "<br>".join(para_lines) + "</p>")

    return "".join(blocks)
