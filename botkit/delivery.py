"""A message the bot sends by itself is not lost (BOT_PRINCIPLES §3–4): one
way out for both bots. The Courier decides what happens to a Letter; what
differs between the bots comes in from outside:

    transport  one request to Telegram and its Answer (botkit.tg for aiogram)
    store      the two queues, the full texts and a few values, in the bot's
               own database; a write it refuses is StoreRefused
    desk       the bot's settings and its buttons (Desk, overridden)

What happens to a letter:

    held by quiet hours or a mute  → the quiet queue, then one digest
    Telegram took it               → done; its end may later be written into it
    Telegram is away               → the outbox, retried every minute, marked late
    the answer did not come        → the outbox, marked «may be a repeat»
    Telegram refuses the form      → simpler: plain text, then without buttons
    refused in every form          → dropped, and the owner is told, once a day
    the chat is gone               → Outcome.GONE, the caller tries again later

send() never raises an error of Telegram or of the store. The one gap: a crash
in the very moment of the first request loses that letter, since nothing is
written before a letter has to wait.

Text here is Russian, the key of each bot's translation: PHRASES lists it.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import time
from collections.abc import Awaitable, Callable, Iterable
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from enum import Enum
from typing import Protocol

from botkit.i18n import plural, t
from botkit.noise import Noise
from botkit.notify import Priority
from botkit.text import SAFE_LIMIT, TG_CAPTION_LIMIT, TG_MESSAGE_LIMIT, clip, esc, plain

logger = logging.getLogger(__name__)

OUTBOX_MAX = 50          # letters waiting for Telegram
QUIET_MAX = 200          # letters waiting for the end of the silence
RETRY_AFTER_MAX = 30     # s: a flood-control wait this short is sat out in place…
FLOOD_WAIT_EVERY = 60    # s: …but once a minute at most — a storm must not hold the caller
FLUSH_PACE = 1.0         # s between outbox letters: about a message a second per chat
HEADLINE_MAX = 300       # a digest line
NOTE_ROOM = 100          # a digest page leaves room for the note that it may be a repeat
DIGEST_BUTTONS = 8       # «ℹ️ N» under one digest message: two rows of four

OUTBOX_DROPPED = "outbox_dropped"     # how many letters did not fit and were not said yet
QUIET_DROPPED = "pending_dropped"
REFUSED_KEY = "refused_letters"       # {"day": told on, "n": refused since}
SERVICE = "service"       # Letter.extra: a note about the delivery itself, no reason for another
OPENED_KEY = "alert_msg:"             # <key> → the newest delivered message whose end is still to come

NO_BUTTONS = "(кнопки под сообщением Telegram не принял — отправил без них)"
LATE = "⏳ Задержалось с {time}, отправляю сейчас:"
REPEAT = "⚠️ Если это сообщение уже было — это повтор: в {time} Telegram не подтвердил доставку."
AGAIN = "(возможно, повтор)"
WAS = "Было:"
DIGEST_HEAD = "🌙 Накопилось, пока было тихо:"
DIGEST_MORE = "🌙 (продолжение)"
DIGEST_HINT = "ℹ️ N — пункт целиком, с его кнопками."
DIGEST_DROPPED = "(ещё {n} {messages} не сохранил — очередь держит последние {max})"
OVERFLOW = "⚠️ Пока Telegram не принимал сообщения, {n} из них не поместились в очередь и потерялись. " \
           "Что сейчас не так — на 🏠 Главной."
REFUSED = "⚠️ Telegram не принял моё сообщение ни в каком виде, я его убрал. О чём оно было: «{headline}»."
REFUSED_BEFORE = "До него так же пропали: {n}."
PHRASES = (NO_BUTTONS, LATE, REPEAT, AGAIN, WAS, DIGEST_HEAD, DIGEST_MORE, DIGEST_HINT, DIGEST_DROPPED, OVERFLOW,
           REFUSED, REFUSED_BEFORE)
PLURALS = (("старое сообщение", "старых сообщения", "старых сообщений"),)


class Got(Enum):
    DELIVERED = "delivered"
    MAYBE = "maybe"            # the request left, the answer did not come
    LATER = "later"            # no network, 5xx, flood control
    REFUSED = "refused"        # this form of the message, never
    GONE = "gone"              # blocked, or no such chat


@dataclass(frozen=True)
class Answer:
    got: Got
    message_id: int | None = None
    wait: float | None = None     # s, when Telegram named it
    why: str = ""                 # for the log; never an address with the token in it


class StoreRefused(Exception):
    """The database did not take the write (or the read): disk full, locked."""


class Brief(str):
    """An alert with a short form: the string is the whole of it — headline,
    meaning, what to do, the technical line — and .short is what a message
    that does not ring shows: the headline and what to do."""

    short: str

    def __new__(cls, full: str, short: str) -> Brief:
        obj = super().__new__(cls, full)
        obj.short = short
        return obj


@dataclass(frozen=True)
class Letter:
    text: str
    priority: Priority = Priority.NORMAL
    buttons: str | None = None        # the message's own keyboard, Bot API JSON
    html: bool = True
    preview: bool = True
    short: str | None = None          # shown instead of text, the whole behind «ℹ️ Подробнее»
    more: str | None = None           # callback data of that button, once the whole is saved
    kinds: tuple[str, ...] = ()       # for the noise counter: what this message is about
    asks: bool | None = None          # is there something to do about it; None — 🔴 and 🟠 say yes
    counts: bool = True               # False: a planned report, a service note
    keep: bool = False                # never dropped to make room
    asked: bool = False               # the owner's own press asked for it: no silence holds it, nothing counts it
    opens: str | None = None          # the key of the trouble it is about: its end is written into it
    extra: dict = field(default_factory=dict)     # the bot's own, carried as it is (JSON)
    maybe: datetime | None = None     # when Telegram did not confirm it
    at: datetime | None = None        # when it happened; aware
    id: int | None = None             # its row in a queue

    def pack(self) -> str:
        """Everything but the text, the time and the id, as one JSON object
        that is still a valid keyboard: a version of the bot that knows only
        keyboards reads the buttons and passes over the rest."""
        rows = json.loads(self.buttons).get("inline_keyboard", []) if self.buttons else []
        data = {name: value for name, value in (
            ("priority", self.priority.value), ("html", self.html), ("preview", self.preview),
            ("short", self.short), ("more", self.more), ("kinds", list(self.kinds)), ("asks", self.asks),
            ("counts", self.counts), ("keep", self.keep), ("asked", self.asked), ("opens", self.opens),
            ("extra", self.extra),
            ("maybe", self.maybe.isoformat() if self.maybe else None))}
        return json.dumps({"inline_keyboard": rows, "letter": data}, ensure_ascii=False)

    @classmethod
    def unpack(cls, text: str, raw: str | None, **known) -> Letter:
        """pack() read back; `known` is what the row says besides (id, at) and
        the defaults for a row written before pack(): a bare keyboard, or the
        bot's own JSON object, which becomes `extra`."""
        try:
            data = json.loads(raw) if raw else {}
        except ValueError:
            data = {}
        if not isinstance(data, dict):
            data = {}
        rows, packed = data.pop("inline_keyboard", None), data.pop("letter", None)
        values = {"buttons": json.dumps({"inline_keyboard": rows}, ensure_ascii=False) if rows else None, **known}
        if isinstance(packed, dict):
            values |= {k: packed[k] for k in ("html", "preview", "short", "more", "asks", "counts", "keep", "asked",
                                              "opens", "extra") if k in packed}
            values["kinds"] = tuple(packed.get("kinds") or ())
            values["maybe"] = datetime.fromisoformat(packed["maybe"]) if packed.get("maybe") else None
            values["priority"] = Priority(packed.get("priority", Priority.NORMAL.value))
        elif data:
            values["extra"] = data
        return cls(text, **values)

    @property
    def shown(self) -> str:
        """The words in the chat: the short form once the whole is behind its button."""
        return self.short if self.short and self.more else self.text

    @property
    def counted(self) -> bool:
        return self.counts and self.priority is not Priority.DIGEST

    @property
    def asking(self) -> bool:
        return self.text.startswith(("🔴", "🟠")) if self.asks is None else self.asks


