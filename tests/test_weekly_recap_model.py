"""The weekly recap table: one row per week, a draft until a person approves it."""

from pathlib import Path

from tb_utils.ai import AiPurposeEnum
from tb_utils.models import WeeklyRecap, WeeklyRecapStatusEnum

MIGRATION = Path(__file__).parents[1] / "alembic/versions/c1d2e3f4a5b6_add_weekly_recap.py"


def test_one_row_per_week_and_a_new_row_is_a_draft():
    columns = WeeklyRecap.__table__.c
    assert columns.week_start.unique and not columns.week_start.nullable
    assert columns.status.server_default.arg == WeeklyRecapStatusEnum.DRAFT


def test_the_migration_creates_every_column_of_the_model():
    source = MIGRATION.read_text(encoding="utf-8")
    assert [c.name for c in WeeklyRecap.__table__.c if f'"{c.name}"' not in source] == []
    assert "op.execute" not in source


def test_the_recap_has_its_own_ai_purpose():
    assert AiPurposeEnum.WEEKLY_RECAP == "WEEKLY_RECAP"
