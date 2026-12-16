"""Per-stock view: range, flows, option positioning and news, written from a fixed wording catalog.

Pure (no DB, Redis or network). tb-collector builds the inputs and stores the result nightly for
every stock and every 15 minutes in session for F&O stocks; tb-backend only serves it.
"""

from tb_utils.stock_view.inputs import (
    DAILY,
    INTRADAY,
    Bar,
    BlockDeal,
    Filing,
    FuturesDay,
    LiveState,
    OptionSnapshot,
    StockViewInputs,
    StrikeRow,
)
from tb_utils.stock_view.view import VIEW_VERSION, build_stock_view, render, view_signature, wording

__all__ = [
    "DAILY",
    "INTRADAY",
    "VIEW_VERSION",
    "Bar",
    "BlockDeal",
    "Filing",
    "FuturesDay",
    "LiveState",
    "OptionSnapshot",
    "StockViewInputs",
    "StrikeRow",
    "build_stock_view",
    "render",
    "view_signature",
    "wording",
]