class State(Enum):
    SENT = "sent"
    WRITTEN = "written"        # into the message about the beginning
    QUEUED = "queued"          # waits for the end of the silence
    KEPT = "kept"              # waits for Telegram
    REFUSED = "refused"        # Telegram will never take it; the owner was told
    GONE = "gone"
    NOBODY = "nobody"          # no owner yet


@dataclass(frozen=True)
class Outcome:
    """True: do not send it again — it is delivered, waits here, or can never
    be delivered. False: nobody took care of it."""
    state: State
    message_id: int | None = None

    def __bool__(self) -> bool:
        return self.state not in (State.GONE, State.NOBODY)


class Transport(Protocol):
    """One request to the owner's chat. Nothing raises: every end is an Answer."""

    async def text(self, text: str, *, buttons: str | None, html: bool, silent: bool, preview: bool) -> Answer: ...
    async def photo(self, photo: bytes, caption: str, *, buttons: str | None, html: bool, silent: bool) -> Answer: ...
    async def edit(self, message_id: int, text: str, *, buttons: str | None, html: bool) -> Answer: ...


class Store(Protocol):
    """The bot's database. Any method may raise StoreRefused. A queue over its
    limit drops what surplus() names and returns how many."""

    async def quiet_add(self, letter: Letter) -> int: ...
    async def quiet_peek(self) -> list[Letter]: ...                      # oldest first, not shown yet
    async def shelve(self, letter: Letter) -> str: ...                   # callback data that opens it whole later
    async def quiet_done(self, letters: list[Letter], opened: set[int]) -> None: ...     # ids behind «ℹ️ N»
    async def outbox_add(self, letter: Letter) -> int: ...
    async def outbox_peek(self) -> list[Letter]: ...                     # oldest first
    async def outbox_mark(self, letter: Letter) -> None: ...             # the same row, `maybe` set
    async def outbox_delete(self, letter_id: int) -> None: ...
    async def details_save(self, text: str) -> int: ...
    async def get(self, key: str) -> str | None: ...
    async def set(self, key: str, value: str | None) -> None: ...


