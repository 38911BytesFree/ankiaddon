"""LaTeX math formatting helpers for Anki cards and non-MathJax UI views.

Anki's built-in MathJax renderer uses ``\\(...\\)`` for inline math and
``\\[...\\]`` for display math — it does not render ``$...$`` or ``$$...$$``
by default. Meanwhile, Qt's ``QTextBrowser`` (used by Card Chat and review
previews) and Anki's Deck Overview (which renders deck descriptions without
MathJax) cannot execute MathJax at all.

This module bridges both environments cleanly:
- ``dollars_to_mathjax`` normalizes ``$...$`` / ``$$...$$`` into Anki's
  ``\\(...\\)`` / ``\\[...\\]`` while leaving currency amounts alone.
- ``latex_to_readable_text`` and ``latex_to_readable_html`` render LaTeX math
  into readable Unicode / lightweight HTML for non-MathJax views.
"""

from __future__ import annotations

import html
import re

_SUPERSCRIPT_MAP = str.maketrans("0123456789+-=()ni", "⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻⁼⁽⁾ⁿⁱ")
_SUBSCRIPT_MAP = str.maketrans(
    "0123456789+-=()aehijklmnoprstuvx",
    "₀₁₂₃₄₅₆₇₈₉₊₋₌₍₎ₐₑₕᵢⱼₖₗₘₙₒₚᵣₛₜᵤᵥₓ",
)

_SIMPLE_TOKENS_RE = re.compile(r"^[A-Za-z0-9\u0370-\u03ff√]+$")
_MATH_INDICATOR_RE = re.compile(r"[\\^_=<>+*/{}()]")
_CURRENCY_PROSE_RE = re.compile(r"^\d[\d,.]*(?:\s+[A-Za-z]+)+\s*$")

_SYMBOLS: dict[str, str] = {
    "times": "×",
    "div": "÷",
    "cdot": "·",
    "ast": "∗",
    "star": "⋆",
    "pm": "±",
    "mp": "∓",
    "leq": "≤",
    "le": "≤",
    "geq": "≥",
    "ge": "≥",
    "neq": "≠",
    "ne": "≠",
    "approx": "≈",
    "equiv": "≡",
    "sim": "∼",
    "simeq": "≃",
    "cong": "≅",
    "propto": "∝",
    "infty": "∞",
    "to": "→",
    "rightarrow": "→",
    "leftarrow": "←",
    "leftrightarrow": "↔",
    "mapsto": "↦",
    "Rightarrow": "⇒",
    "Leftarrow": "⇐",
    "Leftrightarrow": "⇔",
    "iff": "⟺",
    "implies": "⟹",
    "in": "∈",
    "notin": "∉",
    "ni": "∋",
    "subset": "⊂",
    "subseteq": "⊆",
    "supset": "⊃",
    "supseteq": "⊇",
    "cup": "∪",
    "cap": "∩",
    "emptyset": "∅",
    "varnothing": "∅",
    "forall": "∀",
    "exists": "∃",
    "nexists": "∄",
    "land": "∧",
    "lor": "∨",
    "lnot": "¬",
    "neg": "¬",
    "sum": "∑",
    "prod": "∏",
    "int": "∫",
    "iint": "∬",
    "oint": "∮",
    "partial": "∂",
    "nabla": "∇",
    "angle": "∠",
    "measuredangle": "∡",
    "triangle": "△",
    "perp": "⊥",
    "parallel": "∥",
    "therefore": "∴",
    "because": "∵",
    "ldots": "…",
    "dots": "…",
    "cdots": "⋯",
    "vdots": "⋮",
    "ddots": "⋱",
    "prime": "′",
    "degree": "°",
    "circ": "∘",
    "bullet": "•",
    "langle": "⟨",
    "rangle": "⟩",
    "lceil": "⌈",
    "rceil": "⌉",
    "lfloor": "⌊",
    "rfloor": "⌋",
    "mid": "|",
    "setminus": "\\",
    # Greek lowercase
    "alpha": "α",
    "beta": "β",
    "gamma": "γ",
    "delta": "δ",
    "epsilon": "ε",
    "varepsilon": "ε",
    "zeta": "ζ",
    "eta": "η",
    "theta": "θ",
    "vartheta": "ϑ",
    "iota": "ι",
    "kappa": "κ",
    "lambda": "λ",
    "mu": "μ",
    "nu": "ν",
    "xi": "ξ",
    "pi": "π",
    "varpi": "ϖ",
    "rho": "ρ",
    "varrho": "ϱ",
    "sigma": "σ",
    "varsigma": "ς",
    "tau": "τ",
    "upsilon": "υ",
    "phi": "φ",
    "varphi": "φ",
    "chi": "χ",
    "psi": "ψ",
    "omega": "ω",
    # Greek uppercase
    "Gamma": "Γ",
    "Delta": "Δ",
    "Theta": "Θ",
    "Lambda": "Λ",
    "Xi": "Ξ",
    "Pi": "Π",
    "Sigma": "Σ",
    "Upsilon": "Υ",
    "Phi": "Φ",
    "Psi": "Ψ",
    "Omega": "Ω",
}

