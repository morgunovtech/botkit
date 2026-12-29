"""For the tests of the bots and of this package: a Telegram that answers as
told, a store in memory, and check_store() — what botkit.delivery expects of a
bot's own store, run by each bot against its real database."""

from __future__ import annotations

import json
from collections import defaultdict
from dataclasses import dataclass, replace
from datetime import UTC, datetime

from botkit.delivery import OUTBOX_MAX, QUIET_MAX, Answer, Got, Letter, StoreRefused, surplus
from botkit.notify import Priority


@dataclass
class Sent:
    text: str
    buttons: str | None
    html: bool
    silent: bool = True
    photo: bytes | None = None
    edited: int | None = None

    @property
    def labels(self) -> list[str]:
        return [b["text"] for row in json.loads(self.buttons)["inline_keyboard"] for b in row] if self.buttons else []


class FakeTelegram:
    """answers: what the next requests get, in order; then all is delivered.
    chat: what a reader of the chat would see — a MAYBE is seen too."""

    def __init__(self, *answers: Answer | Got) -> None:
        self.answers = [a if isinstance(a, Answer) else Answer(a) for a in answers]
        self.requests: list[Sent] = []
        self.chat: list[Sent] = []

    def _take(self, sent: Sent) -> Answer:
        self.requests.append(sent)
        answer = self.answers.pop(0) if self.answers else Answer(Got.DELIVERED)
        if answer.got in (Got.DELIVERED, Got.MAYBE):
            self.chat.append(sent)
        return replace(answer, message_id=sent.edited or len(self.chat)) if answer.got is Got.DELIVERED else answer

    async def text(self, text, *, buttons, html, silent, preview) -> Answer:
        return self._take(Sent(text, buttons, html, silent))

    async def photo(self, photo, caption, *, buttons, html, silent) -> Answer:
        return self._take(Sent(caption, buttons, html, silent, photo=photo))

    async def edit(self, message_id, text, *, buttons, html) -> Answer:
        return self._take(Sent(text, buttons, html, edited=message_id))


class MemoryStore:
    """broken: every method raises StoreRefused; or a set of method names."""

    def __init__(self) -> None:
        self.quiet: list[Letter] = []
        self.shown: dict[int, Letter] = {}
        self.outbox: list[Letter] = []
        self.details: dict[int, str] = {}
        self.values: dict[str, str] = {}
        self.broken: bool | set[str] = False
        self._ids: dict[str, int] = defaultdict(int)

    def _try(self, what: str) -> None:
        if self.broken is True or (self.broken and what in self.broken):
            raise StoreRefused("database is locked")

    def _row(self, queue: str, letter: Letter) -> Letter:
        self._ids[queue] += 1       # as a database does: the text, the time and pack()
        return Letter.unpack(letter.text, letter.pack(), at=letter.at, id=self._ids[queue])

    async def quiet_add(self, letter):
        self._try("quiet_add")
        self.quiet.append(self._row("quiet", letter))
        over = surplus(self.quiet, QUIET_MAX)
        self.quiet = [x for x in self.quiet if x not in over]
        return len(over)

    async def quiet_peek(self):
        self._try("quiet_peek")
        return list(self.quiet)

    async def shelve(self, letter):
        self._try("shelve")
        return f"dg:{letter.id}"

    async def quiet_done(self, letters, opened):
        self._try("quiet_done")
        ids = {x.id for x in letters}
        self.shown |= {x.id: x for x in self.quiet if x.id in opened}
        self.quiet = [x for x in self.quiet if x.id not in ids]

    async def outbox_add(self, letter):
        self._try("outbox_add")
        self.outbox.append(self._row("outbox", letter))
        over = surplus(self.outbox, OUTBOX_MAX)
        self.outbox = [x for x in self.outbox if x not in over]
        return len(over)

    async def outbox_peek(self):
        self._try("outbox_peek")
        return list(self.outbox)

    async def outbox_mark(self, letter):
        self._try("outbox_mark")
        self.outbox = [letter if x.id == letter.id else x for x in self.outbox]

    async def outbox_delete(self, letter_id):
        self._try("outbox_delete")
        self.outbox = [x for x in self.outbox if x.id != letter_id]

    async def details_save(self, text):
        self._try("details_save")
        self.details[len(self.details) + 1] = text
        return len(self.details)

    async def get(self, key):
        self._try("get")
        return self.values.get(key)

    async def set(self, key, value):
        self._try("set")
        if value is None:
            self.values.pop(key, None)
        else:
            self.values[key] = value


async def check_store(store, letter: Letter) -> None:
    """AssertionError where a bot's store does not do what the Courier relies
    on. The store is empty; `letter` is one of the bot's own, with its extra."""
    at = datetime(2026, 1, 2, 3, 4, 5, tzinfo=UTC)
    letter = Letter.unpack(letter.text, letter.pack())       # the keyboard as pack() writes it
    full = replace(letter, at=at, short="коротко", more="more:1:ab", kinds=("a", "b"), asks=True, keep=True, asked=True,
                   opens="site:1", maybe=at, preview=False, counts=False)
    for add, peek in ((store.quiet_add, store.quiet_peek), (store.outbox_add, store.outbox_peek)):
        for sent in (full, replace(letter, at=at)):
            assert await add(sent) == 0
        first, second = await peek()
        assert first.id != second.id and isinstance(first.id, int)
        assert replace(first, id=None) == full, "a letter comes back as it was"
        assert replace(second, id=None) == replace(letter, at=at)
    first, second = await store.outbox_peek()
    await store.outbox_mark(replace(second, maybe=at))
    assert [x.maybe for x in await store.outbox_peek()] == [at, at]
    await store.outbox_delete(first.id)
    assert [x.id for x in await store.outbox_peek()] == [second.id]
    await store.outbox_delete(second.id)

    first, second = await store.quiet_peek()
    data = await store.shelve(first)
    assert data == await store.shelve(first), "a page sent again must not take a new row each time"
    assert 0 < len(data.encode()) <= 64
    await store.quiet_done([first, second], {first.id})
    assert await store.quiet_peek() == []

    for add, peek, limit in ((store.quiet_add, store.quiet_peek, QUIET_MAX),
                             (store.outbox_add, store.outbox_peek, OUTBOX_MAX)):
        await add(Letter("keep", keep=True, at=at))
        await add(Letter("rings", Priority.CRITICAL, at=at))
        dropped = sum([await add(Letter(str(n), at=at)) for n in range(limit)])
        left = [x.text for x in await peek()]
        assert dropped == 2 and len(left) == limit
        assert left[:2] == ["keep", "rings"] and left[2] == "2", "the oldest that does not ring goes first"

    assert await store.details_save("one") != await store.details_save("two")
    assert await store.get("k") is None
    await store.set("k", "v")
    assert await store.get("k") == "v"
    await store.set("k", None)
    assert await store.get("k") is None
