"""Reading corporate announcements with Gemini: what to read, what to ask, and checking the answer (pure).

NSE's announcement row holds only a one-line stub ("... has informed the Exchange about Bagging/Receiving of
orders/contracts"); the facts are in the PDF. tb-research-agent extracts the PDF's text, asks Gemini for the
structured answer below and stores it in ``announcement_insight``.

Rules:

* Gemini answers from a closed vocabulary (event type, direction, materiality) and may leave any number empty.
* Every number it gives must appear in the PDF text (``ground``); one that does not is dropped and listed under
  ``ungrounded``, so a made-up order value never reaches a screen or a signal.
* ``direction`` is the filing's likely effect on the company's fundamentals, not a price forecast.
"""

import re
from typing import Any, Optional

PROMPT_VERSION = "ann-v1"
MIN_TEXT_CHARS = 200  # less than this from a PDF means a scanned image: nothing to read
MAX_PDF_CHARS = 24_000  # investor presentations run long; the first pages carry the facts

# Categories worth a model call. Routine filings (trading window, newspaper copies, depository certificates,
# ESOP allotments, AGM proceedings) are skipped.
READ_CATEGORIES = (
    "Bagging/Receiving of orders/contracts",
    "Awarding of order(s)/contract(s)",
    "Outcome of Board Meeting",
    "Press Release",
    "Investor Presentation",
    "Acquisition",
    "Amalgamation/Merger",
    "Credit Rating",
    "Credit Rating- Revision",
    "Qualified Institutional Placement",
    "Issue of Securities",
    "Agreements",
    "Commencement of commercial production/operations",
    "Pendency of Litigation(s)/dispute(s) or the outcome impacting the Company",
    "Action(s) taken or orders passed",
    "Action(s) initiated or orders passed",
    "Disclosure of material issue",
    "News Verification",
    "Clarification - Financial Results",
    "Change in Management",
    "Resignation of Director/KMP/SMP",
    "Analysts/Institutional Investor Meet/Con. Call Updates",
    "Updates",
    "General Updates",
    "Buyback",
    "Dividend",
)

EVENT_TYPES = (
    "ORDER_WIN", "ORDER_CANCELLED", "RESULTS", "GUIDANCE", "ACQUISITION", "DIVESTMENT", "MERGER", "FUNDRAISE",
    "CREDIT_RATING", "MANAGEMENT_CHANGE", "LITIGATION", "REGULATORY_ACTION", "CAPACITY_EXPANSION",
    "PARTNERSHIP", "ANALYST_MEET", "CLARIFICATION", "DIVIDEND_BUYBACK", "OTHER",
)  # fmt: skip
DIRECTIONS = ("POSITIVE", "NEGATIVE", "NEUTRAL")
MATERIALITY = ("HIGH", "MEDIUM", "LOW")

_NUM = {"type": "NUMBER", "nullable": True}
_STR = {"type": "STRING", "nullable": True}

INSIGHT_SCHEMA: dict[str, Any] = {
    "type": "OBJECT",
    "properties": {
        "event_type": {"type": "STRING", "enum": list(EVENT_TYPES)},
        "headline": {
            "type": "STRING",
            "description": "One line, at most 140 characters, with the key number.",
        },
        "summary": {
            "type": "STRING",
            "description": "At most 3 sentences: what happened and why it matters.",
        },
        "direction": {"type": "STRING", "enum": list(DIRECTIONS)},
        "materiality": {"type": "STRING", "enum": list(MATERIALITY)},
        "order": {
            "type": "OBJECT",
            "nullable": True,
            "properties": {
                "value_cr": _NUM,
                "counterparty": _STR,
                "execution_months": _NUM,
                "description": _STR,
            },
        },
        "financials": {
            "type": "OBJECT",
            "nullable": True,
            "properties": {
                "period": _STR,
                "revenue_cr": _NUM,
                "revenue_yoy_pct": _NUM,
                "ebitda_margin_pct": _NUM,
                "pat_cr": _NUM,
                "pat_yoy_pct": _NUM,
                "order_book_cr": _NUM,
            },
        },
        "guidance": _STR,
        "meeting": {
            "type": "OBJECT",
            "nullable": True,
            "properties": {
                "date": {"type": "STRING", "nullable": True, "description": "YYYY-MM-DD"},
                "kind": _STR,
            },
        },
        "key_numbers": {
            "type": "ARRAY",
            "items": {
                "type": "OBJECT",
                "properties": {
                    "label": {"type": "STRING"},
                    "value": {"type": "NUMBER"},
                    "unit": _STR,
                },
                "required": ["label", "value"],
            },
        },
        "risks": {"type": "ARRAY", "items": {"type": "STRING"}},
    },
    "required": [
        "event_type",
        "headline",
        "summary",
        "direction",
        "materiality",
        "key_numbers",
        "risks",
    ],
}

