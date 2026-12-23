"""The AI gateway: ask the first model, fall over to the next, record every attempt.

* **Order** comes from :class:`AiConfig`. Any failure of a model (timeout, outage, quota, a wrong
  key, an answer that breaks the schema or the caller's own ``validate``) asks the next one.
* **Recorded twice**: the full request and response in ``external_api_request`` (redacted), and one
  readable ``ai_call`` row per attempt (what for, which model, tokens, cost, time, outcome).
* **Budget**: calls and estimated rupees per IST day across all providers; past either,
  :class:`AiBudgetExceeded`.

It never answers for a model: when every model fails the caller gets a typed ``ExternalApiError``
and degrades, and a failure is never an approval.
"""

import dataclasses
import datetime as dt
import json
import logging
import time
import uuid
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any, Optional

from tb_utils.ai.backends import BACKENDS, Answer, Backend, Question
from tb_utils.ai.config import AiConfig, AiPurposeEnum, AiTarget
from tb_utils.config.db_session import SessionLocal
from tb_utils.http.breaker import RedisCircuitBreaker
from tb_utils.http.client import _independent_session
from tb_utils.http.errors import (
    AiBudgetExceeded,
    AiSchemaInvalid,
    CircuitOpen,
    ExternalApiError,
    RateLimited,
)
from tb_utils.http.providers import ApiProviderEnum, EndpointClassEnum
from tb_utils.models.ai_call import AiCall, AiCallStatusEnum
from tb_utils.redis.keys import (
    get_ai_alert_key,
    get_ai_daily_counter_key,
    get_gemini_cooldown_key,
)
from tb_utils.telegram import send_telegram_alert
from tb_utils.time import IST

logger = logging.getLogger(__name__)

DEFAULT_MAX_OUTPUT_TOKENS = 700
COUNTER_TTL_SECONDS = 3 * 24 * 3600
ALERT_DEBOUNCE_SECONDS = 3600
# The model was not really asked (breaker open, quota, our limiter): a failed answer says more.
NOT_ASKED = (CircuitOpen, RateLimited)


@dataclass(frozen=True)
class AiResult:  # pylint: disable=too-many-instance-attributes
    """One successful structured answer, with what is needed to audit it."""

    text: str
    parsed: Any
    value: Any  # what ``validate`` returned; ``parsed`` when the caller gave none
    provider: str
    model: str
    key_index: int
    prompt_tokens: int
    completion_tokens: int
    thought_tokens: int
    latency_ms: int
    cost_inr: float
    correlation_id: str
    finish_reason: str
    fallback_used: bool


@dataclass(frozen=True)
class _Subject:
    """What the call is about: copied onto every attempt's row."""

    purpose: str
    symbol: Optional[str] = None
    signal_id: Optional[int] = None
    reference: Optional[str] = None


def _today_ist() -> str:
    return dt.datetime.now(IST).strftime("%Y-%m-%d")


