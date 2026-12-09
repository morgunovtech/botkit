"""When a notification goes out: the three priorities, quiet hours and a mute
(BOT_PRINCIPLES §4). The rule and the parsing only; where the hours and the
mute deadline are stored, and the sending itself, stay with each bot.

    CRITICAL  rings; passes quiet hours and a mute
    NORMAL    silent; waits through quiet hours and a mute, then a digest
    DIGEST    silent; waits only for a mute (the weekly report is the digest)
"""

from __future__ import annotations

from datetime import timedelta
from enum import Enum

# The longest a duration from the chat may mean: «/mute 99999999999d» must
# not crash timedelta.
MAX_DURATION = timedelta(days=366)
_UNITS = {"m": 60, "h": 3600, "d": 86400}


class Priority(Enum):
    CRITICAL = "critical"
    NORMAL = "normal"
    DIGEST = "digest"


def held(priority: Priority, muted: bool, quiet: bool) -> bool:
    """Would a message of this priority wait right now? A mute holds all but
    CRITICAL; quiet hours hold NORMAL only."""
    if priority is Priority.CRITICAL:
        return False
    return muted or (quiet and priority is Priority.NORMAL)


def parse_hour_range(raw: str | None) -> tuple[int, int] | None:
    """'23-8' → (23, 8); None for 'off', empty, malformed or equal hours."""
    if not raw or "-" not in raw:
        return None
    start, _, end = raw.partition("-")
    try:
        hours = (int(start), int(end))
    except ValueError:
        return None
    return hours if all(0 <= h <= 23 for h in hours) and hours[0] != hours[1] else None


def in_hours(hours: tuple[int, int] | None, hour: int) -> bool:
    """Is a local hour inside a range from parse_hour_range? A range may wrap
    midnight (23-8); None is never."""
    if hours is None:
        return False
    start, end = hours
    return start <= hour < end if start < end else hour >= start or hour < end


def parse_duration(arg: str | None) -> timedelta | None:
    """'1h', '8h', '30m', '1d', '45' (minutes) → timedelta; None when it is
    unparseable, zero or longer than a year."""
    arg = (arg or "").strip().lower()
    if not arg:
        return None
    unit = _UNITS.get(arg[-1])
    try:
        seconds = int(arg[:-1]) * unit if unit else int(arg) * 60
    except ValueError:
        return None
    return timedelta(seconds=seconds) if 0 < seconds <= MAX_DURATION.total_seconds() else None
