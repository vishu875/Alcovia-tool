"""Date parsing. Returns None for anything we cannot read: we never guess."""
from datetime import date, datetime, timedelta, timezone

IST = timezone(timedelta(hours=5, minutes=30))

_FORMATS = (
    "%d/%m/%Y %H:%M", "%d/%m/%Y %I:%M %p", "%d-%m-%Y %H:%M", "%d/%m/%Y", "%d-%m-%Y",
    "%d %b %Y %H:%M", "%d %b %Y", "%d %B %Y", "%b %d, %Y", "%B %d, %Y",
    "%Y/%m/%d", "%Y-%m-%d %H:%M", "%Y-%m-%d",
)


def parse_dt(value, default_tz=IST):
    """Parse to a timezone-aware datetime. Naive values are read as IST.
    Day-first is assumed for dd/mm/yyyy (India)."""
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=default_tz)
    if not isinstance(value, str) or not value.strip():
        return None
    s = value.strip()
    try:
        dt = datetime.fromisoformat(s.replace("Z", "+00:00").replace("z", "+00:00"))
        return dt if dt.tzinfo else dt.replace(tzinfo=default_tz)
    except ValueError:
        pass
    for fmt in _FORMATS:
        try:
            return datetime.strptime(s, fmt).replace(tzinfo=default_tz)
        except ValueError:
            continue
    return None


def parse_date(value):
    """Parse to a calendar date in IST, or None."""
    dt = parse_dt(value)
    return dt.astimezone(IST).date() if dt else None


def iso(dt):
    return dt.astimezone(IST).isoformat()
