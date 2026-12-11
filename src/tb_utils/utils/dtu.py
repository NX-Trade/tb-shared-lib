from datetime import date, datetime, timedelta, timezone
from typing import Optional

from .enums import DateFormatEnum

TB_DT_MAPPING = {
    "expiry_date": DateFormatEnum.TB_DATE.value,
    "event_date": DateFormatEnum.TB_DATE.value,
    "on_date": DateFormatEnum.TB_DATE.value,
    "date_30d_ago": DateFormatEnum.TB_DATE.value,
    "timestamp": DateFormatEnum.FULL_TS.value,
    "last_update_time": DateFormatEnum.FULL_TS.value,
}

TODAY: str = datetime.today().strftime(DateFormatEnum.TB_DATE.value)


def str_to_date(date_str: str, fmt: str | None = None) -> date:
    """Convert a date string given in format to actual date."""

    fmt = fmt or DateFormatEnum.NSE_DATE.value
    try:
        return datetime.strptime(date_str, fmt).date()
    except ValueError:
        return datetime.strptime(date_str, DateFormatEnum.TB_DATE.value).date()


def date_to_str(val: date, fmt: str | None = None) -> str:
    """Convert a date to a string in the given format."""

    fmt = fmt or DateFormatEnum.TB_DATE.value
    return val.strftime(fmt) if isinstance(val, date) else val


def is_market_hours(current_time: Optional[datetime] = None) -> bool:
    """Check if the current time is within Indian market hours (9:00 AM - 4:00 PM IST, Mon-Fri)
    AND not an NSE trading holiday.
    """
    ist_tz = timezone(timedelta(hours=5, minutes=30))

    if current_time is None:
        current_time = datetime.now(ist_tz)
    else:
        if current_time.tzinfo is None:
            current_time = current_time.replace(tzinfo=ist_tz)
        else:
            current_time = current_time.astimezone(ist_tz)

    # Check trading holiday (includes weekends)
    # Imported here: tb_utils.calendar pulls in the DB and Redis layers, which import utils.
    from tb_utils.calendar import is_trading_holiday  # pylint: disable=import-outside-toplevel

    if is_trading_holiday(current_time.date()):
        return False

    market_start = current_time.replace(hour=9, minute=0, second=0, microsecond=0)
    market_end = current_time.replace(hour=16, minute=0, second=0, microsecond=0)

    return market_start <= current_time <= market_end
