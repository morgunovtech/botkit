"""The bot's own running: its log, the steps of its start, and which of its
scheduled jobs are broken."""

from __future__ import annotations

import logging
import os
from collections.abc import Awaitable, Callable, Iterable

from botkit.redact import RedactingFormatter

LOG_FORMAT = "%(asctime)s [%(levelname)s] %(name)s: %(message)s"
logger = logging.getLogger(__name__)


def log_level() -> int:
    """LOG_LEVEL from the environment (DEBUG, INFO, WARNING, ERROR); INFO when
    it is empty or not a level name — a typo must not stop the bot."""
    level = logging.getLevelName((os.getenv("LOG_LEVEL") or "INFO").strip().upper())
    return level if isinstance(level, int) else logging.INFO


def setup_logging(values: Callable[[], Iterable[str]], quiet: Iterable[str] = ()) -> None:
    """One masked log. values: the secrets the bot knows at the moment a line
    is written; quiet: loggers whose INFO is noise. A root handler that is
    there already goes, one on a named logger masks from now on."""
    handler = logging.StreamHandler()
    handler.setFormatter(RedactingFormatter(LOG_FORMAT, values))
    logging.basicConfig(level=log_level(), handlers=[handler], force=True)
    for named in logging.root.manager.loggerDict.values():
        for other in getattr(named, "handlers", ()):
            other.setFormatter(handler.formatter)
    for name in quiet:
        logging.getLogger(name).setLevel(max(logging.WARNING, log_level()))


async def step(name: str, coro: Awaitable) -> None:
    """A start step that must not stop the start: logged and skipped."""
    try:
        await coro
    except Exception:
        logger.exception("Start step «%s» failed — going on without it", name)


class JobStreaks:
    """A scheduled job that keeps failing, or keeps being skipped because its
    last run still hangs, is told to the owner once per streak: the log alone
    is read by nobody. often: jobs that run every minute — three in a row,
    any other job at once."""

    def __init__(self, often: Iterable[str] = ()) -> None:
        self._often, self._fails, self._told = frozenset(often), {}, set()

    def ok(self, job: str) -> None:
        self._fails.pop(job, None)
        self._told.discard(job)

    def failed(self, job: str) -> bool:
        """Is it time to tell the owner?"""
        n = self._fails[job] = self._fails.get(job, 0) + 1
        if job in self._told or n < (3 if job in self._often else 1):
            return False
        self._told.add(job)
        return True

    @property
    def broken(self) -> frozenset[str]:
        return frozenset(self._told)