_FUNCTIONS = {
    "sin",
    "cos",
    "tan",
    "cot",
    "sec",
    "csc",
    "arcsin",
    "arccos",
    "arctan",
    "sinh",
    "cosh",
    "tanh",
    "coth",
    "log",
    "ln",
    "lg",
    "exp",
    "lim",
    "limsup",
    "liminf",
    "max",
    "min",
    "sup",
    "inf",
    "det",
    "dim",
    "gcd",
    "lcm",
    "arg",
    "deg",
    "mod",
    "bmod",
    "pmod",
    "Pr",
}

_TEXT_WRAPPERS = {
    "text",
    "textrm",
    "mathrm",
    "mathit",
    "mathsf",
    "mathtt",
    "mathcal",
    "mathbb",
    "operatorname",
}

_BOLD_WRAPPERS = {"mathbf", "boldsymbol", "bm", "textbf"}

_SIZING_COMMANDS = {
    "left",
    "right",
    "big",
    "Big",
    "bigg",
    "Bigg",
    "bigl",
    "bigr",
    "Bigl",
    "Bigr",
}

_SPACE_COMMANDS = {",": " ", ";": " ", ":": " ", "quad": "  ", "qquad": "    ", "!": ""}


def _is_escaped(text: str, index: int) -> bool:
    """True when `text[index]` is preceded by an odd number of backslashes."""
    backslashes = 0
    pos = index - 1
    while pos >= 0 and text[pos] == "\\":
        backslashes += 1
        pos -= 1
    return (backslashes % 2) == 1


def _find_closing_inline_dollar(text: str, start: int) -> int:
    """Return index of matching closing `$` for an opening `$` at `start - 1`, or -1."""
    pos = start
    n = len(text)
    while pos < n:
        ch = text[pos]
        if ch == "\n" and pos + 1 < n and text[pos + 1] == "\n":
            return -1
        if ch == "$" and not _is_escaped(text, pos):
            if pos + 1 < n and text[pos + 1] == "$":
                return -1
            prev = text[pos - 1]
            nxt = text[pos + 1] if pos + 1 < n else ""
            if not prev.isspace() and not nxt.isdigit():
                return pos
            return -1
        pos += 1
    return -1


def _looks_like_inline_math(inner: str) -> bool:
    """Heuristic rejecting currency prose like `$5 and $ten` while keeping `$0^\\circ$`."""
    if not inner:
        return False
    if inner[0].isdigit():
        if _CURRENCY_PROSE_RE.match(inner):
            return False
        if " " in inner and not _MATH_INDICATOR_RE.search(inner):
            return False
    return True


