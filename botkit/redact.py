"""Secrets out of log lines and error texts: the Bot API token, tokens and
keys in a URL query or under such a name in a dict, an Authorization header,
a password or a token in a URL, a session cookie, plus the secret values the
bot knows (its own token, keys sent in the chat, watchdog and hook
addresses). One formatter covers the message, its arguments and the traceback
of every logger — the Telegram library, aiohttp and apscheduler included."""

from __future__ import annotations

import logging
import re
from collections.abc import Callable, Iterable

# Every pattern starts at a literal or at one character and never rescans a run
# from inside it: a log line is anyone's text, and the time is linear in its length.
_PATTERNS = (
    (re.compile(r"(/bot)\d+:[A-Za-z0-9_-]+"), r"\1<token>"),                    # Bot API, /file/bot… too
    # A bare bot token, whatever stands before its digits: «bot123…», «id_123…».
    (re.compile(r"(?<!\d)\d{6,12}:[A-Za-z0-9_-]{30,}"), "<token>"),
    # Any query or fragment parameter whose name ENDS in a secret word: key,
    # api_key, access_key, auth_token, x_api_key, signature, password…
    (re.compile(r"([?&#][a-z0-9_-]*(?:key|token|secret|password|sig|signature|auth)=)"
                r"[^&\s'\"]+", re.I), r"\1<redacted>"),
    # The same names as a key of a dict or of JSON: {'li_at': '…'}, "api_key": "…".
    (re.compile(r"(['\"][a-z0-9_-]*(?:key|token|secret|password|cookie|li_at)['\"]\s*[:=]\s*['\"])"
                r"[^'\"]+", re.I), r"\1<redacted>"),
    # An Authorization header, as a line or as a dict entry.
    (re.compile(r"(authorization['\"]?\s*[:=]\s*['\"]?(?:(?:bearer|basic|token)\s+)?)[^\s'\"]+", re.I),
     r"\1<redacted>"),
    (re.compile(r"(\bli_at=)[^;&\s'\"]+", re.I), r"\1<cookie>"),               # the LinkedIn cookie
    # user:password@ and token@ in a URL, from its «://».
    (re.compile(r"(://)[^/\s:@]+:[^/\s@]+@"), r"\1<user>:<pass>@"),
    (re.compile(r"(://)[^/\s:@]+@"), r"\1<redacted>@"),
)
# Shorter values are too likely to be ordinary words.
MIN_SECRET_LEN = 8


def redact(text: str, values: Iterable[str] = ()) -> str:
    """The known values first, the longest first, then the patterns: a pattern
    rewrites a part of a known value (the query of a hook address) and what is
    left of it no longer matches; a value inside a longer one leaves its tail."""
    for value in sorted({v for v in values if v and len(v) >= MIN_SECRET_LEN}, key=len, reverse=True):
        text = text.replace(value, "<secret>")
    for rx, sub in _PATTERNS:
        text = rx.sub(sub, text)
    return text


def without_query(text: str) -> str:
    """For texts the owner sees (an alert, a check result): no URL query at
    all — an API check may carry its token under any parameter name."""
    return re.sub(r"\?[^\s'\"]*", "?…", text)


class RedactingFormatter(logging.Formatter):
    """Formats as usual, then masks — the message and the traceback alike."""

    def __init__(self, fmt: str, values: Callable[[], Iterable[str]] = tuple):
        super().__init__(fmt)
        self._values = values

    def format(self, record: logging.LogRecord) -> str:
        try:
            values = list(self._values())
        except Exception:            # a log line must never fail because of the mask
            values = []
        return redact(super().format(record), values)
