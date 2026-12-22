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

# A pattern and its mask; the secret is what the pattern matches after its
# group 1. Every pattern starts at a literal or at one character and never
# rescans a run from inside it: a log line is anyone's text, and the time is
# linear in its length.
_NAME = r"[a-z0-9_-]*(?:key|token|secret|password|cookie|li_at)"
_PATTERNS = (
    (re.compile(r"(/bot)\d+:[A-Za-z0-9_-]+"), "<token>"),                       # Bot API, /file/bot… too
    # A bare bot token, whatever stands before its digits: «bot123…», «id_123…».
    (re.compile(r"(?<!\d)\d{6,12}:[A-Za-z0-9_-]{30,}"), "<token>"),
    # Any query or fragment parameter whose name ENDS in a secret word: key,
    # api_key, access_key, auth_token, x_api_key, signature, password… The «;»
    # is the end of «&amp;» and «&#38;»: a URL as it stands in HTML.
    (re.compile(r"([?&#;][a-z0-9_-]*(?:key|token|secret|password|sig|signature|auth)=)"
                r"[^&\s'\"]+", re.I), "<redacted>"),
    # Such a name as a key of a dict or of JSON ({'li_at': '…'}, "api_key": "…")
    # and an Authorization entry: the value up to the quote that opened it —
    # the other quote and an escaped one are a part of the value.
    *((re.compile(rf"(['\"]{_NAME}['\"]\s*[:=]\s*{q})(?:[^{q}\\\n]|\\.)++", re.I), "<redacted>") for q in "'\""),
    *((re.compile(rf"(authorization['\"]?\s*[:=]\s*{q}(?:[a-z]+[ \t]+)?)(?:[^{q}\\\n]|\\.)++", re.I), "<redacted>")
      for q in "'\""),
    # An Authorization header as a line: everything after the scheme, to the
    # end of the line (Digest carries its secrets in several fields). The
    # scheme is a word followed by more on the same line — never the value.
    (re.compile(r"(authorization[ \t]*[:=][ \t]*(?:[a-z]+[ \t]+)?)[^\s'\"][^\r\n]*", re.I), "<redacted>"),
    (re.compile(r"(\bli_at=)[^;&\s'\"]+", re.I), "<cookie>"),                  # the LinkedIn cookie
    # user:password@ and token@ in a URL, between its «://» and the «@» — never
    # across «/», «?» or «#»: an address in a query is not a login.
    (re.compile(r"(://)[^/\s:@?#]+:[^/\s@]+(?=@)"), "<user>:<pass>"),
    (re.compile(r"(://)[^/\s:@?#]+(?=@)"), "<redacted>"),
)
# Shorter values are too likely to be ordinary words.
MIN_SECRET_LEN = 8


def redact(text: str, values: Iterable[str] = ()) -> str:
    """Everything a pattern or a known value covers, each looked for in the
    text as it came: one mask cannot break the match of another (a pattern
    that rewrote the query of a known hook address left its path; a known
    value replaced inside a token would leave the token's tail). Runs that
    overlap become one mask, named by the run that starts first. The time is
    linear in the text; a known value that overlaps itself («aaaa…») costs
    its own length at each place it stands — the values are the bot's own."""
    spans = [(m.end(1) if rx.groups else m.start(), m.end(), label)
             for rx, label in _PATTERNS for m in rx.finditer(text)]
    for value in {v for v in values if v and len(v) >= MIN_SECRET_LEN}:
        at = text.find(value)
        while at >= 0:
            spans.append((at, at + len(value), "<secret>"))
            at = text.find(value, at + 1)
    out, pos = [], 0
    for start, end, label in sorted(spans, key=lambda span: (span[0], -span[1])):
        if start >= pos:             # a run inside the last mask adds nothing but its end
            out += [text[pos:start], label]
        pos = max(pos, end)
    return "".join(out) + text[pos:]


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
        try:
            line = super().format(record)
        except Exception as e:
            # A message that does not fit its arguments («%d» for a string). Raised,
            # it would reach logging's handleError, which prints the raw message and
            # arguments to stderr, past this mask: they are printed here, masked.
            line = f"{record.levelname} {record.name}: a log line did not format ({e!r}): {record.msg!r} % {record.args!r}"
        return redact(line, values)