def split_math_segments(text: str):
    """Yield `(kind, raw_or_inner)` where kind is `'text'`, `'inline'`, or `'display'`.

    Recognizes existing ``\\(...\\)`` and ``\\[...\\]`` as well as ``$...$`` and
    ``$$...$$``, keeping already-valid Anki MathJax delimiters intact when
    normalizing dollar signs.
    """
    n = len(text)
    pos = 0
    buf_start = 0

    while pos < n:
        # Existing Anki MathJax inline \(...\)
        if text.startswith("\\(", pos) and not _is_escaped(text, pos):
            end = text.find("\\)", pos + 2)
            while end != -1 and _is_escaped(text, end):
                end = text.find("\\)", end + 2)
            if end != -1:
                if pos > buf_start:
                    yield ("text", text[buf_start:pos])
                yield ("inline_native", text[pos + 2 : end])
                pos = end + 2
                buf_start = pos
                continue

        # Existing Anki MathJax display \[...\]
        if text.startswith("\\[", pos) and not _is_escaped(text, pos):
            end = text.find("\\]", pos + 2)
            while end != -1 and _is_escaped(text, end):
                end = text.find("\\]", end + 2)
            if end != -1:
                if pos > buf_start:
                    yield ("text", text[buf_start:pos])
                yield ("display_native", text[pos + 2 : end])
                pos = end + 2
                buf_start = pos
                continue

        # Display $$...$$
        if text.startswith("$$", pos) and not _is_escaped(text, pos):
            end = text.find("$$", pos + 2)
            while end != -1 and _is_escaped(text, end):
                end = text.find("$$", end + 2)
            if end != -1 and text[pos + 2 : end].strip():
                if pos > buf_start:
                    yield ("text", text[buf_start:pos])
                yield ("display_dollar", text[pos + 2 : end])
                pos = end + 2
                buf_start = pos
                continue

        # Inline $...$
        if (
            text[pos] == "$"
            and not _is_escaped(text, pos)
            and pos + 1 < n
            and not text[pos + 1].isspace()
            and text[pos + 1] != "$"
        ):
            end = _find_closing_inline_dollar(text, pos + 1)
            if end != -1:
                inner = text[pos + 1 : end]
                if _looks_like_inline_math(inner):
                    if pos > buf_start:
                        yield ("text", text[buf_start:pos])
                    yield ("inline_dollar", inner)
                    pos = end + 1
                    buf_start = pos
                    continue

        pos += 1

    if buf_start < n:
        yield ("text", text[buf_start:])


def dollars_to_mathjax(text: str) -> str:
    """Convert ``$...$`` and ``$$...$$`` LaTeX math into Anki's ``\\(...\\)`` / ``\\[...\\]``.

    Existing ``\\(...\\)`` and ``\\[...\\]`` delimiters, escaped ``\\$``, and
    currency amounts such as ``$5 and $10`` are preserved unchanged.
    """
    if not text or "$" not in text:
        return text

    out: list[str] = []
    for kind, content in split_math_segments(text):
        if kind == "text":
            out.append(content)
        elif kind == "inline_native":
            out.append(f"\\({content}\\)")
        elif kind == "display_native":
            out.append(f"\\[{content}\\]")
        elif kind == "inline_dollar":
            out.append(f"\\({content}\\)")
        elif kind == "display_dollar":
            trimmed = content.strip() if "\n" not in content else content
            out.append(f"\\[{trimmed}\\]")
    return "".join(out)


def _read_braced(text: str, pos: int) -> tuple[str, int]:
    """Read `{...}` starting at `text[pos] == '{'`, handling nested braces."""
    depth = 0
    start = pos + 1
    n = len(text)
    cur = pos
    while cur < n:
        ch = text[cur]
        if ch == "\\" and cur + 1 < n:
            cur += 2
            continue
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return text[start:cur], cur + 1
        cur += 1
    return text[start:], n


def _read_arg(text: str, pos: int) -> tuple[str, int]:
    """Read one LaTeX argument: either `{...}`, a `\\cmd`, or a single character."""
    n = len(text)
    while pos < n and text[pos].isspace():
        pos += 1
    if pos >= n:
        return "", pos
    if text[pos] == "{":
        return _read_braced(text, pos)
    if text[pos] == "\\":
        end = pos + 1
        while end < n and text[end].isalpha():
            end += 1
        if end == pos + 1 and end < n:
            end += 1
        return text[pos:end], end
    return text[pos], pos + 1


def _needs_parens_in_frac(expr: str) -> bool:
    """True if `expr` has binary operators, spaces, or implicit products like `2a`."""
    if not expr or _SIMPLE_TOKENS_RE.match(expr):
        # Single pure number (`2`), single letter (`x`), or `√3` needs no parens;
        # implicit products like `2a` or `xy` are clearer as `(2a)`.
        if expr and re.fullmatch(r"(?:\d+(?:\.\d+)?|√?[A-Za-z\u0370-\u03ff]|√\d+)", expr):
            return False
        return len(expr) > 1
    # Single leading sign like "-3" does not need parens; infix spaces/operators do.
    body = expr[1:] if expr[0] in "+-" else expr
    return any(ch in body for ch in (" ", "+", "-", "*", "=", "<", ">"))


