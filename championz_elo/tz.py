"""Time zone helpers — always report in Egypt time (Africa/Cairo)."""

from __future__ import annotations

import os
from datetime import datetime, timedelta, timezone, tzinfo

TZ_NAME = os.environ.get("CHAMPIONZ_TZ", "Africa/Cairo")


def _load_tz() -> tzinfo:
    try:
        from zoneinfo import ZoneInfo

        return ZoneInfo(TZ_NAME)
    except Exception:
        # Fallback when tzdata is unavailable (e.g. Windows without tzdata).
        return timezone(timedelta(hours=2), name="EET")


LOCAL_TZ = _load_tz()


def to_local(dt: datetime) -> datetime:
    """Convert an aware datetime to the configured local timezone."""
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(LOCAL_TZ)


def local_now() -> datetime:
    return datetime.now(timezone.utc).astimezone(LOCAL_TZ)
