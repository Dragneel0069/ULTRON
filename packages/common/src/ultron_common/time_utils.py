"""UTC-first time utilities, DST-aware display formatting, and FX/Gold session helpers."""

from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from ultron_common.enums import MarketSession, Timeframe

DEFAULT_DISPLAY_TIMEZONE = "Asia/Kolkata"

_TIMEFRAME_SECONDS: dict[Timeframe, int] = {
    Timeframe.TICK: 0,
    Timeframe.M1: 60,
    Timeframe.M5: 300,
    Timeframe.M15: 900,
    Timeframe.M30: 1800,
    Timeframe.H1: 3600,
    Timeframe.H4: 14400,
    Timeframe.D1: 86400,
    Timeframe.W1: 604800,
    Timeframe.MN1: 2592000,
}


def now_utc() -> datetime:
    """Return current timezone-aware UTC timestamp."""
    return datetime.now(UTC)


def ensure_utc(dt: datetime | str | float | int) -> datetime:
    """Normalize a datetime, ISO string, or Unix epoch timestamp to timezone-aware UTC."""
    if isinstance(dt, (int, float)):
        return datetime.fromtimestamp(float(dt), tz=UTC)
    if isinstance(dt, str):
        normalized = dt.strip()
        if normalized.endswith("Z"):
            normalized = normalized[:-1] + "+00:00"
        parsed = datetime.fromisoformat(normalized)
        return parsed.replace(tzinfo=UTC) if parsed.tzinfo is None else parsed.astimezone(UTC)
    if dt.tzinfo is None:
        return dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC)


def resolve_zone(tz_name: str = DEFAULT_DISPLAY_TIMEZONE) -> ZoneInfo:
    """Resolve an IANA timezone name with explicit error on invalid timezone."""
    try:
        return ZoneInfo(tz_name)
    except ZoneInfoNotFoundError as exc:
        raise ValueError(f"Unsupported IANA timezone: {tz_name}") from exc


def to_display_tz(dt: datetime | str | float | int, tz_name: str = DEFAULT_DISPLAY_TIMEZONE) -> datetime:
    """Convert any timestamp to the configured display timezone (DST-aware)."""
    utc_dt = ensure_utc(dt)
    return utc_dt.astimezone(resolve_zone(tz_name))


def format_display_tz(
    dt: datetime | str | float | int,
    tz_name: str = DEFAULT_DISPLAY_TIMEZONE,
    fmt: str = "%Y-%m-%d %H:%M:%S %Z",
) -> str:
    """Format an internal UTC timestamp in the configured display timezone."""
    return to_display_tz(dt, tz_name=tz_name).strftime(fmt)


def timeframe_seconds(timeframe: Timeframe | str) -> int:
    """Return nominal duration in seconds for a timeframe."""
    tf = timeframe if isinstance(timeframe, Timeframe) else Timeframe(timeframe)
    return _TIMEFRAME_SECONDS[tf]


def is_fx_weekend_closed(dt: datetime | str | float | int) -> bool:
    """Return True during standard FX weekend closure (Fri 22:00 UTC .. Sun 22:00 UTC)."""
    utc_dt = ensure_utc(dt)
    wd = utc_dt.weekday()  # Mon=0 .. Sun=6
    if wd == 5:
        return True
    if wd == 4 and utc_dt.hour >= 22:
        return True
    return bool(wd == 6 and utc_dt.hour < 22)


def is_gold_daily_break(dt: datetime | str | float | int) -> bool:
    """Return True during standard XAUUSD rollover break (22:00-23:00 UTC) or FX weekend."""
    utc_dt = ensure_utc(dt)
    if is_fx_weekend_closed(utc_dt):
        return True
    return utc_dt.hour == 22


def next_fx_open_utc(dt: datetime | str | float | int) -> datetime:
    """Return the next FX market open UTC timestamp (returns input if already open)."""
    utc_dt = ensure_utc(dt)
    if not is_fx_weekend_closed(utc_dt):
        return utc_dt
    days_until_sunday = (6 - utc_dt.weekday()) % 7
    candidate = (utc_dt + timedelta(days=days_until_sunday)).replace(
        hour=22, minute=0, second=0, microsecond=0
    )
    if candidate <= utc_dt:
        candidate += timedelta(days=7)
    return candidate


def classify_market_session(dt: datetime | str | float | int) -> MarketSession:
    """Classify a UTC timestamp into primary FX/Gold liquidity session windows.

    Reference desk windows (DST-aware for London and New York):
      - Tokyo/Asia: 00:00 - 09:00 UTC
      - London: 08:00 - 17:00 Europe/London
      - New York: 08:00 - 17:00 America/New_York
      - OVERLAP_LDN_NY when both London and New York desks are active.
    """
    utc_dt = ensure_utc(dt)
    if is_fx_weekend_closed(utc_dt):
        return MarketSession.OFF_SESSION

    ldn = utc_dt.astimezone(resolve_zone("Europe/London"))
    nyc = utc_dt.astimezone(resolve_zone("America/New_York"))

    in_london = ldn.weekday() < 5 and 8 <= ldn.hour < 17
    in_ny = nyc.weekday() < 5 and 8 <= nyc.hour < 17
    in_asia = utc_dt.weekday() < 5 and 0 <= utc_dt.hour < 9

    if in_london and in_ny:
        return MarketSession.OVERLAP_LDN_NY
    if in_london:
        return MarketSession.LONDON
    if in_ny:
        return MarketSession.NEW_YORK
    if in_asia:
        return MarketSession.ASIA
    return MarketSession.OFF_SESSION