def _to_unicode_script(text: str, table: dict[int, str]) -> str | None:
    if not text:
        return None
    translated = text.translate(table)
    # Every character must have mapped (unless already a space? no spaces in map).
    if all((ch in table or ord(ch) in table) for ch in text):
        return translated
    return None


def _render_math(expr: str, *, as_html: bool) -> str:
    """Convert a LaTeX math expression (without outer delimiters) to text or HTML."""
    out: list[str] = []
    n = len(expr)
    pos = 0

    def _emit_plain(s: str) -> None:
        out.append(html.escape(s, quote=False) if as_html else s)

    while pos < n:
        ch = expr[pos]

        # Collapse runs of whitespace inside math to a single space.
        if ch.isspace():
            if out and not out[-1].endswith((" ", "\n")):
                out.append(" ")
            while pos < n and expr[pos].isspace():
                pos += 1
            continue

        # LaTeX commands
        if ch == "\\":
            if pos + 1 >= n:
                pos += 1
                continue
            nxt = expr[pos + 1]
            if not nxt.isalpha():
                if nxt == "\\":
                    out.append("; ")
                elif nxt in _SPACE_COMMANDS:
                    if _SPACE_COMMANDS[nxt]:
                        out.append(_SPACE_COMMANDS[nxt])
                elif nxt == "|":
                    _emit_plain("‖")
                elif nxt == " ":
                    out.append(" ")
                else:
                    _emit_plain(nxt)
                pos += 2
                continue

            end = pos + 1
            while end < n and expr[end].isalpha():
                end += 1
            cmd = expr[pos + 1 : end]
            pos = end

            if cmd in _SPACE_COMMANDS:
                out.append(_SPACE_COMMANDS[cmd])
                continue

            if cmd in _SIZING_COMMANDS:
                continue

            if cmd in ("frac", "dfrac", "tfrac"):
                raw_num, pos = _read_arg(expr, pos)
                raw_den, pos = _read_arg(expr, pos)
                num = _render_math(raw_num, as_html=as_html).strip()
                den = _render_math(raw_den, as_html=as_html).strip()
                num_plain = _render_math(raw_num, as_html=False).strip()
                den_plain = _render_math(raw_den, as_html=False).strip()
                if _needs_parens_in_frac(num_plain):
                    num = f"({num})"
                if _needs_parens_in_frac(den_plain):
                    den = f"({den})"
                out.append(f"{num}/{den}")
                continue

            if cmd == "sqrt":
                root_deg = ""
                if pos < n and expr[pos] == "[":
                    close_bracket = expr.find("]", pos + 1)
                    if close_bracket != -1:
                        root_deg = expr[pos + 1 : close_bracket].strip()
                        pos = close_bracket + 1
                raw_rad, pos = _read_arg(expr, pos)
                rad = _render_math(raw_rad, as_html=as_html).strip()
                rad_plain = _render_math(raw_rad, as_html=False).strip()
                if root_deg:
                    deg_rendered = _render_math(root_deg, as_html=as_html).strip()
                    if as_html:
                        out.append(f"<sup>{deg_rendered}</sup>")
                    else:
                        uni = _to_unicode_script(
                            _render_math(root_deg, as_html=False).strip(), _SUPERSCRIPT_MAP
                        )
                        out.append(uni if uni is not None else f"{deg_rendered}")
                if _SIMPLE_TOKENS_RE.match(rad_plain):
                    out.append(f"√{rad}")
                else:
                    out.append(f"√({rad})")
                continue

            if cmd == "binom":
                raw_top, pos = _read_arg(expr, pos)
                raw_bot, pos = _read_arg(expr, pos)
                top = _render_math(raw_top, as_html=as_html).strip()
                bot = _render_math(raw_bot, as_html=as_html).strip()
                out.append(f"C({top}, {bot})")
                continue

            if cmd in _TEXT_WRAPPERS:
                raw_inner, pos = _read_arg(expr, pos)
                _emit_plain(raw_inner)
                continue

            if cmd in _BOLD_WRAPPERS:
                raw_inner, pos = _read_arg(expr, pos)
                inner = _render_math(raw_inner, as_html=as_html).strip()
                out.append(f"<b>{inner}</b>" if as_html else inner)
                continue

            if cmd in ("vec", "overrightarrow"):
                raw_inner, pos = _read_arg(expr, pos)
                inner = _render_math(raw_inner, as_html=as_html).strip()
                out.append(f"{inner}\u20d7" if len(raw_inner.strip()) == 1 else inner)
                continue

            if cmd in ("bar", "overline"):
                raw_inner, pos = _read_arg(expr, pos)
                inner = _render_math(raw_inner, as_html=as_html).strip()
                out.append(f"{inner}\u0304" if len(raw_inner.strip()) == 1 else inner)
                continue

            if cmd in ("hat", "widehat"):
                raw_inner, pos = _read_arg(expr, pos)
                inner = _render_math(raw_inner, as_html=as_html).strip()
                out.append(f"{inner}\u0302" if len(raw_inner.strip()) == 1 else inner)
                continue

            if cmd in ("begin", "end"):
                _env, pos = _read_arg(expr, pos)
                continue

            if cmd in _SYMBOLS:
                _emit_plain(_SYMBOLS[cmd])
                continue

            if cmd in _FUNCTIONS:
                if out and out[-1] and out[-1][-1].isalnum():
                    out.append(" ")
                _emit_plain(cmd)
                if pos < n and (expr[pos].isalnum() or expr[pos] == "\\"):
                    out.append(" ")
                continue

            # Unknown command: strip backslash so e.g. \operatornamefoo still reads cleanly.
            _emit_plain(cmd)
            continue

        # Superscripts / subscripts
        if ch in ("^", "_"):
            is_sup = ch == "^"
            raw_arg, pos = _read_arg(expr, pos + 1)
            stripped_arg = raw_arg.strip()
            if is_sup and stripped_arg in ("\\circ", "\\degree"):
                _emit_plain("°")
                continue
            if is_sup and stripped_arg == "\\prime":
                _emit_plain("′")
                continue
            rendered = _render_math(raw_arg, as_html=as_html).strip()
            if not rendered:
                continue
            if as_html:
                tag = "sup" if is_sup else "sub"
                out.append(f"<{tag}>{rendered}</{tag}>")
            else:
                table = _SUPERSCRIPT_MAP if is_sup else _SUBSCRIPT_MAP
                uni = _to_unicode_script(rendered, table)
                if uni is not None:
                    out.append(uni)
                elif len(rendered) == 1:
                    out.append(f"{ch}{rendered}")
                else:
                    out.append(f"{ch}({rendered})")
            continue

        # Grouping braces
        if ch == "{":
            inner, pos = _read_braced(expr, pos)
            out.append(_render_math(inner, as_html=as_html))
            continue

        if ch == "}":
            pos += 1
            continue

        if ch == "&":
            # Alignment tab in cases/aligned environments
            out.append(" ")
            pos += 1
            continue

        _emit_plain(ch)
        pos += 1

    return re.sub(r" {2,}", " ", "".join(out)).strip()


