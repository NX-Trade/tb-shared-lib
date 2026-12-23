"""One class per provider: a question becomes its HTTP call, and its reply becomes an answer.

To add a provider: add it to ``ApiProviderEnum`` (and its rate limit), write a class here with
``provider``, ``configured`` and ``ask``, and list it in ``BACKENDS``. Nothing else changes; the
gateway does the ordering, failover, budget and recording.
"""

import dataclasses
import os
from dataclasses import dataclass
from typing import Any, Optional, Protocol

from tb_utils.ai.schema import to_strict_json_schema
from tb_utils.http.breaker import BreakerConfig
from tb_utils.http.client import ExternalClient
from tb_utils.http.errors import AiSchemaInvalid
from tb_utils.http.gemini import GEMINI_BREAKER, GeminiClient, GeminiConfig
from tb_utils.http.providers import ApiProviderEnum

NO_THINKING = "none"


@dataclass(frozen=True)
class Question:  # pylint: disable=too-many-instance-attributes
    """What to ask, independent of the provider."""

    system: str
    user: str
    schema: dict[str, Any]
    max_output_tokens: int  # the size of the answer; room to think is added by the backend
    effort: str
    timeout: float
    correlation_id: str


@dataclass(frozen=True)
class Answer:  # pylint: disable=too-many-instance-attributes
    """A provider's reply. ``text`` should be JSON; the gateway parses and validates it."""

    text: str
    model: str
    prompt_tokens: int
    completion_tokens: int  # the visible answer, without thinking
    thought_tokens: int
    finish_reason: str
    key_index: int = 0
    cost_inr: Optional[float] = None  # only when the provider's client prices its own calls


class Backend(Protocol):
    """What the gateway needs from a provider."""

    provider: ApiProviderEnum
    breaker: BreakerConfig

    @property
    def configured(self) -> bool:
        """True when this provider has an API key."""

    def ask(self, model: str, question: Question) -> Answer:
        """One answer from ``model``; raises a typed ``ExternalApiError`` on any failure."""


# Jobs run minutes apart. On 23 Dec 2026 every call on a connection idle for 8 minutes or more
# hung for the full 60 s, and every call on a fresh one was answered in 1-7 s.
MAX_IDLE_SECONDS = 30.0


class _HttpBackend:
    """Shared wiring: one recorded, rate-limited, circuit-broken HTTP client; one attempt a call."""

    provider: ApiProviderEnum
    # An overloaded model stays overloaded for minutes: back off properly instead of probing.
    breaker = BreakerConfig(max_failures=5, reset_timeout_seconds=600.0)

    def __init__(
        self, redis_client: Any, session_factory: Any, external: Optional[ExternalClient] = None
    ) -> None:
        self._redis = redis_client
        self._external = external or ExternalClient(
            provider=self.provider,
            redis_client=redis_client,
            session_factory=session_factory,
            breaker_config=self.breaker,
            max_attempts=1,  # the retry is the next model
            max_idle_seconds=MAX_IDLE_SECONDS,
        )


class OpenAiBackend(_HttpBackend):
    """OpenAI's Responses API with strict structured output."""

    provider = ApiProviderEnum.OPENAI
    URL = "https://api.openai.com/v1/responses"
    # max_output_tokens caps thinking and answer together; too small and the answer is cut off.
    THINKING_ROOM = 8000

    @property
    def configured(self) -> bool:
        return bool(self._key())

    @staticmethod
    def _key() -> str:
        return (os.getenv("OPENAI_API_KEY") or "").strip()

    def ask(self, model: str, question: Question) -> Answer:
        thinks = question.effort != NO_THINKING
        body = {
            "model": model,
            "input": [
                {"role": "system", "content": question.system},
                {"role": "user", "content": question.user},
            ],
            "text": {
                "format": {
                    "type": "json_schema",
                    "name": "answer",
                    "strict": True,
                    "schema": to_strict_json_schema(question.schema),
                }
            },
            "reasoning": {"effort": question.effort},
            "max_output_tokens": question.max_output_tokens + (self.THINKING_ROOM if thinks else 0),
            "store": False,  # OpenAI keeps no copy to retrieve; ours is in external_api_request
        }
        response = self._external.request(
            "POST",
            self.URL,
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {self._key()}",
            },
            json_data=body,
            correlation_id=question.correlation_id,
            timeout=question.timeout,
        )
        return self._answer(response, model, question.correlation_id)

    def _answer(self, response: Any, model: str, correlation_id: str) -> Answer:
        try:
            payload = response.json()
        except ValueError as exc:
            raise AiSchemaInvalid(
                "OpenAI returned a non-JSON body", provider="OPENAI", correlation_id=correlation_id
            ) from exc
        parts = [
            part
            for item in payload.get("output") or []
            if item.get("type") == "message"
            for part in item.get("content") or []
        ]
        refusal = next((p.get("refusal") for p in parts if p.get("type") == "refusal"), None)
        reason = (payload.get("incomplete_details") or {}).get("reason")
        usage = payload.get("usage") or {}
        thought = int((usage.get("output_tokens_details") or {}).get("reasoning_tokens") or 0)
        return Answer(
            text="".join(p.get("text", "") for p in parts if p.get("type") == "output_text"),
            model=payload.get("model") or model,
            prompt_tokens=int(usage.get("input_tokens") or 0),
            completion_tokens=max(int(usage.get("output_tokens") or 0) - thought, 0),
            thought_tokens=thought,
            finish_reason=str("refusal" if refusal else reason or payload.get("status") or ""),
        )


class GeminiBackend(_HttpBackend):
    """Gemini through :class:`GeminiClient`, which owns its key rotation and quota pause."""

    provider = ApiProviderEnum.GEMINI
    breaker = GEMINI_BREAKER

    def __init__(
        self,
        redis_client: Any,
        session_factory: Any,
        external: Optional[ExternalClient] = None,
        config: Optional[GeminiConfig] = None,
    ) -> None:
        super().__init__(redis_client, session_factory, external)
        # The daily limits are the gateway's, across every provider.
        self._config = dataclasses.replace(
            config or GeminiConfig.from_env(), max_calls_per_day=0, daily_budget_inr=0.0
        )

    @property
    def configured(self) -> bool:
        return bool(self._config.api_keys)

    def ask(self, model: str, question: Question) -> Answer:
        config = self._config
        if question.effort == NO_THINKING:
            config = dataclasses.replace(config, thinking_budget=0)
        client = GeminiClient(
            self._redis, config, external=self._external, timeout=question.timeout
        )
        result = client.generate(
            question.system,
            question.user,
            question.schema,
            models=(model,),
            max_output_tokens=question.max_output_tokens,
            correlation_id=question.correlation_id,
        )
        return Answer(
            text=result.text,
            model=result.model,
            prompt_tokens=result.prompt_tokens,
            completion_tokens=result.completion_tokens,
            thought_tokens=result.thought_tokens,
            finish_reason=result.finish_reason,
            key_index=result.key_index,
            cost_inr=result.cost_inr,
        )


BACKENDS: dict[ApiProviderEnum, type[_HttpBackend]] = {
    ApiProviderEnum.OPENAI: OpenAiBackend,
    ApiProviderEnum.GEMINI: GeminiBackend,
}
