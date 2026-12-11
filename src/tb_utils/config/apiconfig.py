"""Config."""

import os


class UpstoxApiConfig:
    """Upstox REST API v2 / v3 endpoint catalogue.

    All URL templates are defined here so the adapter never hard-codes a
    hostname.  Use ``UpstoxApiConfig.url(UpstoxApiConfig.ORDER_HISTORY)``
    or ``UpstoxApiConfig.v3_url(UpstoxApiConfig.GTT_PLACE)`` to build
    fully-qualified endpoints.

    Reference: https://upstox.com/developer/api-documentation/open-api
    """

    BASE_V2: str = "https://api.upstox.com/v2"
    BASE_V3: str = "https://api.upstox.com/v3"

    # ── v2 endpoints ─────────────────────────────────────────────────────
    USER_PROFILE: str = "/user/profile"
    USER_FUNDS: str = "/user/get-funds-and-margin"
    ORDER_PLACE: str = "/order/place"
    ORDER_CANCEL: str = "/order/cancel"
    ORDER_HISTORY: str = "/order/history"
    ORDER_BOOK: str = "/order/retrieve-all"
    PORTFOLIO_SHORT_TERM: str = "/portfolio/short-term-positions"
    PORTFOLIO_LONG_TERM: str = "/portfolio/long-term-holdings"
    MARKET_QUOTE_LTP: str = "/market-quote/ltp"

    # ── v3 endpoints ─────────────────────────────────────────────────────
    GTT_PLACE: str = "/order/gtt/place"
    GTT_MODIFY: str = "/order/gtt/modify"
    GTT_CANCEL: str = "/order/gtt/cancel"
    GTT_DETAIL: str = "/order/gtt"

    @classmethod
    def url(cls, path: str) -> str:
        """Return a fully-qualified v2 URL for the given path."""
        return f"{cls.BASE_V2}{path}"

    @classmethod
    def v3_url(cls, path: str) -> str:
        """Return a fully-qualified v3 URL for the given path."""
        return f"{cls.BASE_V3}{path}"

    @staticmethod
    def bearer_headers(access_token: str) -> dict:
        """Return standard Upstox request headers with Bearer auth."""
        return {
            "Accept": "application/json",
            "Content-Type": "application/json",
            "Authorization": f"Bearer {access_token}",
            "User-Agent": (
                "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/120.0.0.0 Safari/537.36"
            ),
        }


class Config:
    """Configuration for App."""

    DEBUG = os.getenv("DEBUG", "1")
    SECRET_KEY = os.getenv("SECRET_KEY", "my_precious_secret_key")
    CORS_HEADERS = "Content-Type"