def latex_to_readable_text(text: str) -> str:
    """Convert LaTeX math (``$...$``, ``$$...$$``, ``\\(...\\)``, ``\\[...\\]``) to Unicode."""
    if not text or ("$" not in text and "\\" not in text):
        return text

    out: list[str] = []
    for kind, content in split_math_segments(text):
        if kind == "text":
            out.append(content)
        else:
            out.append(_render_math(content, as_html=False))
    return "".join(out)


def latex_to_readable_html(text: str) -> str:
    """Convert plain text containing LaTeX math into escaped HTML with readable math.

    Non-math text is HTML-escaped; math spans (``$...$``, ``$$...$$``,
    ``\\(...\\)``, ``\\[...\\]``) are converted to Unicode symbols with
    ``<sup>`` / ``<sub>`` tags.
    """
    if not text:
        return ""
    if "$" not in text and "\\" not in text:
        return html.escape(text, quote=False)

    out: list[str] = []
    for kind, content in split_math_segments(text):
        if kind == "text":
            out.append(html.escape(content, quote=False))
        else:
            out.append(_render_math(content, as_html=True))
    return "".join(out)


def render_math_fragment_html(inner: str) -> str:
    """Render the inside of a LaTeX math expression (without delimiters) to safe HTML."""
    return _render_math(inner, as_html=True)
