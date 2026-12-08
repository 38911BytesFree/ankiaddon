from __future__ import annotations

from core.mathfmt import (
    dollars_to_mathjax,
    latex_to_readable_html,
    latex_to_readable_text,
)
from core.models import Card
from core.render import build_back_field, format_deck_summary_section


def test_dollars_to_mathjax_converts_inline_and_display_math():
    text = (
        r"三角形の内角の範囲（$0^\circ < C < 180^\circ$）で、"
        r"$\sin C = \frac{\sqrt{3}}{2}$ になる。"
        "\n\n$$x = \\frac{-b \\pm \\sqrt{b^2 - 4ac}}{2a}$$"
    )
    out = dollars_to_mathjax(text)
    assert out == (
        r"三角形の内角の範囲（\(0^\circ < C < 180^\circ\)）で、"
        r"\(\sin C = \frac{\sqrt{3}}{2}\) になる。"
        "\n\n\\[x = \\frac{-b \\pm \\sqrt{b^2 - 4ac}}{2a}\\]"
    )


def test_dollars_to_mathjax_preserves_currency_escaped_and_native_delimiters():
    assert dollars_to_mathjax("The book costs $15.") == "The book costs $15."
    assert dollars_to_mathjax("Between $5 and $10.") == "Between $5 and $10."
    assert dollars_to_mathjax("Range $5.00 to $10.00.") == "Range $5.00 to $10.00."
    assert dollars_to_mathjax("Total $10 + $20.") == "Total $10 + $20."
    assert dollars_to_mathjax(r"Literal \$x$ stays.") == r"Literal \$x$ stays."
    assert dollars_to_mathjax(r"Already \(a^2 + b^2\) and \[E = mc^2\].") == (
        r"Already \(a^2 + b^2\) and \[E = mc^2\]."
    )
    assert dollars_to_mathjax(r"Mixed $y$ and \(z\).") == r"Mixed \(y\) and \(z\)."


def test_dollars_to_mathjax_does_not_span_blank_lines():
    text = "First $5 paragraph.\n\nSecond $x$ paragraph."
    assert dollars_to_mathjax(text) == "First $5 paragraph.\n\nSecond \\(x\\) paragraph."


def test_latex_to_readable_text_converts_trig_degrees_fractions_and_roots():
    sample = (
        r"三角形の内角の範囲（$0^\circ < C < 180^\circ$）で、"
        r"$\sin C = \frac{\sqrt{3}}{2}$ になる角度を探すと、"
        r"単位円の $y$ 座標から $60^\circ$ と $120^\circ$ の2つが存在します。"
    )
    out = latex_to_readable_text(sample)
    assert out == (
        "三角形の内角の範囲（0° < C < 180°）で、"
        "sin C = √3/2 になる角度を探すと、"
        "単位円の y 座標から 60° と 120° の2つが存在します。"
    )


def test_latex_to_readable_text_handles_native_mathjax_and_unicode_scripts():
    assert latex_to_readable_text(r"\(a^2 + b^2 = c^2\)") == "a² + b² = c²"
    assert latex_to_readable_text(r"\[x_{i+1} = \frac{a + b}{2}\]") == "xᵢ₊₁ = (a + b)/2"
    assert latex_to_readable_text(r"\(\alpha \le \beta \neq \gamma\)") == "α ≤ β ≠ γ"
    assert latex_to_readable_text(r"$\sqrt[3]{8} = 2$") == "³√8 = 2"
    assert latex_to_readable_text(r"$\sqrt{x + 1}$") == "√(x + 1)"
    assert latex_to_readable_text("Costs $5 and $10.") == "Costs $5 and $10."


def test_latex_to_readable_html_escapes_html_and_renders_sup_sub():
    out = latex_to_readable_html(r"If $0^\circ < C < 180^\circ$ & $x_1^2 + y^2$, <tag>")
    assert "&lt; C &lt; 180°" in out
    assert "&amp;" in out
    assert "x<sub>1</sub><sup>2</sup> + y<sup>2</sup>" in out
    assert "&lt;tag&gt;" in out


def test_card_from_json_normalizes_dollar_latex_to_anki_mathjax():
    card = Card.from_json(
        {
            "front": (
                r"When $\sin C = \frac{\sqrt{3}}{2}$ "
                r"($0^\circ < C < 180^\circ$), find $C$."
            ),
            "back": r"$60^\circ, 120^\circ$",
            "explanation": r"Since $y = \frac{\sqrt{3}}{2}$ on the unit circle.",
            "source_quote": r"$\sin C = \frac{\sqrt{3}}{2}$",
            "tags": ["trigonometry"],
        }
    )
    assert card.front == (
        r"When \(\sin C = \frac{\sqrt{3}}{2}\) "
        r"(\(0^\circ < C < 180^\circ\)), find \(C\)."
    )
    assert card.back == r"\(60^\circ, 120^\circ\)"
    assert card.explanation == r"Since \(y = \frac{\sqrt{3}}{2}\) on the unit circle."
    assert card.source_quote == r"\(\sin C = \frac{\sqrt{3}}{2}\)"


def test_render_converts_dollar_latex_for_cards_and_readable_text_for_summary():
    back = build_back_field(
        r"$x < 3$",
        explanation=r"Because $x^2 < 9$ for $x > 0$.",
        quote=r"$x \in (0, 3)$",
    )
    assert r"\(x &lt; 3\)" in back
    assert r"\(x^2 &lt; 9\)" in back
    assert r"\(x \in (0, 3)\)" in back

    section = format_deck_summary_section(
        r"Range $0^\circ < C < 180^\circ$ and $\sin C = \frac{\sqrt{3}}{2}$.",
        date_str="2026-12-08",
    )
    assert "0° &lt; C &lt; 180°" in section
    assert "sin C = √3/2" in section
    assert "$" not in section
