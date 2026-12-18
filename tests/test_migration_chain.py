"""The Alembic chain stays linear, and the idea-table drop is safe to run on any database."""

from pathlib import Path

from alembic.config import Config
from alembic.script import ScriptDirectory

ALEMBIC_DIR = Path(__file__).resolve().parents[1] / "alembic"


def _scripts() -> ScriptDirectory:
    config = Config()
    config.set_main_option("script_location", str(ALEMBIC_DIR))
    return ScriptDirectory.from_config(config)


def test_there_is_a_single_head():
    """A second head would make `alembic upgrade head` refuse to run on optiplex."""
    assert len(_scripts().get_heads()) == 1


def test_the_idea_tables_are_dropped_after_the_trade_column_fix():
    assert _scripts().get_revision("r1f2a3b4c5d8").down_revision == "q1f2a3b4c5d7"


def test_dropping_the_idea_tables_is_idempotent():
    source = (ALEMBIC_DIR / "versions" / "r1f2a3b4c5d8_drop_option_idea_tables.py").read_text(
        encoding="utf-8"
    )
    assert source.count("DROP TABLE IF EXISTS") == 2


def test_segment_flags_migration_follows_the_previous_head_and_does_not_backfill():
    """Owner decision: the flags default off and existing accounts are NOT backfilled."""
    revision = _scripts().get_revision("u1a2b3c4d5f1")
    assert revision.down_revision == "t1a2b3c4d5f0"
    source = (
        ALEMBIC_DIR / "versions" / "u1a2b3c4d5f1_add_trading_segment_flags_to_client_account.py"
    ).read_text(encoding="utf-8")
    assert source.count("add_column") == 3
    assert source.count("server_default='false'") == 3
    assert "UPDATE" not in source.upper().replace("UPGRADE", "")


def test_ban_sync_migration_follows_the_segment_flags_migration():
    revision = _scripts().get_revision("v1a2b3c4d5f2")
    assert revision.down_revision == "u1a2b3c4d5f1"
    source = (ALEMBIC_DIR / "versions" / "v1a2b3c4d5f2_add_fno_ban_sync.py").read_text(
        encoding="utf-8"
    )
    assert "create_table" in source and "fno_ban_sync" in source
    assert "drop_table" in source


def test_there_is_still_a_single_head_after_the_ban_sync_migration():
    assert len(_scripts().get_heads()) == 1


def test_platform_settings_migration_follows_the_ban_sync_migration():
    revision = _scripts().get_revision("w1a2b3c4d5f3")
    assert revision.down_revision == "v1a2b3c4d5f2"
    source = (ALEMBIC_DIR / "versions" / "w1a2b3c4d5f3_add_platform_setting.py").read_text(
        encoding="utf-8"
    )
    assert source.count("create_table") == 2 and "platform_setting_history" in source
    assert source.count("drop_table") == 2


def test_there_is_a_single_head_after_the_platform_settings_migration():
    assert len(_scripts().get_heads()) == 1


def test_basket_limit_migration_follows_the_settings_migration_and_defaults_to_one():
    revision = _scripts().get_revision("x1a2b3c4d5f4")
    assert revision.down_revision == "w1a2b3c4d5f3"
    source = (ALEMBIC_DIR / "versions" / "x1a2b3c4d5f4_add_max_open_option_baskets.py").read_text(
        encoding="utf-8"
    )
    assert "server_default='1'" in source and "UPDATE" not in source.upper()


def test_there_is_still_a_single_head_after_the_basket_limit_migration():
    assert len(_scripts().get_heads()) == 1


def test_index_outlook_migration_follows_the_basket_limit_and_inserts_nothing():
    revision = _scripts().get_revision("y1a2b3c4d5f5")
    assert revision.down_revision == "x1a2b3c4d5f4"
    source = (ALEMBIC_DIR / "versions" / "y1a2b3c4d5f5_add_index_outlook.py").read_text(
        encoding="utf-8"
    )
    assert "create_table" in source and "bulk_insert" not in source and "op.execute" not in source


def test_there_is_a_single_head_after_the_index_outlook_migration():
    assert len(_scripts().get_heads()) == 1


def test_trade_last_updated_migration_adds_one_nullable_column_and_backfills_nothing():
    revision = _scripts().get_revision("z1a2b3c4d5f6")
    assert revision.down_revision == "y1a2b3c4d5f5"
    source = (ALEMBIC_DIR / "versions" / "z1a2b3c4d5f6_add_trade_last_updated_at.py").read_text(
        encoding="utf-8"
    )
    assert "add_column" in source and "nullable=True" in source and "op.execute" not in source


def test_news_sectors_migration_adds_one_nullable_column_and_backfills_nothing():
    revision = _scripts().get_revision("a2b3c4d5e6f7")
    assert revision.down_revision == "z1a2b3c4d5f6"
    source = (ALEMBIC_DIR / "versions" / "a2b3c4d5e6f7_add_news_sectors.py").read_text(
        encoding="utf-8"
    )
    assert "add_column" in source and "nullable=True" in source and "op.execute" not in source


def test_the_chain_has_one_head():
    """Two heads (or a reused revision id) make `alembic upgrade head` fail on deploy."""
    assert _scripts().get_heads() == ["d0e1f2a3b4c5"]


def test_stock_view_migration_creates_one_table_and_inserts_nothing():
    revision = _scripts().get_revision("f6a7b8c9d0e1")
    assert revision.down_revision == "e5f6a7b8c9d0"
    source = (ALEMBIC_DIR / "versions" / "f6a7b8c9d0e1_add_stock_view.py").read_text(
        encoding="utf-8"
    )
    assert "create_table" in source and "op.execute" not in source


def test_market_event_migration_creates_one_table_and_inserts_nothing():
    revision = _scripts().get_revision("a7b8c9d0e1f2")
    assert revision.down_revision == "f6a7b8c9d0e1"
    source = (ALEMBIC_DIR / "versions" / "a7b8c9d0e1f2_add_market_event.py").read_text(
        encoding="utf-8"
    )
    assert "create_table" in source and "op.execute" not in source


def test_instrument_is_active_migration_adds_columns_and_backfills_nothing():
    """Every row starts active; the collector's sync marks the delisted ones."""
    revision = _scripts().get_revision("c9d0e1f2a3b4")
    assert revision.down_revision == "b8c9d0e1f2a3"
    source = (ALEMBIC_DIR / "versions" / "c9d0e1f2a3b4_add_instrument_is_active.py").read_text(
        encoding="utf-8"
    )
    assert "add_column" in source and 'server_default=sa.text("true")' in source
    assert "op.execute" not in source