class Desk:
    """The bot's side of the decisions; a bot overrides what it needs."""

    def ready(self) -> bool:
        """Is there an owner to write to?"""
        return True

    async def holds(self, priority: Priority) -> bool:
        """Would a message of this priority wait right now (botkit.notify.held)?"""
        return False

    async def dress(self, letter: Letter) -> str | None:
        """The keyboard the message goes out with: its own buttons, «ℹ️
        Подробнее» when letter.more is set, «🏠 Главная»."""
        return letter.buttons

    async def stamp(self, at: datetime) -> str:
        """A time as the owner reads it: «03:12» today, «8 ноя 23:15» earlier."""
        return f"{at:%H:%M}"

    async def under_digest(self, letters: list[Letter]) -> str | None:
        """The buttons all lines of a digest share, below «ℹ️ N»."""
        return None

    def apart(self, letter: Letter) -> bool:
        """Does it come after the digest, whole, instead of being its line?"""
        return False

    def more_behind(self, letter: Letter) -> bool:
        """Is there something behind the headline besides more text and buttons?"""
        return False

    def store_ok(self) -> bool:
        """False while the database is known to refuse writes."""
        return True

    def store_failed(self, error: StoreRefused) -> None:
        """The store refused; the Courier goes on without it."""

    def logged(self, letter: Letter) -> str:
        """The message as the log names it; a bot whose headlines carry names or addresses says less."""
        return headline(letter)[:60]

    def answered(self, answer: Answer) -> None:
        """What Telegram said to the last form of a message (for /health)."""


def details_tag(text: str) -> str:
    """A few hex digits of the full text, carried by «ℹ️ Подробнее»: a restored
    backup gives the row numbers out again, and a button from before must not
    open the details of a later alert that got its number."""
    return hashlib.sha256(text.encode()).hexdigest()[:8]


def surplus(letters: Iterable[Letter], limit: int) -> list[Letter]:
    """Which letters leave a queue that is over its limit: the oldest that
    does not ring first, then the oldest; one with `keep` never."""
    letters = list(letters)
    may_go = sorted((x for x in letters if not x.keep), key=lambda x: (
        x.priority is Priority.CRITICAL, x.at.timestamp() if x.at else float("inf")))      # no time yet: it came now
    return may_go[:max(0, len(letters) - limit)]


# ── The digest, as pure text ─────────────────────────────────────────────────

def first_line(letter: Letter) -> str:
    """The alert's own first line, without tags and past a note above it: why
    it comes late (⏳, 🕒), or why it was held back (🔕 above a 🔴 or a 🟠)."""
    lines = [line.strip() for line in plain(letter.text, letter.html, links=False).split("\n") if line.strip()]
    own = [line for line in lines if not line.startswith(("⏳", "🕒"))]
    if len(own) > 1 and own[0].startswith("🔕") and own[1].startswith(("🔴", "🟠")):
        own = own[1:]
    return (own or lines or [""])[0]


def headline(letter: Letter) -> str:
    line = first_line(letter).rstrip(":").rstrip()
    return line if len(line) <= HEADLINE_MAX else line[:HEADLINE_MAX - 1] + "…"


def rank(letter: Letter) -> int:
    line = first_line(letter)
    return 0 if line.startswith("🔴") else 1 if line.startswith("🟠") else 2


@dataclass
class Page:
    text: str
    letters: list[Letter] = field(default_factory=list)
    opened: list[tuple[int, Letter]] = field(default_factory=list)      # (N, the letter «ℹ️ N» opens)


def _instant(at: datetime) -> str:
    """One zone, so that the later moment is the greater string."""
    return at.astimezone(UTC).isoformat(timespec="microseconds")


