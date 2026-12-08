"""Composition of the note's back field.

Lives in core/ rather than ui/ so it can be tested without launching Anki — the
field HTML is the part most likely to break silently, since a bad tag renders as
mangled text on every card rather than raising anything.
"""

from __future__ import annotations

import html
import re
from datetime import date

from .mathfmt import dollars_to_mathjax, latex_to_readable_text

#: Inline styles, because the add-on writes into whatever note type the user
#: picked and cannot rely on that type's stylesheet. `rgba` grey and `opacity`
#: read acceptably on both light and dark card themes without knowing which.
_EXPLANATION_STYLE = "margin-top:0.6em;font-size:0.9em;opacity:0.85;text-align:left"

_QUOTE_STYLE = (
    "margin-top:0.9em;padding-top:0.6em;"
    "border-top:1px solid rgba(128,128,128,0.35);"
    "font-size:0.85em;opacity:0.75;text-align:left"
)

_DETAILS_STYLE = "margin-top:0.9em;text-align:left"
_SUMMARY_STYLE = "cursor:pointer;font-size:0.85em;opacity:0.75"
_IMAGE_WRAPPER_STYLE = "margin-top:0.5em"
_PAGE_SUMMARY_STYLE = "margin-top:0.5em;font-size:0.85em;opacity:0.85"
_LEGACY_IMAGE_WRAPPER_STYLE = "margin-top:0.9em"

#: Anki does not constrain image width by default, so a phone photo renders at
#: full pixel size and dwarfs the answer.
_IMAGE_STYLE = "max-width:100%;height:auto"


def build_back_field(
    answer: str,
    quote: str = "",
    image_filename: str = "",
    explanation: str = "",
    summary: str = "",
) -> str:
    """Assemble the back of a card: answer, explanation, citation, page summary, image.

    `quote` and `explanation` are escaped — sources containing `<`, `>` or `&`
    (common in maths and chemistry) would otherwise be swallowed by Anki's HTML
    rendering or corrupt the rest of the field.

    The page summary and the source photo are each enclosed in a collapsible
    `<details>` disclosure so they do not clutter the card during review unless
    opened. The summary is escaped too, and its line breaks kept.
    """
    parts = [html.escape(dollars_to_mathjax(answer), quote=False)]

    if explanation.strip():
        escaped_exp = html.escape(dollars_to_mathjax(explanation.strip()), quote=False)
        parts.append(
            f'<div style="{_EXPLANATION_STYLE}">'
            f"<em>Explanation:</em> {escaped_exp}"
            f"</div>"
        )

    if quote.strip():
        parts.append(
            f'<div style="{_QUOTE_STYLE}">'
            f"&ldquo;{html.escape(dollars_to_mathjax(quote.strip()), quote=False)}&rdquo;"
            f"</div>"
        )

    if summary.strip():
        body = html.escape(
            latex_to_readable_text(summary.strip()), quote=False
        ).replace("\n", "<br>")
        parts.append(
            f'<details style="{_DETAILS_STYLE}">'
            f'<summary style="{_SUMMARY_STYLE}">Page summary</summary>'
            f'<div style="{_PAGE_SUMMARY_STYLE}">{body}</div>'
            f"</details>"
        )

    if image_filename:
        parts.append(
            f'<details style="{_DETAILS_STYLE}">'
            f'<summary style="{_SUMMARY_STYLE}">Source photo</summary>'
            f'<div style="{_IMAGE_WRAPPER_STYLE}">'
            f'<img src="{html.escape(image_filename, quote=True)}" style="{_IMAGE_STYLE}">'
            f"</div>"
            f"</details>"
        )

    return "".join(parts)