class AiClient:
    """Structured-JSON answers from the first model that can give one."""

    def __init__(
        self,
        redis_client: Any,
        config: AiConfig,
        session_factory: Any,
        backends: Optional[Mapping[ApiProviderEnum, Backend]] = None,
    ) -> None:
        """``session_factory`` is required so nobody forgets it: None records nothing (tests)."""
        self._redis = redis_client
        self._config = config
        self._session_factory = session_factory
        self._backends: Mapping[ApiProviderEnum, Backend] = backends or {
            provider: backend(redis_client, session_factory)
            for provider, backend in BACKENDS.items()
        }

    @property
    def config(self) -> AiConfig:
        """The settings this client runs with."""
        return self._config

    def targets(self, purpose: str) -> tuple[AiTarget, ...]:
        """The models that can be asked for this job, in order: those whose provider has a key."""
        return tuple(
            t
            for t in self._config.targets_for(purpose)
            if (backend := self._backends.get(t.provider)) is not None and backend.configured
        )

    def generate(
        self,
        purpose: AiPurposeEnum,
        system: str,
        user: str,
        response_schema: dict[str, Any],
        *,
        max_output_tokens: int = DEFAULT_MAX_OUTPUT_TOKENS,
        effort: Optional[str] = None,
        validate: Optional[Callable[[Any], Any]] = None,
        symbol: Optional[str] = None,
        signal_id: Optional[int] = None,
        reference: Optional[str] = None,
    ) -> AiResult:
        """Ask for a JSON answer that fits ``response_schema``.

        Args:
            purpose: What the answer is for (recorded; also picks a per-job model override).
            system: Instructions.
            user: The question and its data.
            response_schema: JSON schema of the answer (Gemini's form; converted if needed).
            max_output_tokens: Size of the answer itself; thinking gets extra room.
            effort: How hard a model thinks (``none``..``high``); default from the settings.
            symbol: Stock or index the question is about; stored on the ``ai_call`` row.
            signal_id: Signal the question is about; stored on the row.
            reference: Any other id that finds the question again; stored on the row.
            validate: Checks the parsed answer and may convert it (``AiResult.value``). An
                ``ExternalApiError`` from it counts as this model failing, so the next one is asked.
            symbol, signal_id, reference: What the call is about, for the AI Requests page.

        Raises:
            ValueError: no model with an API key is configured.
            AiBudgetExceeded: today's calls or rupees are used up; nothing was asked.
            ExternalApiError: every model failed; the last failed answer's error (or the last
            refusal, when no model was really asked).
        """
        targets = self.targets(purpose)
        if not targets:
            raise ValueError(
                "No AI model configured: set AI_MODELS and OPENAI_API_KEY or GEMINI_API_KEY."
            )
        self._check_budget()
        subject = _Subject(str(purpose), symbol, signal_id, reference)
        call_id = uuid.uuid4().hex
        errors: list[ExternalApiError] = []
        for position, target in enumerate(targets):
            question = Question(
                system=system,
                user=user,
                schema=response_schema,
                max_output_tokens=max_output_tokens,
                effort=effort or self._config.effort,
                timeout=self._config.timeout_seconds,
                correlation_id=f"{call_id}-{position}",  # finds the stored HTTP call
            )
            try:
                return self._attempt(target, question, subject, call_id, position, validate)
            except ExternalApiError as exc:
                errors.append(exc)
                logger.warning(
                    "AI %s: %s/%s failed (%s: %s); %s",
                    purpose,
                    target.provider.name,
                    target.model,
                    exc.code,
                    exc.message,
                    "asking the next model" if position + 1 < len(targets) else "no model left",
                )
        asked = [e for e in errors if not isinstance(e, NOT_ASKED)]
        raise (asked or errors)[-1]

    # ── One model ──────────────────────────────────────────────────────────

    def _attempt(
        self,
        target: AiTarget,
        question: Question,
        subject: _Subject,
        call_id: str,
        position: int,
        validate: Optional[Callable[[Any], Any]],
    ) -> AiResult:
        started = time.monotonic()
        answer: Optional[Answer] = None
        cost: Optional[float] = None
        error: Optional[ExternalApiError] = None
        try:
            answer = self._backends[target.provider].ask(target.model, question)
            cost = self._cost(target.model, answer)
            self._count(cost or 0.0)
            parsed = self._parse(answer, target, question.correlation_id)
            value = validate(parsed) if validate else parsed
        except ExternalApiError as exc:
            error = exc
            raise
        finally:
            latency_ms = int((time.monotonic() - started) * 1000)
            self._record(
                target, question, subject, call_id, position, answer, cost, error, latency_ms
            )
        return AiResult(
            text=answer.text,
            parsed=parsed,
            value=value,
            provider=target.provider.name,
            model=answer.model,
            key_index=answer.key_index,
            prompt_tokens=answer.prompt_tokens,
            completion_tokens=answer.completion_tokens,
            thought_tokens=answer.thought_tokens,
            latency_ms=latency_ms,
            cost_inr=cost or 0.0,
            correlation_id=question.correlation_id,
            finish_reason=answer.finish_reason,
            fallback_used=position > 0,
        )

    @staticmethod
    def _parse(answer: Answer, target: AiTarget, correlation_id: str) -> Any:
        try:
            return json.loads(answer.text)
        except ValueError as exc:
            raise AiSchemaInvalid(
                f"The answer is not valid JSON (finish {answer.finish_reason or 'unknown'})",
                provider=target.provider.name,
                correlation_id=correlation_id,
            ) from exc

    def _cost(self, model: str, answer: Answer) -> Optional[float]:
        output = answer.completion_tokens + answer.thought_tokens  # thinking is billed as output
        cost = self._config.cost_inr(model, answer.prompt_tokens, output)
        if cost is None:
            cost = answer.cost_inr
        if cost is None:
            logger.warning(
                "No price for AI model %s: its cost is not counted (AI_PRICES_USD_PER_M)", model
            )
        return cost

    def _record(
        self,
        target: AiTarget,
        question: Question,
        subject: _Subject,
        call_id: str,
        position: int,
        answer: Optional[Answer],
        cost: Optional[float],
        error: Optional[ExternalApiError],
        latency_ms: int,
    ) -> None:
        """One ``ai_call`` row, in its own session. A recording problem never reaches the caller."""
        if self._session_factory is None:
            return
        ok = answer is not None and error is None
        status = AiCallStatusEnum.OK if ok else AiCallStatusEnum.ERROR
        if isinstance(error, CircuitOpen):
            status = AiCallStatusEnum.SKIPPED
        try:
            db = _independent_session(self._session_factory)
        except Exception:  # pylint: disable=broad-exception-caught
            logger.exception("Could not open a session to record an AI call")
            return
        try:
            db.add(
                AiCall(
                    call_id=call_id,
                    attempt=position + 1,
                    provider=target.provider.name,
                    model=(answer.model if answer else target.model)[:100],
                    status=status.value,
                    error_code=(error.code if error else None if ok else "INTERNAL"),
                    error_message=error.message[:500] if error else None,
                    http_status=error.status_code if error else (200 if ok else None),
                    prompt_tokens=answer.prompt_tokens if answer else None,
                    completion_tokens=answer.completion_tokens if answer else None,
                    thought_tokens=answer.thought_tokens if answer else None,
                    cost_inr=cost,
                    latency_ms=latency_ms,
                    is_fallback=position > 0,
                    correlation_id=question.correlation_id,
                    **dataclasses.asdict(subject),
                )
            )
            db.commit()
        except Exception:  # pylint: disable=broad-exception-caught
            db.rollback()
            logger.exception(
                "Failed to record an AI call (correlation_id=%s)", question.correlation_id
            )
        finally:
            db.close()

    # ── Budget ─────────────────────────────────────────────────────────────

    def used_today(self) -> tuple[int, float]:
        """(answered calls, estimated rupees) so far today, across every provider."""
        day = _today_ist()
        calls = float(self._redis.get(get_ai_daily_counter_key("calls", day)) or 0)
        cost = float(self._redis.get(get_ai_daily_counter_key("cost_inr", day)) or 0)
        return int(calls), cost

    def within_budget(self, share: float = 1.0) -> bool:
        """True while today's use is under ``share`` of both daily ceilings (0 = no ceiling)."""
        calls, cost = self.used_today()
        max_calls, max_cost = self._config.max_calls_per_day, self._config.daily_budget_inr
        return not (
            (max_calls > 0 and calls >= share * max_calls)
            or (max_cost > 0 and cost >= share * max_cost)
        )

    def _check_budget(self) -> None:
        if self.within_budget():
            return
        calls, cost = self.used_today()
        if self._redis.set(get_ai_alert_key("budget"), "1", nx=True, ex=ALERT_DEBOUNCE_SECONDS):
            send_telegram_alert(
                f"💸 <b>Daily AI budget reached</b> ({calls} calls, ₹{cost:.2f}). "
                "No more AI answers until tomorrow."
            )
        raise AiBudgetExceeded(f"Daily AI budget reached ({calls} calls, ₹{cost:.2f})")

    def _count(self, cost_inr: float) -> None:
        day = _today_ist()
        calls_key = get_ai_daily_counter_key("calls", day)
        cost_key = get_ai_daily_counter_key("cost_inr", day)
        self._redis.incr(calls_key)
        self._redis.expire(calls_key, COUNTER_TTL_SECONDS)
        self._redis.incrbyfloat(cost_key, cost_inr)
        self._redis.expire(cost_key, COUNTER_TTL_SECONDS)


def get_ai_client(redis_client: Any) -> AiClient:
    """The configured gateway, recording to the database. Reuse it in a long-lived worker."""
    return AiClient(redis_client, AiConfig.from_env(), SessionLocal)


def ai_unavailable(redis_client: Any, purpose: AiPurposeEnum = AiPurposeEnum.SIGNAL_CHECK) -> bool:
    """True while no model for this job can be asked: every breaker is open or quota is out.

    Read only: it never moves a breaker to half-open. False when no model is configured.
    """
    # Recording is off: nothing is asked here.
    client = AiClient(redis_client, AiConfig.from_env(), None)
    providers = {t.provider for t in client.targets(purpose)}
    return bool(providers) and all(_provider_down(redis_client, p) for p in providers)


def _provider_down(redis_client: Any, provider: ApiProviderEnum) -> bool:
    breaker = RedisCircuitBreaker(
        redis_client, provider.name, str(EndpointClassEnum.OTHER), BACKENDS[provider].breaker
    )
    if breaker.is_open():
        return True
    if provider is ApiProviderEnum.GEMINI:
        return (redis_client.ttl(get_gemini_cooldown_key()) or 0) > 0
    return False
