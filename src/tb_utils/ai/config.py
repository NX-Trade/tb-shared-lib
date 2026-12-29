"""Which AI models answer, in what order, and within what limits. Read from the environment.

``AI_MODELS``
    ``provider:model`` in the order to try, comma-separated. The first answers; the next is asked
    only when it fails. Default ``openai:gpt-6-luna,gemini:gemini-3.8-flash``. A provider without
    an API key is left out, so the list can name one before its key exists.
``AI_MODELS_<PURPOSE>``
    The same for one job only, e.g. ``AI_MODELS_WEEKLY_POSTMORTEM`` (names: :class:`AiPurposeEnum`).
``AI_TIMEOUT_SECONDS``
    How long to wait for each model before trying the next (60).
``AI_REASONING_EFFORT``
    How much a reasoning model thinks (``low``); a caller can ask for ``none``.
``AI_MAX_CALLS_PER_DAY`` / ``AI_DAILY_BUDGET_INR``
    Ceilings across every provider, per IST day. They default to the older ``GEMINI_*`` values.
``AI_PRICES_USD_PER_M``
    ``model=input/output`` pairs, comma-separated, for a model missing from ``PRICES_USD_PER_M``.
"""

import logging
import os
from collections.abc import Mapping
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Optional

from tb_utils.http.gemini import DEFAULT_USD_INR
from tb_utils.http.providers import ApiProviderEnum

logger = logging.getLogger(__name__)

DEFAULT_MODELS = "openai:gpt-6-luna,gemini:gemini-3.8-flash"
DEFAULT_TIMEOUT_SECONDS = 60.0
DEFAULT_EFFORT = "low"

# Standard tier, (input, output) USD per million tokens. Gemini's own prices live in http/gemini.py.
PRICES_USD_PER_M: dict[str, tuple[float, float]] = {
    "gpt-6-luna": (0.10, 0.50),  # developers.openai.com, 23 Dec 2026
}


class AiPurposeEnum(StrEnum):
    """What a call is for: stored on every ``ai_call`` row; also names a per-job override."""

    SIGNAL_CHECK = "SIGNAL_CHECK"
    FILING = "FILING"
    INDEX_OUTLOOK = "INDEX_OUTLOOK"
    DAILY_JOURNAL = "DAILY_JOURNAL"
    WEEKLY_POSTMORTEM = "WEEKLY_POSTMORTEM"
    SKIP_DIAGNOSTICS = "SKIP_DIAGNOSTICS"
    TRADE_PLAN = "TRADE_PLAN"
    WEEKLY_RECAP = "WEEKLY_RECAP"


@dataclass(frozen=True)
class AiTarget:
    """One model at one provider."""

    provider: ApiProviderEnum
    model: str


def parse_targets(value: str) -> tuple[AiTarget, ...]:
    """``"openai:gpt-6-luna,gemini:..."`` as targets, in order; an unreadable entry is left out."""
    targets: list[AiTarget] = []
    for entry in (part.strip() for part in value.split(",")):
        if not entry:
            continue
        name, _, model = entry.partition(":")
        provider = ApiProviderEnum.__members__.get(name.strip().upper())
        if provider is None or not model.strip():
            logger.error("Ignoring AI model %r: expected provider:model", entry)
            continue
        target = AiTarget(provider, model.strip())
        if target not in targets:
            targets.append(target)
    return tuple(targets)


def parse_prices(value: str) -> dict[str, tuple[float, float]]:
    """``"model=0.1/0.5,..."`` as a price table; an unreadable entry is logged and left out."""
    prices: dict[str, tuple[float, float]] = {}
    for entry in (part.strip() for part in value.split(",")):
        if not entry:
            continue
        try:
            model, pair = entry.split("=")
            price_in, price_out = pair.split("/")
            prices[model.strip()] = (float(price_in), float(price_out))
        except ValueError:
            logger.error("Ignoring AI price %r: expected model=input/output", entry)
    return prices


@dataclass(frozen=True)
class AiConfig:  # pylint: disable=too-many-instance-attributes
    """Everything the gateway reads from the environment."""

    targets: tuple[AiTarget, ...]
    overrides: Mapping[str, tuple[AiTarget, ...]] = field(default_factory=dict)
    timeout_seconds: float = DEFAULT_TIMEOUT_SECONDS
    effort: str = DEFAULT_EFFORT
    max_calls_per_day: int = 2000
    daily_budget_inr: float = 200.0
    usd_inr: float = DEFAULT_USD_INR
    prices: Mapping[str, tuple[float, float]] = field(default_factory=dict)

    @classmethod
    def from_env(cls) -> "AiConfig":
        def env(name: str, legacy: str, default: str) -> str:
            return os.getenv(name) or os.getenv(legacy) or default

        overrides = {}
        for purpose in AiPurposeEnum:
            chosen = parse_targets(os.getenv(f"AI_MODELS_{purpose.value}", ""))
            if chosen:
                overrides[purpose.value] = chosen
        return cls(
            targets=parse_targets(os.getenv("AI_MODELS", "")) or parse_targets(DEFAULT_MODELS),
            overrides=overrides,
            timeout_seconds=float(os.getenv("AI_TIMEOUT_SECONDS") or DEFAULT_TIMEOUT_SECONDS),
            effort=os.getenv("AI_REASONING_EFFORT") or DEFAULT_EFFORT,
            max_calls_per_day=int(env("AI_MAX_CALLS_PER_DAY", "GEMINI_MAX_CALLS_PER_DAY", "2000")),
            daily_budget_inr=float(env("AI_DAILY_BUDGET_INR", "GEMINI_DAILY_BUDGET_INR", "200")),
            usd_inr=float(env("AI_USD_INR", "GEMINI_USD_INR", str(DEFAULT_USD_INR))),
            prices={**PRICES_USD_PER_M, **parse_prices(os.getenv("AI_PRICES_USD_PER_M", ""))},
        )

    def targets_for(self, purpose: str) -> tuple[AiTarget, ...]:
        """The models to try for this job, in order."""
        return self.overrides.get(str(purpose)) or self.targets

    def cost_inr(self, model: str, prompt_tokens: int, output_tokens: int) -> Optional[float]:
        """Estimated rupees for a call (output includes thinking); None without a price."""
        price = self.prices.get(model)
        if price is None:
            return None
        usd = (prompt_tokens * price[0] + output_tokens * price[1]) / 1_000_000
        return round(usd * self.usd_inr, 4)
