"""LLM provider abstraction.

Providers only turn a prompt into text. They never see the database, never
receive PayPal credentials, and their output is always validated by the caller
before anything is shown or stored.

Supported providers:
- "ollama": a local Ollama server (CONTEXT.md section 10). Uses only the Python
  standard library for HTTP.
- "none": AI disabled. Extraction reports that AI is not configured.

A hosted free tier (also allowed by CONTEXT.md) is not implemented yet because
no specific service has been chosen.
"""

import json
import urllib.error
import urllib.request
from typing import Protocol

from app.config import Settings


class ProviderNotConfigured(Exception):
    """AI is switched off or required settings are missing."""


class ProviderUnavailable(Exception):
    """The provider could not be reached or returned an error."""


class LLMProvider(Protocol):
    name: str
    model: str

    def generate_json(self, system: str, user: str, schema: dict) -> str:
        """Return the model's raw text answer, expected to be a JSON document."""
        ...


class OllamaProvider:
    name = "ollama"

    def __init__(self, base_url: str, model: str, timeout_seconds: float):
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.timeout_seconds = timeout_seconds

    def generate_json(self, system: str, user: str, schema: dict) -> str:
        payload = {
            "model": self.model,
            "stream": False,
            "format": schema,  # Ollama structured outputs: constrain to this JSON schema
            "options": {"temperature": 0},
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
        }
        request = urllib.request.Request(
            f"{self.base_url}/api/chat",
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=self.timeout_seconds) as response:
                body = json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            raise ProviderUnavailable(f"The AI model server returned HTTP {exc.code}.") from exc
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            raise ProviderUnavailable("The AI model server could not be reached.") from exc
        except json.JSONDecodeError as exc:
            raise ProviderUnavailable("The AI model server returned an unreadable response.") from exc

        content = (body.get("message") or {}).get("content") if isinstance(body, dict) else None
        if not isinstance(content, str):
            raise ProviderUnavailable("The AI model server returned no message content.")
        return content


def build_provider(settings: Settings) -> LLMProvider:
    provider = settings.llm_provider.strip().lower()
    if provider in ("", "none"):
        raise ProviderNotConfigured("AI extraction is turned off (LLM_PROVIDER=none).")
    if provider != "ollama":
        raise ProviderNotConfigured(f"Unsupported LLM_PROVIDER '{settings.llm_provider}'. Use 'ollama' or 'none'.")
    if not settings.llm_model.strip():
        raise ProviderNotConfigured("No AI model is configured. Set LLM_MODEL in .env.")
    return OllamaProvider(settings.ollama_base_url, settings.llm_model.strip(), settings.llm_timeout_seconds)


def describe_status(settings: Settings) -> tuple[bool, str, str]:
    """(configured, provider label, message) without revealing URLs or secrets."""
    try:
        provider = build_provider(settings)
    except ProviderNotConfigured as exc:
        return False, settings.llm_provider.strip().lower() or "none", str(exc)
    return True, provider.name, f"AI extraction uses {provider.name} model '{provider.model}'."