def _units(text: str) -> int:
    """Telegram counts in UTF-16: an emoji is two."""
    return len(text) + sum(ord(c) > 0xFFFF for c in text)


def pages(lines: list[tuple[Letter, str, bool]], head: str, limit: int = SAFE_LIMIT - NOTE_ROOM) -> list[Page]:
    """(letter, its time, is there more behind the headline) → digest messages:
    🔴 first, then 🟠, then the rest, the oldest first within a level, numbered
    through; a page ends at the limit or at DIGEST_BUTTONS «ℹ️ N»."""
    hint = "\n" + t(DIGEST_HINT)
    out = [Page(head + "\n\n")]
    for n, (letter, stamp, more) in enumerate(sorted(lines, key=lambda line: rank(line[0])), 1):
        what = f"{headline(letter)} {t(AGAIN)}" if letter.maybe else headline(letter)
        line = f"{n}. {stamp} · {what}\n" if stamp else f"{n}. {what}\n"
        page = out[-1]
        if page.letters and (_units(page.text + line + hint) > limit
                             or (more and len(page.opened) >= DIGEST_BUTTONS)):
            page = Page(t(DIGEST_MORE) + "\n\n")
            out.append(page)
        page.text += line
        page.letters.append(letter)
        if more:
            page.opened.append((n, letter))
    for page in out:
        page.text = (page.text + hint if page.opened else page.text).rstrip()
    return out if out[0].letters else []


