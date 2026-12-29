"""The bot's own watchdog (BOT_PRINCIPLES §6): what the answer to a ping
means. healthchecks.io answers a check that does not exist with HTTP 200 and
«OK (not found)»: the body is read, not only the status. The request is the
bot's: this package opens no connection."""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable
from urllib.parse import urlsplit

from botkit.i18n import t

logger = logging.getLogger(__name__)

TIMEOUT = 10        # s
_REASONS = {
    "not_found": "check не найден — удалён или ссылка скопирована не целиком",
    "rejected": "отвечает ошибкой {status}",
    "timeout": "не ответил за 10 с",
    "connect": "не удаётся подключиться — сеть или DNS",
    "error": "не отвечает",
}
PHRASES = tuple(_REASONS.values())
# Not reaching the watchdog says nothing about its address (⚠️ «could not
# check»); an answer that refuses it does (🟠 — fix the address).
UNCHECKED = frozenset({"timeout", "connect", "error"})


def name(url: str) -> str:
    """What a screen says instead of the address, which is a secret."""
    try:
        host = (urlsplit(url).hostname or "").lower()
    except ValueError:
        return ""
    return "healthchecks.io" if f".{host}".endswith((".hc-ping.com", ".healthchecks.io")) else host


async def ping(fetch: Callable[[], Awaitable[tuple[int, str]]]) -> str | None:
    """fetch() makes the request and returns (status, the start of the body).
    None — the watchdog took the mark; else why not, as a code for reason().
    «OK (rate limited)» is no failure: the check was marked this very minute."""
    try:
        status, body = await fetch()
    except TimeoutError:
        return "timeout"
    except OSError:              # aiohttp's connection errors are OSError too
        return "connect"
    except Exception as e:       # its text may carry the whole address: the type only
        logger.warning("Watchdog ping failed: %s", type(e).__name__)
        return "error"
    if status >= 300:
        return f"rejected:{status}"
    return "not_found" if "not found" in body.lower() else None


def reason(code: str) -> str:
    """'rejected:403' → «отвечает ошибкой 403», in the chat language."""
    kind, _, status = code.partition(":")
    return t(_REASONS.get(kind, _REASONS["error"])).format(status=status)
