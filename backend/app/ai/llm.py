"""The language model behind a small interface, so the provider can be swapped and tests need none.

`GeminiModel` talks to Google's REST API directly: one POST per call, and the whole conversation is
sent each time (the server keeps no session for us).
"""

from __future__ import annotations

import logging
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from typing import Any, Protocol

import httpx

from app.core.config import Settings
from app.core.errors import ExternalServiceError, ServiceUnavailableError

logger = logging.getLogger(__name__)
RETRY_WAITS = (1.0, 3.0)  # seconds before the 2nd and 3rd attempt
MAX_QUOTA_WAIT = 5.0  # a longer wait is the user's decision, not ours


@dataclass(frozen=True)
class ToolSpec:
    name: str
    description: str
    parameters: dict[str, Any]


@dataclass(frozen=True)
class ToolCall:
    name: str
    arguments: dict[str, Any]
    id: str | None = None


@dataclass(frozen=True)
class UserTurn:
    text: str


@dataclass(frozen=True)
class ModelTurn:
    text: str
    calls: list[ToolCall] = field(default_factory=list)
    # The provider's own message, sent back unchanged: Gemini signs its reasoning and rejects a
    # tool conversation in which a signature was dropped.
    raw: dict[str, Any] | None = None


@dataclass(frozen=True)
class ToolTurn:
    results: list[tuple[ToolCall, dict[str, Any]]]


Turn = UserTurn | ModelTurn | ToolTurn


class ChatModel(Protocol):
    name: str

    def generate(
        self, system: str, turns: Sequence[Turn], tools: Sequence[ToolSpec] = ()
    ) -> ModelTurn: ...


