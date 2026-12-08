from __future__ import annotations

import pytest

from core.chat import (
    build_chat_contents,
    card_context_block,
    chat_system_prompt,
    clean_card_html,
    extract_answer_section,
    extract_image_filenames,
    format_card_preview,
    markdown_to_html,
)
from core.errors import ProviderError, ResponseFormatError
from core.gemini import GeminiProvider, _extract_text
from core.models import CardContext, ChatMessage, SourceImage
from core.provider import ProxyProvider


def test_clean_card_html_strips_markup_sounds_styles_and_preserves_math():
    raw = (
        "<style>.card { font-size: 20px; }</style>"
        "<script>console.log('x')</script>"
        "<div>When a &lt; b &amp; c &gt; 0, what happens?<br>"
        "Second line [sound:voice.mp3]</div>"
    )
    cleaned = clean_card_html(raw)
    assert cleaned == "When a < b & c > 0, what happens?\nSecond line"


def test_clean_card_html_handles_cloze_and_tables():
    raw = (
        "<p>Capital of France: {{c1::Paris::city}}</p>"
        "<table><tr><td>A</td><td>B</td></tr></table>"
    )
    cleaned = clean_card_html(raw)
    assert "Capital of France: Paris" in cleaned
    assert "A | B" in cleaned


def test_extract_answer_section_splits_on_answer_hr():
    html_str = "Front text<hr id=answer>Back text"
    assert extract_answer_section(html_str) == "Back text"

    html_quoted = 'Front<hr class="x" id="answer">Only back'
    assert extract_answer_section(html_quoted) == "Only back"

    assert extract_answer_section("No separator") == "No separator"


def test_extract_image_filenames_filters_remote_and_deduplicates():
    raw = (
        '<img src="diagram%201.png">'
        "<img src='chart&amp;2.jpg'>"
        '<img src="diagram%201.png">'
        '<img src=plain.webp>'
        '<img src="https://example.com/a.png">'
        '<img src="data:image/png;base64,AAA">'
    )
    assert extract_image_filenames(raw) == ["diagram 1.png", "chart&2.jpg", "plain.webp"]


def test_format_card_preview_truncates_long_questions():
    assert format_card_preview(None) == "No card open"
    ctx = CardContext(card_id=1, note_id=1, question_html="<b>" + ("word " * 30) + "</b>")
    preview = format_card_preview(ctx, max_len=30)
    assert len(preview) <= 30
    assert preview.endswith("…")


def test_card_context_block_hides_back_before_flip():
    ctx = CardContext(
        card_id=10,
        note_id=20,
        deck_name="Biology",
        deck_summary="Summary — 2026-12-04\nCellular respiration overview.",
        notetype_name="Basic",
        tags=["cells"],
        fields=[
            ("Front", "What is ATP?"),
            ("Back", "Adenosine triphosphate"),
            ("Extra", "Secret"),
        ],
        question_html="What is ATP?",
        answer_html="What is ATP?<hr id=answer>Adenosine triphosphate",
        answer_shown=False,
    )
    block = card_context_block(ctx)
    assert "What is ATP?" in block
    assert "Cellular respiration overview." in block
    assert "Adenosine triphosphate" not in block
    assert "Secret" not in block
    assert "NOT flipped" in block


def test_clean_card_html_separates_details_and_summary():
    raw = "<details><summary>Summary — 2026-12-04</summary><div>Line one</div></details>"
    assert clean_card_html(raw) == "Summary — 2026-12-04\nLine one"


def test_card_context_block_includes_back_and_extra_fields_after_flip():
    ctx = CardContext(
        card_id=10,
        note_id=20,
        deck_name="Biology",
        notetype_name="Basic",
        tags=["cells"],
        fields=[
            ("Front", "What is ATP?"),
            ("Back", "Adenosine triphosphate"),
            ("Explanation", "Main energy currency of the cell."),
        ],
        question_html="What is ATP?",
        answer_html="What is ATP?<hr id=answer>Adenosine triphosphate",
        answer_shown=True,
    )
    block = card_context_block(ctx)
    assert "Front / Question:\nWhat is ATP?" in block
    assert "Back / Answer:\nAdenosine triphosphate" in block
    assert "Explanation: Main energy currency of the cell." in block
    assert "has flipped the card" in block


def test_chat_system_prompt_handles_no_card_and_level():
    prompt = chat_system_prompt(None, level="university")
    assert "university student" in prompt
    assert "No flashcard is currently open" in prompt


