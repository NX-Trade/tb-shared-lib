"""Third-party API providers, their rate limits and retention classes.

Limits are set to ~80 % of each provider's published ceiling so bursts (a
liquidation sweeping several positions at once) stay inside the real limit.
Values come from the owner's answers in review 13 (Q3).

Endpoint *classes* matter because providers publish per-class limits: order
placement and historical data are metered separately. The client classifies a
URL once and applies that class's bucket.
"""

from enum import IntEnum, StrEnum


class ApiProviderEnum(IntEnum):
    """Stable ids written to ``external_api_request.api_provider``.

    Integers (not names) because the column is an int; existing rows used 2 for
    Upstox, so that value is preserved.
    """

    NSE = 1
    UPSTOX = 2
    OLLAMA = 3
    TELEGRAM = 4
    GEMINI = 5
    ANGELONE = 6
    BREEZE = 7
    OPENAI = 8


# Providers of AI models: their telemetry is kept indefinitely (http/retention.py).
AI_PROVIDERS: tuple[ApiProviderEnum, ...] = (ApiProviderEnum.GEMINI, ApiProviderEnum.OPENAI)


class EndpointClassEnum(StrEnum):
    """Rate-limit class of an endpoint."""

    ORDER = "order"
    MARKET_DATA = "market_data"
    HISTORICAL = "historical"
    GTT = "gtt"
    PORTFOLIO = "portfolio"
    OTHER = "other"


# (per_second, per_minute) — 80 % of published limits. None = unmetered by us.
PROVIDER_LIMITS: dict[ApiProviderEnum, dict[EndpointClassEnum, tuple[int, int]]] = {
    ApiProviderEnum.UPSTOX: {
        # Published: order 10/s & 500/min, quotes 25/s & 500/min,
        # historical 5/s, GTT 5/s, portfolio 10/s.
        EndpointClassEnum.ORDER: (8, 400),
        EndpointClassEnum.MARKET_DATA: (20, 400),
        EndpointClassEnum.HISTORICAL: (4, 200),
        EndpointClassEnum.GTT: (4, 200),
        EndpointClassEnum.PORTFOLIO: (8, 400),
        EndpointClassEnum.OTHER: (8, 400),
    },
    ApiProviderEnum.GEMINI: {
        # Gemini Flash paid-tier ceilings are well above this; the budget guard in GeminiClient
        # (calls and rupees per day) is the real limit. This only stops a burst.
        EndpointClassEnum.OTHER: (4, 120),
    },
    ApiProviderEnum.OPENAI: {
        # GPT-6 Luna allows thousands a minute; the AI gateway's daily budget is the real limit.
        EndpointClassEnum.OTHER: (4, 120),
    },
    ApiProviderEnum.NSE: {
        # NSE publishes nothing; this is the scrape-politeness budget the
        # collector already used (10/s).
        EndpointClassEnum.OTHER: (8, 240),
    },
    ApiProviderEnum.ANGELONE: {
        # Angel One SmartAPI published limits (per-account): order 10/s & 200/min,
        # LTP/quote 10/s & 500/min, historical 3/s. Set to ~80% pending live
        # verification during Phase 2 adapter rollout — tighten/loosen once
        # actual throttling responses (HTTP 429 / "Access denied") are observed.
        EndpointClassEnum.ORDER: (8, 160),
        EndpointClassEnum.MARKET_DATA: (8, 400),
        EndpointClassEnum.HISTORICAL: (2, 100),
        EndpointClassEnum.GTT: (2, 100),
        EndpointClassEnum.PORTFOLIO: (8, 160),
        EndpointClassEnum.OTHER: (8, 160),
    },
    ApiProviderEnum.BREEZE: {
        # ICICI Breeze published limits: order 5/s & 100/min, quotes 10/s & 200/min,
        # historical 2/s. Set to ~80%.
        EndpointClassEnum.ORDER: (4, 80),
        EndpointClassEnum.MARKET_DATA: (8, 160),
        EndpointClassEnum.HISTORICAL: (2, 50),
        EndpointClassEnum.GTT: (2, 50),
        EndpointClassEnum.PORTFOLIO: (4, 80),
        EndpointClassEnum.OTHER: (4, 80),
    },
}

