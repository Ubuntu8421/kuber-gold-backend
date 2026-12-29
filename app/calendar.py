from datetime import date, timedelta, datetime, timezone
from calendar import monthrange
from zoneinfo import ZoneInfo
from app.money import DomainError

IST = ZoneInfo("Asia/Kolkata")
FREQUENCIES = {"daily", "weekly", "monthly"}


def now_utc():
    return datetime.now(timezone.utc)


def local_today(now=None):
    return (now or now_utc()).astimezone(IST).date()


def iso_now():
    return now_utc().isoformat(timespec="milliseconds")


def month_date(year, month, anchor):
    return date(year, month, min(anchor, monthrange(year, month)[1]))


def advance(d, frequency, anchor):
    if frequency == "daily":
        return d + timedelta(days=1)
    if frequency == "weekly":
        return d + timedelta(days=7)
    y, m = (d.year + 1, 1) if d.month == 12 else (d.year, d.month + 1)
    return month_date(y, m, anchor)


def schedule(frequency, today, start=None, anchor=None):
    if frequency not in FREQUENCIES:
        raise DomainError("invalid_frequency", "Choose daily, weekly or monthly.")
    if anchor is not None and (frequency != "monthly" or not 1 <= anchor <= 31):
        raise DomainError("invalid_day", "Choose a monthly billing day between 1 and 31.")
    if start:
        try:
            d = date.fromisoformat(start)
        except (ValueError, TypeError):
            raise DomainError("invalid_start", "Choose a start date in YYYY-MM-DD format.")
        if d < today:
            raise DomainError("past_start", "The start date is in the past. Choose today or a future date.")
        if frequency == "monthly" and anchor is not None and d != month_date(d.year, d.month, anchor):
            raise DomainError("invalid_start", "The start date does not match the monthly billing day.")
        return d, anchor or d.day
    if frequency == "monthly" and anchor:
        d = month_date(today.year, today.month, anchor)
        if d < today:
            d = advance(d, frequency, anchor)
        return d, anchor
    d = advance(today, frequency, today.day)
    return d, today.day