def test_build_chat_contents_attaches_images_once_on_first_user_turn():
    img = SourceImage(data=b"jpegbytes", mime_type="image/jpeg")
    msgs = [
        ChatMessage(role="user", text="What is shown here?"),
        ChatMessage(role="model", text="It is a nephron."),
        ChatMessage(role="user", text="Which part filters blood?"),
    ]
    contents = build_chat_contents(msgs, images=[img])
    assert len(contents) == 3
    assert contents[0]["role"] == "user"
    assert len(contents[0]["parts"]) == 2
    assert "inline_data" in contents[0]["parts"][0]
    assert contents[0]["parts"][1] == {"text": "What is shown here?"}
    assert contents[1] == {"role": "model", "parts": [{"text": "It is a nephron."}]}
    assert contents[2] == {"role": "user", "parts": [{"text": "Which part filters blood?"}]}


def test_build_chat_contents_rejects_empty_messages():
    with pytest.raises(ValueError, match="empty"):
        build_chat_contents([])


def test_markdown_to_html_escapes_html_and_formats_basic_markdown():
    rendered = markdown_to_html(
        "Hello <script>alert(1)</script>\n\n"
        "**Bold** and *italic* and `code`.\n\n- One\n- Two\n\n```\nx = 1\n```"
    )
    assert "<script>" not in rendered
    assert "&lt;script&gt;" in rendered
    assert "<b>Bold</b>" in rendered
    assert "<i>italic</i>" in rendered
    assert "<code" in rendered and "code</code>" in rendered
    assert "<ul>" in rendered or "<ul " in rendered
    assert "<li>One</li>" in rendered
    assert "<pre" in rendered and "x = 1" in rendered


def test_markdown_to_html_renders_latex_math_outside_code_and_preserves_code_dollars():
    rendered = markdown_to_html(
        "### ③ なぜ角度が2つあるのか？\n"
        "三角形の内角の範囲（$0^\\circ < C < 180^\\circ$）で、"
        "$\\sin C = \\frac{\\sqrt{3}}{2}$。\n"
        "- **$C = 60^\\circ$** のとき：$a * b$ と $c * d$\n"
        "- Inline code `$x$` stays literal.\n\n"
        "$$\nx = \\frac{-b \\pm \\sqrt{b^2 - 4ac}}{2a}\n$$"
    )
    assert "0° &lt; C &lt; 180°" in rendered
    assert "sin C = √3/2" in rendered
    assert "<b>C = 60°</b>" in rendered
    assert "<i>" not in rendered
    assert ">$x$</code>" in rendered
    assert "x = (-b ± √(b<sup>2</sup> - 4ac))/(2a)" in rendered


def test_format_card_preview_renders_mathjax_as_readable_text():
    ctx = CardContext(
        card_id=1,
        note_id=1,
        question_html=r"Find \(\sin 60^\circ\) when \(0^\circ &lt; C &lt; 180^\circ\)",
    )
    preview = format_card_preview(ctx, max_len=100)
    assert preview == "Find sin 60° when 0° < C < 180°"


def test_gemini_provider_chat_sends_payload_and_returns_text(monkeypatch):
    captured = {}

    def fake_post(url, api_key, payload, **kwargs):
        captured["url"] = url
        captured["api_key"] = api_key
        captured["payload"] = payload
        return {
            "candidates": [
                {"content": {"parts": [{"text": "ATP stores energy in phosphate bonds."}]}}
            ]
        }

    monkeypatch.setattr("core.gemini._post", fake_post)
    provider = GeminiProvider(api_key="test-key", model="gemini-3.6-flash", level="university")
    ctx = CardContext(
        card_id=1,
        note_id=2,
        deck_name="Biochem",
        question_html="What does ATP stand for?",
        answer_shown=False,
    )
    reply = provider.chat([ChatMessage(role="user", text="Give me a hint")], card_context=ctx)
    assert reply == "ATP stores energy in phosphate bonds."
    assert captured["url"].endswith("/models/gemini-3.6-flash:generateContent")
    assert captured["api_key"] == "test-key"
    assert "Biochem" in captured["payload"]["systemInstruction"]["parts"][0]["text"]
    assert captured["payload"]["contents"][0]["parts"][0]["text"] == "Give me a hint"


def test_extract_text_chat_max_tokens_message():
    with pytest.raises(ResponseFormatError, match="focused question"):
        _extract_text(
            {"candidates": [{"finishReason": "MAX_TOKENS", "content": {"parts": []}}]},
            source_noun="message",
        )


def test_proxy_provider_chat_raises_clear_error():
    proxy = ProxyProvider("https://example.test/generate", "tok")
    with pytest.raises(ProviderError, match="does not support card chat"):
        proxy.chat([ChatMessage(role="user", text="Hi")])