SYSTEM_PROMPT = """You read Indian listed companies' stock-exchange filings for a trading desk.
Answer only from the filing text you are given. Never use outside knowledge, never guess a number.
- event_type, direction, materiality: pick from the allowed values.
- direction is the filing's likely effect on the company's fundamentals (orders, earnings, balance sheet,
  governance), not a price forecast. Routine or procedural filings are NEUTRAL and LOW.
- materiality HIGH only when the filing changes the earnings or risk picture (an order or deal that is large
  for the company, results surprising either way, a rating change, a regulatory penalty, a key exit).
- Amounts in crore rupees (convert lakh: 100 lakh = 1 crore; million: 10 lakh). Leave a field null when the
  filing does not state it. key_numbers: at most 6, each exactly as stated in the filing.
- headline at most 140 characters; summary at most 3 sentences; risks at most 3 short items, may be empty."""


def should_read(category: Optional[str]) -> bool:
    return (category or "").strip() in READ_CATEGORIES


def user_prompt(
    symbol: str, company: Optional[str], category: Optional[str], stub: Optional[str], text: str
) -> str:
    return (
        f"Company: {company or symbol} (NSE: {symbol})\nFiling category: {category or '-'}\n"
        f"Exchange summary: {stub or '-'}\n\nFiling text:\n{text[:MAX_PDF_CHARS]}"
    )


def _digits(text: str) -> str:
    return re.sub(r"[,\s]", "", text)


def _appears(value: float, haystack: str) -> bool:
    """True when ``value`` is written in the text (ignoring commas; 1250 matches "1,250" or "1,250.00")."""
    if value is None:
        return True
    candidates = {
        f"{value:g}",
        f"{value:.2f}",
        f"{value:.1f}",
        str(int(value)) if float(value).is_integer() else "",
    }
    return any(c and c in haystack for c in candidates)


def _lakh_or_million_ok(value: float, haystack: str) -> bool:
    """A crore figure may be stated in lakh (x100) or million (x10) in the filing."""
    return _appears(value * 100, haystack) or _appears(value * 10, haystack)


def ground(answer: dict[str, Any], text: str) -> dict[str, Any]:
    """Drop numbers that do not appear in the filing text; list them under ``ungrounded``."""
    haystack = _digits(text)
    out = dict(answer)
    dropped: list[str] = []

    def check(section: str, key: str, scaled: bool = False) -> None:
        part = out.get(section)
        if not isinstance(part, dict) or part.get(key) is None:
            return
        value = float(part[key])
        if _appears(value, haystack) or (scaled and _lakh_or_million_ok(value, haystack)):
            return
        out[section] = {**part, key: None}
        dropped.append(f"{section}.{key}={value:g}")

    for key in ("value_cr", "execution_months"):
        check("order", key, scaled=key == "value_cr")
    for key in ("revenue_cr", "pat_cr", "order_book_cr"):
        check("financials", key, scaled=True)
    for key in ("revenue_yoy_pct", "ebitda_margin_pct", "pat_yoy_pct"):
        check("financials", key)
    kept = []
    for item in out.get("key_numbers") or []:
        if (
            isinstance(item, dict)
            and item.get("value") is not None
            and _appears(float(item["value"]), haystack)
        ):
            kept.append(item)
        elif isinstance(item, dict):
            dropped.append(f"key_numbers.{item.get('label')}={item.get('value')}")
    out["key_numbers"] = kept[:6]
    out["risks"] = [str(r) for r in (out.get("risks") or [])][:3]
    out["ungrounded"] = dropped
    return out


def valid(answer: Any) -> bool:
    """The answer uses the closed vocabulary (a reply outside it is not stored as an insight)."""
    return (
        isinstance(answer, dict)
        and answer.get("event_type") in EVENT_TYPES
        and answer.get("direction") in DIRECTIONS
        and answer.get("materiality") in MATERIALITY
        and bool(str(answer.get("headline") or "").strip())
    )
