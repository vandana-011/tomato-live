"""Minimal client for any OpenAI-compatible chat API that supports tool calling."""
import httpx

from app.config import settings


def enabled() -> bool:
    return bool(settings.ai_api_key and settings.ai_model)


def chat(messages: list[dict], tools: list[dict]) -> dict:
    """Return the assistant message. Raises on any provider problem."""
    res = httpx.post(f"{settings.ai_base_url.rstrip('/')}/chat/completions",
                     headers={"Authorization": f"Bearer {settings.ai_api_key}"},
                     json={"model": settings.ai_model, "messages": messages, "tools": tools},
                     timeout=settings.ai_timeout_seconds)
    res.raise_for_status()
    return res.json()["choices"][0]["message"]
