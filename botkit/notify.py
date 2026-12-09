"""When a notification goes out: the three priorities, quiet hours and a mute
(BOT_PRINCIPLES §4). The rule and the parsing only; where the hours and the
mute deadline are stored, and the sending itself, stay with each bot.

    CRITICAL  rings; passes quiet hours and a mute
    NORMAL    silent; waits through quiet hours and a mute, then a digest
    DIGEST    silent; waits only for a mute (the weekly report is the digest)
"""

from __future__ import annotations

import re
from datetime import timedelta
from enum import Enum

# The longest a duration from the chat may mean: «/mute 99999999999d» must
# not crash timedelta.
MAX_DURATION = timedelta(days=366)
# The words fmt_duration() writes are read back: «2ч», «30 мин», «1 дн».
_UNITS = {"": 60, "m": 60, "min": 60, "м": 60, "мин": 60, "h": 3600, "ч": 3600, "d": 86400, "д": 86400, "дн": 86400}
_DURATION = re.compile(r"(\d+)\s*([^\W\d_]*)")
# What a phone keyboard writes for a hyphen: en dash, em dash, minus.
_DASHES = str.maketrans("–—−", "---")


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
    """'23-8' → (23, 8), a dash of any length; None for 'off', empty,
    malformed or equal hours."""
    start, _, end = (raw or "").translate(_DASHES).partition("-")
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
    """'1h', '8h', '30m', '1d', '45' (minutes), '2ч', '30 мин', '1дн' →
    timedelta; None when it is unparseable, zero or longer than a year."""
    m = _DURATION.fullmatch((arg or "").strip().lower())
    unit = _UNITS.get(m.group(2)) if m else None
    try:
        seconds = int(m.group(1)) * unit if unit else 0
    except ValueError:               # more digits than int() reads
        return None
    return timedelta(seconds=seconds) if 0 < seconds <= MAX_DURATION.total_seconds() else None