#: Anchored at the end, because build_back_field only ever appends these. Matches
#: both the current collapsible <details> presentation and the legacy <div> format.
_IMAGE_RE = re.compile(
    r'(?:<details style="'
    + re.escape(_DETAILS_STYLE)
    + r'">\s*<summary style="'
    + re.escape(_SUMMARY_STYLE)
    + r'">Source photo</summary>\s*<div style="'
    + re.escape(_IMAGE_WRAPPER_STYLE)
    + r'">\s*<img\b[^>]*>\s*</div>\s*</details>'
    r'|<div style="'
    + re.escape(_LEGACY_IMAGE_WRAPPER_STYLE)
    + r'">\s*<img\b[^>]*>\s*</div>)\s*$',
    re.DOTALL,
)
#: The page summary sits immediately before the photo, so it is anchored at the
#: end once the photo has been stripped.
_PAGE_SUMMARY_RE = re.compile(
    r'<details style="'
    + re.escape(_DETAILS_STYLE)
    + r'">\s*<summary style="'
    + re.escape(_SUMMARY_STYLE)
    + r'">Page summary</summary>\s*<div style="'
    + re.escape(_PAGE_SUMMARY_STYLE)
    + r'">.*?</div>\s*</details>\s*$',
    re.DOTALL,
)
_QUOTE_RE = re.compile(
    r'<div style="' + re.escape(_QUOTE_STYLE) + r'">(.*?)</div>\s*$',
    re.DOTALL,
)
_EXPLANATION_RE = re.compile(
    r'<div style="'
    + re.escape(_EXPLANATION_STYLE)
    + r'">\s*<em>Explanation:</em>\s*(.*?)</div>\s*$',
    re.DOTALL,
)


def split_back_field(back: str) -> tuple[str, str]:
    """Undo `build_back_field`: return `(answer, quote)` from a stored back.

    Comparing two cards means comparing their answers, so the citation, photo,
    page summary and explanation have to come back off first — the same card
    re-shot from a different angle carries a different quote/explanation
    and must still count as the same card.

    A back that was hand-edited in Anki's editor will not match these patterns
    and is returned whole, with an empty quote. That is deliberate: an
    unrecognised back is a genuine difference, not a false match, and it is safer
    to send it to the user for a decision than to guess at its structure.
    """
    answer = (back or "").rstrip()
    answer = _IMAGE_RE.sub("", answer).rstrip()
    answer = _PAGE_SUMMARY_RE.sub("", answer).rstrip()

    quote = ""
    match = _QUOTE_RE.search(answer)
    if match:
        # The quote was escaped and wrapped in typographic quotes on the way in.
        quote = html.unescape(match.group(1)).strip().strip("“”").strip()
        answer = answer[: match.start()].rstrip()

    answer = _EXPLANATION_RE.sub("", answer).rstrip()

    return html.unescape(answer), quote


def answer_of(back: str) -> str:
    """The answer portion of a stored back field, decorations removed."""
    return split_back_field(back)[0]


def format_deck_summary_section(
    summary: str,
    *,
    date_str: str | None = None,
    source_names: list[str] | None = None,
) -> str:
    """Render an uploaded batch's overall summary as a dated collapsible block."""
    cleaned = latex_to_readable_text(summary.strip())
    if not cleaned:
        return ""
    stamp = (date_str or date.today().isoformat()).strip()
    label = f"Summary — {stamp}"
    names = [n.strip() for n in (source_names or []) if n and n.strip()]
    if names:
        if len(names) == 1:
            label = f"{label} ({names[0]})"
        elif len(names) <= 3:
            label = f"{label} ({', '.join(names)})"
        else:
            label = f"{label} ({len(names)} pages)"
    body = html.escape(cleaned, quote=False).replace("\n", "<br>")
    return (
        f'<details style="{_DETAILS_STYLE}">'
        f'<summary style="{_SUMMARY_STYLE}">{html.escape(label, quote=False)}</summary>'
        f'<div style="{_PAGE_SUMMARY_STYLE}">{body}</div>'
        f"</details>"
    )


def append_deck_summary(
    existing_desc: str,
    summary: str,
    *,
    date_str: str | None = None,
    source_names: list[str] | None = None,
) -> str:
    """Append a dated collapsible summary section to an existing deck description."""
    section = format_deck_summary_section(
        summary, date_str=date_str, source_names=source_names
    )
    if not section:
        return existing_desc or ""
    existing = (existing_desc or "").strip()
    if not existing:
        return section
    return f"{existing}\n{section}"
