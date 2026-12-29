"""How much the bot writes by itself, and what came of it: a record for every
delivered message — the owner's day, what it was about, did it ask for
something, did the owner press a button under it. A digest is one message.
Not counted: planned reports, answers to a press, an edit of a message.
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import Awaitable, Callable, Iterable
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Protocol

KEY = "noise"         # {"since": day, "days": {day: [[message id, [kinds], asks, [kinds answered]], …]}}
KEEP_DAYS = 35


class _Values(Protocol):
    async def get(self, key: str) -> str | None: ...
    async def set(self, key: str, value: str | None) -> None: ...


@dataclass(frozen=True)
class Lately:
    said: int
    asked: int                 # of them asking for something
    reacted: int               # of them answered by a press
    since: date | None         # the first counted day, when the counting began inside the period


class Noise:
    def __init__(self, store: _Values, today: Callable[[], Awaitable[date]]) -> None:
        self._store, self._today, self._lock = store, today, asyncio.Lock()

    async def _read(self) -> dict:
        try:
            data = json.loads(await self._store.get(KEY) or "{}")
        except ValueError:
            data = {}
        return data if isinstance(data, dict) and isinstance(data.get("days"), dict) else {"since": None, "days": {}}

    async def said(self, message_id: int | None, kinds: Iterable[str], asks: bool) -> None:
        async with self._lock:
            data, today = await self._read(), await self._today()
            oldest = (today - timedelta(days=KEEP_DAYS)).isoformat()
            data["days"] = {day: rows for day, rows in data["days"].items() if day > oldest}
            data["days"].setdefault(today.isoformat(), []).append([message_id, list(kinds), int(asks), []])
            data["since"] = data["since"] or today.isoformat()
            await self._store.set(KEY, json.dumps(data, ensure_ascii=False, separators=(",", ":")))

    async def reacted(self, message_id: int, kind: str | None = None) -> None:
        """A press under a message. kind: the line of a digest it was about;
        None — every kind of the message."""
        async with self._lock:
            data = await self._read()
            for rows in data["days"].values():
                for row in rows:
                    if row[0] != message_id:
                        continue
                    answered = sorted({*row[3], *([kind] if kind else row[1] or [""])})
                    if answered != row[3]:
                        row[3] = answered
                        await self._store.set(KEY, json.dumps(data, ensure_ascii=False, separators=(",", ":")))
                    return

    async def _rows(self, days: int) -> tuple[list, str | None, date]:
        data, first = await self._read(), await self._today() - timedelta(days=days - 1)
        return [r for day, rows in data["days"].items() if day >= first.isoformat() for r in rows], data["since"], first

    async def lately(self, days: int) -> Lately:
        """The last `days` days, today included."""
        rows, since, first = await self._rows(days)
        began = date.fromisoformat(since) if since and since > first.isoformat() else None
        return Lately(len(rows), sum(r[2] for r in rows), sum(bool(r[3]) for r in rows), began)

    async def by_kind(self, days: int) -> dict[str, tuple[int, int]]:
        """{kind: (messages with it, of them answered about it)}."""
        out: dict[str, tuple[int, int]] = {}
        for _, kinds, _, answered in (await self._rows(days))[0]:
            for kind in kinds:
                said, reacted = out.get(kind, (0, 0))
                out[kind] = (said + 1, reacted + (kind in answered))
        return out