def _cut(text: str, html: bool, limit: int = TG_MESSAGE_LIMIT) -> str:
    """The longest beginning that fits the limit, in Telegram's units."""
    if _units(text) <= limit:
        return text
    room = min(limit, len(text) - 1)
    while True:
        cut = clip(text, room) if html else text[:room - 1] + "…"
        over = _units(cut) - limit
        if over <= 0:
            return cut
        room -= max(1, over // 2)


def _rows(raw: str | None) -> list:
    return json.loads(raw).get("inline_keyboard", []) if raw else []


# ── The courier ──────────────────────────────────────────────────────────────

class Courier:
    def __init__(self, transport: Transport, store: Store, desk: Desk, noise: Noise | None = None, *,
                 sleep: Callable[[float], Awaitable] = asyncio.sleep,
                 now: Callable[[], datetime] = lambda: datetime.now(UTC),
                 monotonic: Callable[[], float] = time.monotonic) -> None:
        self.transport, self.store, self.desk, self.noise = transport, store, desk, noise
        self._sleep, self._now, self._monotonic = sleep, now, monotonic
        self._no_wait_until = float("-inf")
        self._memory: list[Letter] = []          # what neither Telegram nor the database took yet (_store_memory)
        # Rows already delivered whose delete the database refused: never twice.
        self._outbox_done: set[int] = set()
        self._quiet_done: set[int] = set()
        self._maybe: dict[int, datetime] = {}    # not confirmed, and the database refused the mark
        self._unsaid: dict[str, int] = {}        # dropped, and the database refused the count
        self._told: dict[str, int] = {}          # said, and the database refused to write it off
        self._refusal_told = ""                  # the day of the last notice, should the database refuse it
        self._flushing: set[str] = set()
        self._counters, self._openings = asyncio.Lock(), asyncio.Lock()

    async def send(self, letter: Letter, *, photo: bytes | None = None, closes: str | None = None,
                   asked: bool = False, loud: bool | None = None) -> Outcome:
        """photo: the text is its caption; a picture is never queued — a letter
        that has to wait, waits without it. closes: the key of the trouble that
        is over — written into the message about its beginning when that one is
        in the chat and did not ring. asked: Letter.asked. loud: the trouble
        is a 🔴 one whatever the letter's priority: its end is a message."""
        if not self.desk.ready():
            logger.warning("No owner yet — not sent: %s", self.desk.logged(letter))
            return Outcome(State.NOBODY)
        asked = asked or letter.asked
        letter = replace(letter, at=letter.at or self._now(), asked=asked, counts=letter.counts and not asked)
        loud = letter.priority is Priority.CRITICAL if loud is None else loud
        if closes and await self._written(closes, letter, loud):
            return Outcome(State.WRITTEN)
        if letter.opens:
            await self._forget_opening(letter.opens, letter.at)
            if loud:
                letter = replace(letter, opens=None)
        if await self._waits(letter):
            return Outcome(State.QUEUED)
        letter = await self._shorten(letter)
        answer = await self._post(letter, photo=photo)
        match answer.got:
            case Got.DELIVERED:
                await self._delivered(letter, answer)
                return Outcome(State.SENT, answer.message_id)
            case Got.REFUSED:
                await self._refused(letter)
                return Outcome(State.REFUSED)
            case Got.GONE:
                return Outcome(State.GONE)
        await self._keep(replace(letter, maybe=self._now()) if answer.got is Got.MAYBE else letter)
        return Outcome(State.KEPT)

    async def direct(self, letter: Letter) -> bool:
        """Straight to the owner with no store on the way: for «не могу
        записать в базу» itself."""
        return self.desk.ready() and (await self._post(letter)).got is Got.DELIVERED

    async def edit(self, message_id: int, letter: Letter) -> bool:
        """The message as it should be now; False: it could not be changed."""
        if not self.desk.ready():
            return False
        buttons = await self.desk.dress(letter)
        answer = await self._call(lambda: self.transport.edit(
            message_id, _cut(letter.text, letter.html), buttons=buttons, html=letter.html))
        return answer.got is Got.DELIVERED

    async def open(self, letter: Letter) -> bool:
        """«ℹ️ N» under a digest: the letter as it would have come by itself,
        with its buttons, below the digest. False: Telegram did not take it."""
        if not self.desk.ready():
            return False
        return (await self._post(replace(await self._whole(letter), priority=Priority.NORMAL))).got is Got.DELIVERED

    # ── one letter ──

    async def _waits(self, letter: Letter) -> bool:
        """Is it held by the silence, and in the quiet queue now?"""
        return not letter.asked and await self.desk.holds(letter.priority) and await self._queue(letter)

    async def _whole(self, letter: Letter) -> Letter:
        """With the time it happened above — unless a full-length text has no room for it."""
        stamp = f"🕒 {await self.desk.stamp(letter.at)}\n" if letter.at else ""
        room = _units(stamp + letter.text) <= TG_MESSAGE_LIMIT
        return replace(letter, text=stamp + letter.text if room else letter.text, short=None, at=None,
                       more=None if letter.short else letter.more)

    async def _shorten(self, letter: Letter) -> Letter:
        """A letter that does not ring goes out short; the whole when the
        store will not keep it: a long alert beats a lost one."""
        if not letter.short or letter.priority is Priority.CRITICAL or letter.short.strip() == letter.text.strip():
            return replace(letter, short=None)
        full = _cut(letter.text, letter.html)
        try:
            row = await self.store.details_save(full)
        except StoreRefused as e:
            self.desk.store_failed(e)
            return replace(letter, short=None)
        return replace(letter, more=f"more:{row}:{details_tag(full)}")

    async def _note(self, letter: Letter, late: bool) -> str:
        if letter.maybe:
            note = t(REPEAT).format(time=await self.desk.stamp(letter.maybe))
        elif late and letter.at:
            note = t(LATE).format(time=await self.desk.stamp(letter.at))
        else:
            return ""
        return f"{note}\n\n"

    async def _post(self, letter: Letter, *, photo: bytes | None = None, late: bool = False,
                    bare: bool = True) -> Answer:
        """The first form Telegram takes: as it is, then without the markup it
        cannot parse, then — bare — without the buttons it cannot take: the
        whole text, for «ℹ️ Подробнее» goes with them."""
        head, buttons = await self._note(letter, late), await self.desk.dress(letter)
        text = head + letter.shown
        silent = letter.priority is not Priority.CRITICAL
        forms = [(_cut(text, letter.html), buttons, letter.html)]
        if letter.html:
            forms.append((_cut(plain(text), False), buttons, False))
        if buttons and bare:
            note = "\n" + t(NO_BUTTONS)
            forms.append((_cut(plain(head + letter.text, letter.html), False, TG_MESSAGE_LIMIT - _units(note)) + note,
                          None, False))
        answer = Answer(Got.REFUSED)
        if photo is not None and _units(plain(text, letter.html, links=False)) <= TG_CAPTION_LIMIT:
            answer = await self._call(lambda: self.transport.photo(
                photo, text, buttons=buttons, html=letter.html, silent=silent))
        if answer.got in (Got.REFUSED, Got.GONE):       # GONE to a picture: the chat may take text all the same
            for form, keys, html in forms:
                answer = await self._call(lambda form=form, keys=keys, html=html: self.transport.text(
                    form, buttons=keys, html=html, silent=silent, preview=letter.preview))
                if answer.got is not Got.REFUSED:
                    break
                logger.error("Telegram refused a form of a message: %s", answer.why)
        self.desk.answered(answer)
        if answer.got is not Got.DELIVERED:
            logger.warning("Not delivered (%s: %s): %s", answer.got.value, answer.why, self.desk.logged(letter))
        return answer

    async def _call(self, request: Callable[[], Awaitable[Answer]]) -> Answer:
        """One request; a short flood-control wait is sat out once a minute."""
        answer = await request()
        if answer.got is Got.LATER and answer.wait is not None and answer.wait <= RETRY_AFTER_MAX \
                and self._monotonic() >= self._no_wait_until:
            self._no_wait_until = self._monotonic() + FLOOD_WAIT_EVERY
            logger.warning("Telegram flood control: waiting %s s", answer.wait)
            await self._sleep(answer.wait)
            answer = await request()
        return answer

    async def _delivered(self, letter: Letter, answer: Answer) -> None:
        if letter.opens and answer.message_id:
            await self._remember(letter.opens, {"id": answer.message_id, "text": letter.shown, "html": letter.html,
                                                 "at": _instant(letter.at or self._now())})
        if self.noise and letter.counted:
            try:
                await self.noise.said(answer.message_id, letter.kinds, letter.asking)
            except StoreRefused as e:       # a count is no reason to lose anything
                logger.warning("Could not count a message: %s", e)

    async def _refused(self, letter: Letter) -> None:
        """Dropped for good: the owner hears what it was about, at most once a
        day, with the number of those dropped since the last notice."""
        logger.error("Telegram will never take this message — dropped: %s", self.desk.logged(letter))
        if letter.extra.get(SERVICE):
            return
        today = f"{self._now():%Y-%m-%d}"
        try:
            async with self._counters:
                known = json.loads(await self.store.get(REFUSED_KEY) or "{}")
                told = today in (known.get("day"), self._refusal_told)
                before = known.get("n", 0) + self._unsaid.get(REFUSED_KEY, 0)
                await self.store.set(REFUSED_KEY, json.dumps(
                    {"day": today, "n": before + 1 if told else 0}))
                self._unsaid.pop(REFUSED_KEY, None)
        except StoreRefused as e:
            self.desk.store_failed(e)
            told, before = self._refusal_told == today, self._unsaid.get(REFUSED_KEY, 0)
            self._unsaid[REFUSED_KEY] = before + 1 if told else 0
        self._refusal_told = today
        if not told:
            text = t(REFUSED).format(headline=headline(letter)[:100])
            text = f"{text} {t(REFUSED_BEFORE).format(n=before)}" if before else text
            if not await self._say(text):
                await self._keep(self._service(text))

    def _service(self, text: str) -> Letter:
        return Letter(text, html=False, counts=False, at=self._now(), extra={SERVICE: True})

    async def _say(self, text: str) -> bool:
        """A note about the delivery itself: plain, silent, not counted, and
        not a reason for another note. True once it is taken care of."""
        note = self._service(text)
        if await self._waits(note):
            return True
        answer = await self._post(note)
        if answer.got is Got.MAYBE:
            await self._keep(replace(note, maybe=self._now()))
        return answer.got not in (Got.LATER, Got.GONE)

    # ── the end of a trouble is written into the message about it ──

    async def _remember(self, key: str, message: dict) -> None:
        """One that comes late does not take the place of a newer one."""
        try:
            async with self._openings:
                known = json.loads(await self.store.get(OPENED_KEY + key) or "{}")
                if known.get("at", "") <= message["at"]:
                    await self.store.set(OPENED_KEY + key, json.dumps(message, ensure_ascii=False))
        except StoreRefused as e:
            logger.warning("Could not remember the message about %s: %s", key, e)

    async def _forget_opening(self, key: str, at: datetime) -> str | None:
        """The message under this key is not to be written into any more; what
        was known of it. While an older one still waits for Telegram, the time
        stays: coming late, that one must not be taken for the latest."""
        try:
            async with self._openings:
                known = await self.store.get(OPENED_KEY + key)
                if any(x.opens == key for x in (*self._memory, *await self.store.outbox_peek())):
                    await self.store.set(OPENED_KEY + key, json.dumps({"id": None, "text": "", "at": _instant(at)}))
                elif known:
                    await self.store.set(OPENED_KEY + key, None)
                return known
        except StoreRefused as e:
            logger.warning("Could not settle the message about %s: %s", key, e)
            return None

    async def _written(self, key: str, letter: Letter, loud: bool) -> bool:
        was = json.loads(await self._forget_opening(key, letter.at or self._now()) or "{}")
        if loud or not was.get("id"):
            return False
        html = letter.html or was.get("html", True)
        now, before = (text if is_html or not html else esc(text) for text, is_html in (
            (letter.text, letter.html), (was["text"], was.get("html", True))))
        return await self.edit(was["id"], replace(letter, text=f"{now}\n\n{t(WAS)}\n{before}", html=html,
                                                  short=None, more=None))

    # ── the queues ──

    async def _queue(self, letter: Letter) -> bool:
        """False when the store refused it: the caller delivers now, silently —
        late beats lost, and now beats never."""
        if not self.desk.store_ok():
            return False
        try:
            dropped = await self.store.quiet_add(letter)
        except StoreRefused as e:
            self.desk.store_failed(e)
            return False
        logger.info("Queued until the silence ends: %s", self.desk.logged(letter))
        await self._bump(QUIET_DROPPED, dropped)
        return True

    async def _keep(self, letter: Letter) -> None:
        """Into the outbox; into memory while the store refuses writes."""
        letter = replace(letter, at=letter.at or self._now())
        if self.desk.store_ok():
            try:
                dropped = await self.store.outbox_add(letter)
            except StoreRefused as e:
                self.desk.store_failed(e)
            else:
                await self._bump(OUTBOX_DROPPED, dropped)
                return
        self._memory.append(letter)
        for old in surplus(self._memory, OUTBOX_MAX):
            logger.error("The outbox in memory is full — dropped: %s", self.desk.logged(old))
            self._forget(old)
            self._unsaid[OUTBOX_DROPPED] = self._unsaid.get(OUTBOX_DROPPED, 0) + 1

    def _forget(self, letter: Letter) -> None:
        self._memory = [x for x in self._memory if x is not letter]

    async def _store_memory(self) -> None:
        """Telegram is still away, and the store may take writes again: what waits in memory only
        would not outlive a restart."""
        for letter in self._memory:
            if not self.desk.store_ok():
                return
            dropped = await self.store.outbox_add(letter)
            self._forget(letter)
            await self._bump(OUTBOX_DROPPED, dropped)

    async def _bump(self, key: str, n: int = 0) -> None:
        """n more were dropped, and those the database did not take before."""
        n += self._unsaid.pop(key, 0)
        if n:
            logger.warning("A queue is full: %d message(s) dropped (%s)", n, key)
        elif key not in self._told:
            return
        try:
            async with self._counters:
                await self._set_count(key, await self._count(key) + n)
        except StoreRefused as e:
            self._unsaid[key] = self._unsaid.get(key, 0) + n
            self.desk.store_failed(e)

    async def _count(self, key: str) -> int:
        raw = await self.store.get(key) or ""
        return max(0, (int(raw) if raw.isdigit() else 0) - self._told.get(key, 0))

    async def _set_count(self, key: str, n: int) -> None:
        await self.store.set(key, str(n) if n > 0 else None)
        self._told.pop(key, None)

    async def _less(self, key: str, n: int) -> None:
        """n of the dropped were said; those dropped meanwhile stay."""
        async with self._counters:
            self._told[key] = self._told.get(key, 0) + n       # before the write: a refused one must not repeat it
            await self._set_count(key, await self._count(key))

    async def flush_outbox(self) -> None:
        """Every minute: what Telegram did not take, oldest first, about one a
        second. Stops at the first failure — Telegram is still away."""
        if not self.desk.ready() or "outbox" in self._flushing:
            return
        self._flushing.add("outbox")
        try:
            await self._flush_outbox()
        except StoreRefused as e:
            self.desk.store_failed(e)
        finally:
            self._flushing.discard("outbox")

    async def _flush_outbox(self) -> None:
        while self._memory:
            letter = self._memory[0]
            left = await self._retry(letter)
            if left is not None:
                self._memory = [left if x is letter else x for x in self._memory]
                await self._store_memory()
                return
            self._forget(letter)
            await self._sleep(FLUSH_PACE)
        # By time: what moved here from the memory stands behind what came after it.
        waiting = sorted(await self.store.outbox_peek(), key=lambda x: x.at.timestamp() if x.at else 0)
        self._outbox_done &= {letter.id for letter in waiting}
        first = True
        for letter in waiting:
            letter = replace(letter, maybe=self._maybe.get(letter.id, letter.maybe))
            if letter.id not in self._outbox_done:
                if not first:
                    await self._sleep(FLUSH_PACE)
                first = False
                left = await self._retry(letter)
                if left is not None:
                    if left is not letter:
                        self._maybe[letter.id] = left.maybe
                        await self.store.outbox_mark(left)
                        del self._maybe[letter.id]
                    return
                self._outbox_done.add(letter.id)       # before the delete: a refused one must not repeat it
            await self.store.outbox_delete(letter.id)
            self._outbox_done.discard(letter.id)
            self._maybe.pop(letter.id, None)
        await self._bump(OUTBOX_DROPPED)
        lost = await self._count(OUTBOX_DROPPED)
        if lost and await self._say(t(OVERFLOW).format(n=lost)):
            await self._less(OUTBOX_DROPPED, lost)

    async def _retry(self, letter: Letter) -> Letter | None:
        """None: done with. Else the letter as it waits on. A letter that does
        not ring and meets quiet hours joins the quiet queue."""
        if await self._waits(letter):
            return None
        answer = await self._post(letter, late=True)
        if answer.got is Got.DELIVERED:
            await self._delivered(letter, answer)
        elif answer.got is Got.REFUSED:
            await self._refused(letter)
        elif answer.got is Got.MAYBE:
            return replace(letter, maybe=self._now())
        else:
            return letter
        return None

    async def flush_queue(self) -> int:
        """When the silence is over: the quiet queue as one digest of headlines,
        then the letters that come apart. How many letters were delivered. A
        row leaves the queue only once its page is in the chat; a second call
        while one runs does nothing."""
        if not self.desk.ready() or not self.desk.store_ok() or "quiet" in self._flushing:
            return 0
        self._flushing.add("quiet")
        try:
            return await self._flush_queue()
        except StoreRefused as e:
            self.desk.store_failed(e)
            return 0
        finally:
            self._flushing.discard("quiet")

    async def _flush_queue(self) -> int:
        waiting = await self.store.quiet_peek()
        done = [x for x in waiting if x.id in self._quiet_done]
        if done:
            await self._finish(done, {x.id for x in done})
        held = {p for p in {x.priority for x in waiting} if await self.desk.holds(p)}
        waiting = [x for x in waiting if x.id not in {y.id for y in done} and x.priority not in held]
        if not waiting:
            return 0
        lines = [(x, await self.desk.stamp(x.at) if x.at else "", self._more(x))
                 for x in waiting if not self.desk.apart(x)]
        await self._bump(QUIET_DROPPED)
        head, dropped, delivered = t(DIGEST_HEAD), await self._count(QUIET_DROPPED), 0
        if dropped:
            head += "\n" + t(DIGEST_DROPPED).format(n=dropped, max=QUIET_MAX, messages=plural(dropped, *PLURALS[0]))
        for page in pages(lines, head):
            got, n = await self._turn_in(await self._digest(page), page.letters, {x.id for _, x in page.opened})
            delivered += n
            if got is None:
                return delivered
            if dropped and got is not Got.REFUSED:      # refused: its head was not read, the next digest says it
                await self._less(QUIET_DROPPED, dropped)
            dropped = 0
        for letter in waiting:
            if self.desk.apart(letter):
                got, n = await self._turn_in(await self._whole(letter), [letter], set())
                delivered += n
                if got is None:
                    return delivered
        return delivered

    def _more(self, letter: Letter) -> bool:
        return bool(letter.buttons or letter.more or self.desk.more_behind(letter)
                    or plain(letter.text, letter.html).strip() != first_line(letter)
                    or len(first_line(letter)) > HEADLINE_MAX)

    async def _digest(self, page: Page) -> Letter:
        """A page as a letter: plain text, so that no headline breaks it."""
        numbers = [{"text": f"ℹ️ {n}", "callback_data": await self.store.shelve(x)} for n, x in page.opened]
        rows = [numbers[i:i + 4] for i in range(0, len(numbers), 4)]
        rows += _rows(await self.desk.under_digest(page.letters))
        counted = [x for x in page.letters if x.counted]
        return Letter(page.text, buttons=json.dumps({"inline_keyboard": rows}, ensure_ascii=False) if rows else None,
                      html=False, preview=False, keep=any(x.keep for x in page.letters), asks=any(x.asking for x in counted),
                      kinds=tuple(dict.fromkeys(k for x in counted for k in x.kinds)), counts=bool(counted))

    async def _turn_in(self, letter: Letter, letters: list[Letter], opened: set[int]) -> tuple[Got | None, int]:
        """One message of the digest; its rows leave the queue unless Telegram
        is away (None), and how many did. Not confirmed: the message itself
        moves to the outbox and comes again marked as a repeat."""
        page = letter.id is None
        answer = await self._post(letter, bare=not (page and opened))    # headlines with no «ℹ️ N» hide the rest
        if answer.got in (Got.LATER, Got.GONE):
            return None, 0
        if answer.got is Got.REFUSED and page:      # its letters one by one
            for n, x in enumerate(letters):
                if (await self._turn_in(await self._whole(x), [x], {x.id} & opened))[0] is None:
                    return None, n
            return answer.got, len(letters)
        self._quiet_done.update(x.id for x in letters)       # before the delete, as in the outbox
        if answer.got is Got.MAYBE:
            await self._keep(replace(letter, maybe=self._now()))
        elif answer.got is Got.REFUSED:
            await self._refused(letter)
        else:
            await self._delivered(replace(letter, opens=None), answer)
        await self._finish(letters, opened)
        return answer.got, len(letters)

    async def _finish(self, letters: list[Letter], opened: set[int]) -> None:
        await self.store.quiet_done(letters, opened)
        self._quiet_done -= {x.id for x in letters}