# Substrings that identify an endpoint's class. Checked in order, first match
# wins, so more specific fragments must come first.
_UPSTOX_ENDPOINT_CLASSES: tuple[tuple[str, EndpointClassEnum], ...] = (
    ("/order/rules", EndpointClassEnum.GTT),
    ("/gtt", EndpointClassEnum.GTT),
    ("/historical-candle", EndpointClassEnum.HISTORICAL),
    ("/order", EndpointClassEnum.ORDER),
    ("/trade", EndpointClassEnum.ORDER),
    ("/portfolio", EndpointClassEnum.PORTFOLIO),
    ("/positions", EndpointClassEnum.PORTFOLIO),
    ("/holdings", EndpointClassEnum.PORTFOLIO),
    ("/market-quote", EndpointClassEnum.MARKET_DATA),
    ("/ltp", EndpointClassEnum.MARKET_DATA),
    ("/option/chain", EndpointClassEnum.MARKET_DATA),
)

# Angel One's SmartAPI adapter passes logical endpoint labels (not real URLs,
# since calls go through the SDK — see ExternalClient.guarded_call), but the
# same substring classification applies.
_ANGELONE_ENDPOINT_CLASSES: tuple[tuple[str, EndpointClassEnum], ...] = (
    ("/gtt", EndpointClassEnum.GTT),
    ("/historical", EndpointClassEnum.HISTORICAL),
    ("/order", EndpointClassEnum.ORDER),
    ("/trade", EndpointClassEnum.ORDER),
    ("/position", EndpointClassEnum.PORTFOLIO),
    ("/holding", EndpointClassEnum.PORTFOLIO),
    ("/portfolio", EndpointClassEnum.PORTFOLIO),
    ("/quote", EndpointClassEnum.MARKET_DATA),
    ("/ltp", EndpointClassEnum.MARKET_DATA),
)

_BREEZE_ENDPOINT_CLASSES: tuple[tuple[str, EndpointClassEnum], ...] = (
    ("/order", EndpointClassEnum.ORDER),
    ("/gtt", EndpointClassEnum.GTT),
    ("/trade", EndpointClassEnum.ORDER),
    ("/position", EndpointClassEnum.PORTFOLIO),
    ("/holding", EndpointClassEnum.PORTFOLIO),
    ("/demat", EndpointClassEnum.PORTFOLIO),
    ("/portfolio", EndpointClassEnum.PORTFOLIO),
    ("/funds", EndpointClassEnum.PORTFOLIO),
    ("/quote", EndpointClassEnum.MARKET_DATA),
    ("/historical", EndpointClassEnum.HISTORICAL),
    ("/ltp", EndpointClassEnum.MARKET_DATA),
)

# Endpoint fragments whose telemetry is an execution audit record. These are
# retained for years, not days (review 13, Q4): they evidence what was sent to
# the exchange on our behalf.
ORDER_AUDIT_FRAGMENTS: tuple[str, ...] = ("/order", "/gtt", "/trade")


def classify_endpoint(provider: ApiProviderEnum, url: str) -> EndpointClassEnum:
    """Return the rate-limit class for ``url``."""
    if provider == ApiProviderEnum.UPSTOX:
        fragments = _UPSTOX_ENDPOINT_CLASSES
    elif provider == ApiProviderEnum.ANGELONE:
        fragments = _ANGELONE_ENDPOINT_CLASSES
    elif provider == ApiProviderEnum.BREEZE:
        fragments = _BREEZE_ENDPOINT_CLASSES
    else:
        return EndpointClassEnum.OTHER

    lowered = url.lower()
    for fragment, endpoint_class in fragments:
        if fragment in lowered:
            return endpoint_class
    return EndpointClassEnum.OTHER


def limits_for(provider: ApiProviderEnum, endpoint_class: EndpointClassEnum) -> tuple[int, int]:
    """Return ``(per_second, per_minute)`` for a provider/class, ``(0, 0)`` if unmetered."""
    provider_limits = PROVIDER_LIMITS.get(provider)
    if not provider_limits:
        return (0, 0)
    return provider_limits.get(endpoint_class) or provider_limits.get(
        EndpointClassEnum.OTHER, (0, 0)
    )


def is_order_audit_endpoint(url: str) -> bool:
    """True when this call must be kept for the long (regulatory) retention."""
    lowered = url.lower()
    return any(fragment in lowered for fragment in ORDER_AUDIT_FRAGMENTS)
