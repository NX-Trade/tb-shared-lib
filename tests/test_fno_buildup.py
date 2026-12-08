from types import SimpleNamespace

import pytest

from tb_utils import OIBuildupEnum, categorize_fno_buildup, classify_oi_buildup


@pytest.mark.parametrize(
    ("price", "oi", "state"),
    [
        (1, 1, OIBuildupEnum.LONG_BUILDUP),
        (-1, 1, OIBuildupEnum.SHORT_BUILDUP),
        (1, -1, OIBuildupEnum.SHORT_COVERING),
        (-1, -1, OIBuildupEnum.LONG_UNWINDING),
        (0, 1, None),
        (1, 0, None),
    ],
)
def test_classify(price, oi, state):
    assert classify_oi_buildup(price, oi) is state


def test_the_enum_equals_the_plain_strings_already_stored():
    assert OIBuildupEnum.SHORT_BUILDUP == "SHORT_BUILDUP"
    assert OIBuildupEnum("LONG_UNWINDING") is OIBuildupEnum.LONG_UNWINDING
    assert OIBuildupEnum.SHORT_COVERING.label == "Short Covering"
    assert OIBuildupEnum.SHORT_COVERING.is_bullish and not OIBuildupEnum.SHORT_BUILDUP.is_bullish


def row(symbol, p_change, oi_change):
    return SimpleNamespace(
        symbol=symbol, close=10, p_change=p_change, open_interest=5, oi_change=oi_change
    )


def test_categorize_keeps_its_output_shape():
    out = categorize_fno_buildup(
        [row("A", 1, 2), row("B", 1, 5), row("C", -1, -3), row("D", 1, -4), row("E", 0, 1)]
    )
    assert list(out) == ["long_buildup", "short_buildup", "long_unwinding", "short_covering"]
    assert [r["symbol"] for r in out["long_buildup"]] == ["B", "A"]
    assert out["long_unwinding"][0]["buildup_type"] == "Long Unwinding"
    assert [r["symbol"] for r in out["short_covering"]] == ["D"]
