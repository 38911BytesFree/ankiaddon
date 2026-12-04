"""Provider selection.

Everything upstream of this module talks to the `Provider` protocol, so swapping
a user's own key for a server you run later is a config change plus one class —
no changes at the call sites, no changes to the UI.
"""

from __future__ import annotations

from typing import Callable, Protocol

from .errors import ConfigError, ProviderError
from .gemini import GeminiProvider
from .models import Card, CardContext, ChatMessage, PageReading, SourceImage, TextBox
from .prompts import DEFAULT_LEVEL


class Provider(Protocol):
    def read_page(
        self,
        image: SourceImage,
        deck_hint: str = "",
        should_cancel: Callable[[], bool] | None = None,
    ) -> PageReading: ...

    def write_card(
        self,
        transcript: str,
        passage: str,
        deck_hint: str = "",
        should_cancel: Callable[[], bool] | None = None,
    ) -> Card: ...

    def write_card_from_image(
        self,
        marked_image: SourceImage,
        boxes: list[TextBox],
        deck_hint: str = "",
        question_hint: str = "",
        is_line: bool = True,
        should_cancel: Callable[[], bool] | None = None,
    ) -> Card: ...

    def summarize_batch(
        self,
        summaries: list[tuple[str, str]],
        deck_hint: str = "",
        should_cancel: Callable[[], bool] | None = None,
    ) -> str: ...

    def chat(
        self,
        messages: list[ChatMessage],
        card_context: CardContext | None = None,
        should_cancel: Callable[[], bool] | None = None,
    ) -> str: ...


class ProxyProvider:
    """Calls a backend you operate, which holds the real API key.

    Left as a stub deliberately. It exists so the seam is real and tested-against
    rather than hypothetical; fill it in only if you decide to host a service.
    Your endpoint should accept the image, enforce a per-user quota, and return
    the same `{"transcript": ..., "summary": ..., "cards": [...]}` shape the
    model produces; `transcript` and `summary` may be omitted.
    """

    def __init__(self, url: str, token: str, level: str = DEFAULT_LEVEL) -> None:
        self.url = url
        self.token = token
        self.level = level

    def read_page(
        self,
        image: SourceImage,
        deck_hint: str = "",
        should_cancel: Callable[[], bool] | None = None,
    ) -> PageReading:
        import base64

        from .gemini import _requests, parse_page

        requests = _requests()
        try:
            resp = requests.post(
                self.url,
                headers={
                    "Authorization": f"Bearer {self.token}",
                    "Content-Type": "application/json",
                },
                json={
                    "image_b64": base64.standard_b64encode(image.data).decode("ascii"),
                    "mime_type": image.mime_type,
                    "deck_hint": deck_hint,
                    "level": self.level,
                },
                timeout=180,
            )
        except requests.exceptions.RequestException as exc:
            raise ProviderError(f"Could not reach the proxy at {self.url}: {exc}") from exc

        if resp.status_code != 200:
            raise ProviderError(f"Proxy returned HTTP {resp.status_code}: {resp.text[:300]}")
        return parse_page(resp.text)

    def write_card(
        self,
        transcript: str,
        passage: str,
        deck_hint: str = "",
        should_cancel: Callable[[], bool] | None = None,
    ) -> Card:
        raise ProviderError(
            "The proxy backend cannot write a card for an underlined passage yet. "
            "Type the question yourself instead."
        )

    def write_card_from_image(
        self,
        marked_image: SourceImage,
        boxes: list[TextBox],
        deck_hint: str = "",
        question_hint: str = "",
        is_line: bool = True,
        should_cancel: Callable[[], bool] | None = None,
    ) -> Card:
        raise ProviderError(
            "The proxy backend cannot write a card from an image underline yet. "
            "Type both the question and answer yourself instead."
        )

    def summarize_batch(
        self,
        summaries: list[tuple[str, str]],
        deck_hint: str = "",
        should_cancel: Callable[[], bool] | None = None,
    ) -> str:
        parts = [text.strip() for _, text in summaries if text.strip()]
        return "\n\n".join(parts)

    def chat(
        self,
        messages: list[ChatMessage],
        card_context: CardContext | None = None,
        should_cancel: Callable[[], bool] | None = None,
    ) -> str:
        raise ProviderError("The proxy backend does not support card chat yet.")


def build_provider(config: dict) -> Provider:
    """Construct the provider named by config, with clear errors when unusable."""
    backend = (config.get("backend") or "gemini_direct").strip()
    level = config.get("card_level") or DEFAULT_LEVEL

    if backend == "gemini_direct":
        api_key = (config.get("api_key") or "").strip()
        model = (config.get("model") or "").strip()
        if not api_key:
            raise ConfigError(
                "No API key set yet.\n\n"
                "Open Tools → Photo to Flashcards → Settings… to add one. "
                "You can create a free key at https://aistudio.google.com/apikey"
            )
        if not model:
            raise ConfigError(
                "No model selected yet.\n\n"
                "Open Tools → Photo to Flashcards → Settings… and choose one from the list."
            )
        return GeminiProvider(api_key, model, level)

    if backend == "proxy":
        url = (config.get("proxy_url") or "").strip()
        if not url:
            raise ConfigError("Backend is set to 'proxy' but 'proxy_url' is empty.")
        if not url.startswith("https://"):
            raise ConfigError("proxy_url must use HTTPS to protect your credentials.")
        return ProxyProvider(url, (config.get("proxy_token") or "").strip(), level)

    raise ConfigError(
        f"Unknown backend '{backend}'. Valid values are 'gemini_direct' and 'proxy'."
    )