class GeminiModel:
    def __init__(
        self,
        api_key: str,
        model: str,
        base_url: str,
        timeout: float,
        *,
        transport: httpx.BaseTransport | None = None,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self.name = model
        self._url = f"{base_url.rstrip('/')}/models/{model}:generateContent"
        # In a header, not in the URL: URLs end up in logs.
        self._headers = {"x-goog-api-key": api_key}
        self._timeout = timeout
        self._transport = transport
        self._sleep = sleep

    def generate(
        self, system: str, turns: Sequence[Turn], tools: Sequence[ToolSpec] = ()
    ) -> ModelTurn:
        body: dict[str, Any] = {
            "systemInstruction": {"parts": [{"text": system}]},
            "contents": [_content(t) for t in turns],
            "generationConfig": {
                "maxOutputTokens": 4096,  # includes the model's hidden reasoning
                "thinkingConfig": {"thinkingLevel": "LOW"},
            },
        }
        if tools:
            body["tools"] = [
                {
                    "functionDeclarations": [
                        {"name": t.name, "description": t.description}
                        | ({"parameters": t.parameters} if t.parameters.get("properties") else {})
                        for t in tools
                    ]
                }
            ]
        return _reply(self._post(body))

    def _post(self, body: dict[str, Any]) -> dict[str, Any]:
        attempts = len(RETRY_WAITS) + 1
        for attempt in range(1, attempts + 1):
            problem = "no answer"
            try:
                with httpx.Client(timeout=self._timeout, transport=self._transport) as client:
                    response = client.post(self._url, json=body, headers=self._headers)
            except httpx.TimeoutException:
                # Not retried: another wait this long would outlast the browser's patience.
                raise ExternalServiceError(
                    "The language model took too long to answer. Try again.", code="LLM_TIMEOUT"
                ) from None
            except httpx.HTTPError as exc:
                problem = type(exc).__name__
            else:
                if response.status_code == 200:
                    data: dict[str, Any] = response.json()
                    return data
                problem = f"HTTP {response.status_code}"
                if response.status_code not in (408, 429) and response.status_code < 500:
                    raise _refused(response)
                if response.status_code == 429:
                    daily, wait = _quota(response)
                    if daily or wait > MAX_QUOTA_WAIT:
                        raise _limit_reached(daily)
            if attempt < attempts:
                logger.warning("gemini: %s, retrying", problem)
                self._sleep(RETRY_WAITS[attempt - 1])
        if problem == "HTTP 429":
            raise _limit_reached(daily=False)
        raise ExternalServiceError(
            f"The language model could not be reached ({problem})", code="LLM_UNAVAILABLE"
        )


def _quota(response: httpx.Response) -> tuple[bool, float]:
    """(is it the daily limit?, seconds Google asks us to wait). Unknown = (False, 0)."""
    daily, wait = False, 0.0
    try:
        for detail in response.json()["error"].get("details", []):
            daily |= any("PerDay" in v.get("quotaId", "") for v in detail.get("violations", []))
            if "retryDelay" in detail:
                wait = float(str(detail["retryDelay"]).rstrip("s"))
    except (ValueError, KeyError, TypeError, AttributeError):
        logger.warning("gemini: could not read the quota details")
    return daily, wait


def _limit_reached(daily: bool) -> ServiceUnavailableError:
    if daily:
        message = (
            "Today's free Gemini limit for this model is used up. It resets at midnight Pacific "
            "time (early afternoon in India). Another GEMINI_MODEL in .env has its own limit."
        )
    else:
        message = "Too many questions in a short time for the free Gemini limit. Wait a minute."
    return ServiceUnavailableError(message, code="LLM_RATE_LIMITED")


def _refused(response: httpx.Response) -> ServiceUnavailableError:
    """4xx: our request or key is wrong. Log Google's reason; never the request or the key."""
    try:
        reason = str(response.json()["error"]["message"])[:300]
    except (ValueError, KeyError, TypeError):
        reason = "no reason given"
    logger.error("gemini refused the request: HTTP %s: %s", response.status_code, reason)
    if response.status_code in (401, 403) or "api key" in reason.lower():
        return ServiceUnavailableError(
            "Google rejected the API key. Check GEMINI_API_KEY in .env", code="LLM_KEY_REJECTED"
        )
    if response.status_code == 404:
        return ServiceUnavailableError(
            "Google does not know this model. Check GEMINI_MODEL in .env", code="LLM_MODEL_UNKNOWN"
        )
    return ServiceUnavailableError(
        "The language model refused the request (details are in the server log)", code="LLM_REFUSED"
    )


def _content(turn: Turn) -> dict[str, Any]:
    if isinstance(turn, UserTurn):
        return {"role": "user", "parts": [{"text": turn.text}]}
    if isinstance(turn, ModelTurn):
        return turn.raw or {"role": "model", "parts": [{"text": turn.text}]}
    return {
        "role": "user",
        "parts": [
            {
                "functionResponse": {"name": call.name, "response": result}
                | ({"id": call.id} if call.id else {})
            }
            for call, result in turn.results
        ],
    }


def _reply(data: dict[str, Any]) -> ModelTurn:
    candidate = (data.get("candidates") or [{}])[0]
    content = candidate.get("content") or {}
    parts = content.get("parts") or []
    calls = [
        ToolCall(c["name"], dict(c.get("args") or {}), c.get("id"))
        for c in (p["functionCall"] for p in parts if "functionCall" in p)
    ]
    text = "".join(p.get("text", "") for p in parts if not p.get("thought")).strip()
    if not text and not calls:
        reason = (data.get("promptFeedback") or {}).get("blockReason") or candidate.get(
            "finishReason", "no candidates"
        )
        raise ExternalServiceError(
            f"The language model returned no answer ({reason}). Try rephrasing the question.",
            code="LLM_EMPTY",
        )
    if candidate.get("finishReason") == "MAX_TOKENS" and not calls:
        text += " ..."
    return ModelTurn(text, calls, content)


def get_chat_model(settings: Settings) -> ChatModel | None:
    """None when no key is set: the assistant is then switched off, not broken."""
    if settings.gemini_api_key is None:
        return None
    return GeminiModel(
        settings.gemini_api_key.get_secret_value(),
        settings.gemini_model,
        settings.gemini_base_url,
        settings.llm_timeout_seconds,
    )
