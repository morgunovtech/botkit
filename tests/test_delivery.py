"""What becomes of a letter, with a Telegram that answers as told."""

import asyncio
import json
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta, timezone

import pytest

from botkit import delivery
from botkit.delivery import Answer, Courier, Desk, Got, Letter, State, details_tag, first_line, pages, surplus
from botkit.noise import Noise
from botkit.notify import Priority, held
from botkit.testing import FakeTelegram, MemoryStore, check_store

NOW = datetime(2026, 12, 29, 9, 30, tzinfo=UTC)
BUTTONS = json.dumps({"inline_keyboard": [[{"text": "Открыть", "callback_data": "open:1"}]]})
HOME = [{"text": "🏠 Главная", "callback_data": "home"}]


class Bot(Desk):
    def __init__(self):
        self.quiet = self.muted = False
        self.owner = True
        self.failures, self.answers = [], []

    def ready(self):
        return self.owner

    async def holds(self, priority):
        return held(priority, self.muted, self.quiet)

    async def dress(self, letter):
        rows = json.loads(letter.buttons)["inline_keyboard"] if letter.buttons else []
        more = [[{"text": "ℹ️ Подробнее", "callback_data": letter.more}]] if letter.more else []
        return json.dumps({"inline_keyboard": [*rows, *more, HOME]}, ensure_ascii=False)

    async def under_digest(self, letters):
        return json.dumps({"inline_keyboard": [[{"text": "🔕", "callback_data": "mute"}]]}, ensure_ascii=False)

    def apart(self, letter):
        return letter.extra.get("card", False)

    def store_failed(self, error):
        self.failures.append(error)

    def answered(self, answer):
        self.answers.append(answer.got)


class World:
    def __init__(self, *answers):
        self.time, self.mono, self.slept = NOW, 0.0, []
        self.store, self.bot = MemoryStore(), Bot()
        self.restart(*answers)

    def restart(self, *answers):
        """The process died: only the store is left."""
        self.tg = FakeTelegram(*answers)
        self.noise = Noise(self.store, self.today)
        self.courier = Courier(self.tg, self.store, self.bot, self.noise, sleep=self.sleep,
                               now=lambda: self.time, monotonic=lambda: self.mono)

    async def today(self):
        return self.time.date()

    async def sleep(self, seconds):
        self.slept.append(seconds)
        self.mono += seconds

    def send(self, letter, **how):
        return asyncio.run(self.courier.send(letter, **how))

    def flush(self):
        asyncio.run(self.courier.flush_outbox())
        return asyncio.run(self.courier.flush_queue())

    @property
    def chat(self):
        return [m.text for m in self.tg.chat]


def test_a_store_in_memory_is_a_store():
    asyncio.run(check_store(MemoryStore(), Letter("🟠 <b>x</b>\nтекст", buttons=BUTTONS, extra={"card": True})))


def test_delivered_rings_only_when_critical():
    w = World()
    assert w.send(Letter("🟠 a")).state is State.SENT and w.send(Letter("🔴 b", Priority.CRITICAL)).message_id == 2
    assert [m.silent for m in w.tg.chat] == [True, False]
    assert w.tg.chat[0].labels == ["🏠 Главная"]


def test_nobody_to_write_to_yet():
    w = World()
    w.bot.owner = False
    assert not w.send(Letter("a")) and w.tg.requests == [] and not asyncio.run(w.courier.direct(Letter("a")))


# ── Telegram is away ──

def test_a_bot_says_how_its_messages_are_named_in_the_log(caplog, monkeypatch):
    caplog.set_level("INFO")
    monkeypatch.setattr(Bot, "logged", lambda self, letter: "mail", raising=False)
    world = World(Got.LATER, Got.GONE)
    asyncio.run(world.courier.send(Letter("🟠 reader@example.test")))
    asyncio.run(world.courier.send(Letter("🟠 reader@example.test")))
    world.bot.quiet = True
    asyncio.run(world.courier.send(Letter("🟠 reader@example.test")))
    assert "example.test" not in caplog.text and caplog.text.count("mail") >= 3


def test_kept_then_delivered_late_after_a_restart():
    w = World(Got.LATER)
    result = w.send(Letter("🔴 <b>сайт лёг</b>", Priority.CRITICAL, buttons=BUTTONS))
    assert result and result.state is State.KEPT and w.chat == []
    w.restart(Got.LATER)
    w.flush()
    assert w.chat == [] and len(w.store.outbox) == 1
    w.flush()
    assert w.chat == ["⏳ Задержалось с 09:30, отправляю сейчас:\n\n🔴 <b>сайт лёг</b>"]
    assert w.tg.chat[0].silent is False and w.tg.chat[0].labels == ["Открыть", "🏠 Главная"]
    w.flush()
    assert len(w.chat) == 1 and w.store.outbox == []


def test_not_confirmed_comes_again_and_says_so():
    w = World(Got.MAYBE)
    assert w.send(Letter("a")).state is State.KEPT
    w.time += timedelta(minutes=1)
    w.flush()
    assert w.chat[1].startswith("⚠️ Если это сообщение уже было — это повтор: в 09:30")


def test_a_retry_that_is_not_confirmed_gains_the_note():
    w = World(Got.LATER, Got.MAYBE)
    w.send(Letter("a"))
    w.flush()
    w.flush()
    assert w.chat[0].startswith("⏳") and w.chat[1].startswith("⚠️ Если это сообщение уже было")


def test_the_outbox_goes_oldest_first_and_stops_at_the_first_failure():
    w = World(*[Got.LATER] * 3)
    for text in "abc":
        w.send(Letter(text))
    w.tg.answers = [Answer(Got.DELIVERED), Answer(Got.LATER)]
    w.flush()
    assert [m.text[-1] for m in w.tg.requests[3:]] == ["a", "b"] and [x.text for x in w.store.outbox] == ["b", "c"]
    assert w.slept == [delivery.FLUSH_PACE]


def test_a_late_silent_letter_meets_quiet_hours():
    w = World(Got.LATER, Got.LATER)
    w.send(Letter("🟠 a"))
    w.send(Letter("🔴 b", Priority.CRITICAL))
    w.bot.quiet = True
    w.flush()
    assert [x.text for x in w.store.quiet] == ["🟠 a"] and len(w.chat) == 1 and w.chat[0].endswith("🔴 b")


def test_a_short_flood_wait_is_sat_out_once_a_minute():
    flood = Answer(Got.LATER, wait=5)
    w = World(flood, Got.DELIVERED, flood)
    assert w.send(Letter("a")).state is State.SENT and w.slept == [5]
    assert w.send(Letter("b")).state is State.KEPT and w.slept == [5]
    w = World(Answer(Got.LATER, wait=31))
    assert w.send(Letter("a")).state is State.KEPT and w.slept == []


def test_the_chat_is_gone():
    w = World(Got.GONE)
    assert w.send(Letter("a")).state is State.GONE and not w.store.outbox
    w = World(Got.LATER, Got.GONE)
    w.send(Letter("a"))
    w.flush()
    assert len(w.store.outbox) == 1, "the owner may unblock the bot"


# ── Telegram refuses the form ──

def test_simpler_forms():
    w = World(Got.REFUSED, Got.REFUSED)
    result = w.send(Letter('🔴 <b>a &amp; b</b> <a href="https://x.y">сайт</a>', Priority.CRITICAL, buttons=BUTTONS))
    assert result.state is State.SENT
    first, second, third = w.tg.requests
    assert first.html and not second.html and second.text == "🔴 a & b сайт (https://x.y)" and second.buttons
    assert third.buttons is None and third.text == second.text + "\n" + delivery.NO_BUTTONS
    assert w.bot.answers == [Got.DELIVERED]


def test_refused_for_good_is_said_once_a_day_with_a_number():
    w = World(*[Got.REFUSED] * 3)
    result = w.send(Letter("🟠 первое"))
    assert result.state is State.REFUSED and result, "sent again it would be refused again"
    assert len(w.chat) == 1 and "«🟠 первое»" in w.chat[0]
    for _ in range(2):
        w.tg.answers = [Answer(Got.REFUSED)] * 3
        w.send(Letter("🟠 ещё"))
    assert len(w.chat) == 1
    w.time += timedelta(days=1)
    w.tg.answers = [Answer(Got.REFUSED)] * 3
    w.send(Letter("🟠 завтра"))
    assert len(w.chat) == 2 and w.chat[1].endswith("До него так же пропали: 2.")


def test_a_refused_notice_does_not_breed_notices():
    w = World(*[Got.REFUSED] * 9)
    assert w.send(Letter("a")).state is State.REFUSED
    assert len(w.tg.requests) == 5 and w.chat == []


def test_nor_does_one_that_waited():
    w = World(*[Got.REFUSED] * 3, Got.LATER)
    w.send(Letter("a"))
    w.time += timedelta(days=1)
    w.tg.answers = [Answer(Got.REFUSED)] * 3
    w.flush()
    assert w.chat == [] and w.store.outbox == []


def test_a_notice_telegram_did_not_take_waits_too():
    w = World(Got.REFUSED, Got.REFUSED, Got.REFUSED, Got.LATER)
    w.send(Letter("a"))
    assert w.chat == []
    w.flush()
    assert len(w.chat) == 1 and "«a»" in w.chat[0]


def test_a_notice_not_confirmed_comes_again_as_a_repeat():
    w = World(Got.REFUSED, Got.REFUSED, Got.REFUSED, Got.MAYBE)
    w.send(Letter("a"))
    w.flush()
    assert len(w.chat) == 2 and w.chat[1].startswith("⚠️ Если это сообщение уже было")
    w = World()
    w.store.values[delivery.OUTBOX_DROPPED] = "3"
    w.tg.answers = [Answer(Got.MAYBE)]
    w.flush()
    w.flush()
    assert len(w.chat) == 2 and w.chat[1].startswith("⚠️ Если это сообщение уже было")


def test_a_note_does_not_cut_the_end_of_a_long_text():
    for html in (True, False):
        w = World(Got.LATER)
        w.send(Letter("я" * (delivery.SAFE_LIMIT - 5) + "конец", html=html))
        w.flush()
        assert w.chat[0].startswith("⏳") and w.chat[0].endswith("конец")
    w = World()
    w.send(Letter("🔴" * 3000, html=False))
    assert 3990 <= units(w.chat[0]) <= 4096, "an emoji counts as two, and no more than needed is cut"
    w.send(Letter("<b>важное</b> " + "🔴" * 5000))
    assert 3900 <= units(w.chat[1]) <= 4096 and w.chat[1].startswith("<b>важное</b> 🔴🔴")


def test_what_fits_telegram_is_not_cut():
    w = World()
    text = "🔴" * 40 + "я" * 3935 + "конец"             # 3980 characters, 4020 of Telegram's units
    w.send(Letter(text, html=False))
    assert w.chat == [text]
    night(w, Letter("🟠 a\n" + "🔴" * 2045 + "z", html=False))
    w.flush()
    assert asyncio.run(w.courier.open(w.store.shown[1])) and w.chat[-1].endswith("🔴z"), "no room: without the time"


def units(text: str) -> int:
    return len(text.encode("utf-16-le")) // 2


def test_a_digest_of_many_emoji_loses_no_line():
    w = World()
    w.bot.quiet = True
    for n in range(190):
        w.send(Letter(f"🟠 {n:03} 🟠🟠🟠 короткое", html=False))
    w.bot.quiet = False
    w.tg.answers = [Answer(Got.MAYBE)]
    w.flush()
    w.flush()
    assert all(units(text) <= 4096 for text in w.chat)
    assert w.chat[-1].startswith("⚠️ Если это сообщение уже было"), "the note took no line's place"
    for messages in (w.chat[1:], w.chat[:-1]):
        assert all(f"🟠 {n:03} " in "".join(messages) for n in range(190))


def test_an_answer_to_a_press_is_not_held_and_not_counted():
    w = World(Got.LATER)
    w.bot.quiet = True
    w.send(Letter("a"), asked=True)
    w.flush()
    assert w.chat[0].startswith("⏳") and w.store.quiet == [] and asyncio.run(w.noise.lately(7)).said == 0


# ── the store refuses ──

def test_refused_while_the_store_is_away_is_counted_later():
    w = World(*[Got.REFUSED] * 3)
    w.send(Letter("a"))
    w.store.broken = True
    w.tg.answers = [Answer(Got.REFUSED)] * 6
    w.send(Letter("b"))
    w.send(Letter("c"))
    w.store.broken = False
    w.time += timedelta(days=1)
    w.tg.answers = [Answer(Got.REFUSED)] * 3
    w.send(Letter("d"))
    assert len(w.chat) == 2 and "«d»" in w.chat[1] and "До него так же пропали: 2." in w.chat[1]


def test_refused_is_said_without_the_store_too():
    w = World()
    w.store.broken = True
    for _ in range(2):
        w.tg.answers = [Answer(Got.REFUSED)] * 3
        w.send(Letter("🟠 первое"))
    assert len(w.chat) == 1 and "«🟠 первое»" in w.chat[0]


def test_what_the_memory_dropped_is_counted():
    w = World(*[Got.LATER] * (delivery.OUTBOX_MAX + 2))
    w.store.broken = True
    for n in range(delivery.OUTBOX_MAX + 2):
        w.send(Letter(str(n)))
    w.store.broken = {"set"}
    w.flush()
    assert len(w.chat) == delivery.OUTBOX_MAX
    w.store.broken = False
    w.flush()
    assert w.chat[-1] == delivery.OVERFLOW.format(n=2)


def test_a_mark_the_store_refused_is_remembered():
    w = World(Got.LATER, Got.MAYBE)
    w.send(Letter("a"))
    w.store.broken = {"outbox_mark"}
    w.flush()
    w.flush()
    assert w.chat[1].startswith("⚠️ Если это сообщение уже было") and w.store.outbox == []


def test_a_broken_store_does_not_stop_a_message():
    w = World()
    w.store.broken = True
    assert w.send(Letter("a", opens="k")).state is State.SENT
    w.bot.quiet = True
    assert w.send(Letter("b")).state is State.SENT, "late beats lost, now beats never"
    assert w.bot.failures


def test_neither_telegram_nor_the_store():
    w = World(Got.LATER)
    w.store.broken = True
    assert w.send(Letter("a")).state is State.KEPT
    w.store.broken = False
    w.flush()
    assert w.chat == ["⏳ Задержалось с 09:30, отправляю сейчас:\n\na"]
    w.flush()
    assert len(w.chat) == 1


def test_the_memory_moves_to_the_store_while_telegram_is_still_away():
    w = World(*[Got.LATER] * 3)
    w.store.broken = True
    w.send(Letter("a", keep=True))
    w.send(Letter("b"))
    w.flush()
    assert w.store.outbox == [] and len(w.courier._memory) == 2, "the store still refuses"
    w.store.broken = False
    w.tg.answers = [Answer(Got.LATER)]
    w.flush()
    assert [x.text for x in w.store.outbox] == ["a", "b"] and w.courier._memory == []
    w.restart()
    w.flush()
    w.flush()
    assert [x.split("\n\n")[-1] for x in w.chat] == ["a", "b"]


def test_what_moved_from_the_memory_keeps_its_place():
    w = World(*[Got.LATER] * 3)
    w.store.broken = True
    w.send(Letter("broke"))
    w.store.broken = False
    w.time += timedelta(seconds=20)
    w.send(Letter("works again"))
    w.flush()
    w.flush()
    assert [x.split("\n\n")[-1] for x in w.chat] == ["broke", "works again"]


def test_the_oldest_leaves_a_full_queue_wherever_it_stands():
    late, new = (Letter(x, at=NOW + timedelta(minutes=m)) for x, m in (("late", 1), ("new", 9)))
    assert delivery.surplus([new, late], 1) == [late]
    assert delivery.surplus([late, Letter("just now")], 1) == [late]


def test_memory_keeps_what_must_not_go():
    w = World(*[Got.LATER] * 60)
    w.store.broken = True
    w.send(Letter("keep", keep=True))
    for n in range(delivery.OUTBOX_MAX):
        w.send(Letter(str(n)))
    left = [x.text for x in w.courier._memory]
    assert len(left) == delivery.OUTBOX_MAX and left[:2] == ["keep", "1"]


def test_a_refused_delete_does_not_repeat_a_message():
    w = World(Got.LATER)
    w.send(Letter("a"))
    w.store.broken = {"outbox_delete"}
    w.flush()
    w.flush()
    assert len(w.chat) == 1
    w.store.broken = False
    w.flush()
    assert len(w.chat) == 1 and w.store.outbox == []
    w.bot.quiet = True
    w.send(Letter("b"))
    w.bot.quiet, w.store.broken = False, {"quiet_done"}
    w.flush()
    w.flush()
    w.store.broken = False
    w.flush()
    assert len(w.chat) == 2 and w.store.quiet == []


# ── a queue is full ──

def test_what_was_said_is_not_said_again_when_the_store_refuses_the_count():
    w = World()
    w.store.values[delivery.OUTBOX_DROPPED] = "3"
    w.store.broken = {"set"}
    w.flush()
    w.flush()
    w.store.broken = False
    w.flush()
    assert len(w.chat) == 1
    w.store.values[delivery.OUTBOX_DROPPED] = "2"
    w.flush()
    assert len(w.chat) == 2 and " 2 " in w.chat[1]


def test_what_did_not_fit_is_said_with_a_number():
    w = World(*[Got.LATER] * (delivery.OUTBOX_MAX + 3))
    for n in range(delivery.OUTBOX_MAX + 3):
        w.send(Letter(str(n)))
    w.flush()
    assert w.chat[-1] == delivery.OVERFLOW.format(n=3)
    w.flush()
    assert len(w.chat) == delivery.OUTBOX_MAX + 1
    w.bot.quiet = True
    for n in range(delivery.QUIET_MAX + 2):
        w.send(Letter(str(n)))
    w.bot.quiet = False
    w.flush()
    digest = [x for x in w.chat if x.startswith("🌙")]
    assert "ещё 2 старых сообщения не сохранил" in digest[0] and "не сохранил" not in "".join(digest[1:])
    assert delivery.QUIET_DROPPED not in w.store.values


def test_the_number_is_not_written_off_with_a_refused_page():
    w = World()
    night(w, Letter("a"), Letter("b"))
    w.store.values[delivery.QUIET_DROPPED] = "2"
    w.tg.answers = [Answer(Got.REFUSED)] * 2
    w.flush()
    assert len(w.chat) == 2 and w.store.values[delivery.QUIET_DROPPED] == "2"
    night(w, Letter("c"))
    w.flush()
    assert "ещё 2 старых сообщения" in w.chat[-1] and delivery.QUIET_DROPPED not in w.store.values


def test_a_page_with_a_kept_letter_is_kept():
    w = World()
    night(w, Letter("a"), Letter("b", keep=True))
    w.tg.answers = [Answer(Got.MAYBE)]
    w.flush()
    assert [x.keep for x in w.store.outbox] == [True]


def test_a_possible_repeat_says_so_in_the_digest():
    w = World(Got.MAYBE)
    w.send(Letter("🟠 a"))
    w.bot.quiet = True
    w.flush()
    w.bot.quiet = False
    w.flush()
    assert "🟠 a (возможно, повтор)" in w.chat[-1]


def test_surplus_order():
    letters = [Letter("k", keep=True), Letter("c", Priority.CRITICAL), Letter("1"), Letter("2")]
    assert [x.text for x in surplus(letters, 2)] == ["1", "2"] and surplus(letters, 4) == []
    assert [x.text for x in surplus(letters, 0)] == ["1", "2", "c"]


# ── the digest ──

def night(w, *letters):
    w.bot.quiet = True
    for letter in letters:
        assert w.send(letter).state is State.QUEUED
    w.bot.quiet = False


def test_the_digest_is_headlines_important_first():
    w = World()
    night(w, Letter("✅ <b>Прошло</b>"), Letter("🟠 <b>Диск &lt; 5%</b>:\nподробности"),
          Letter("🟠 Кнопка", buttons=BUTTONS, html=False), Letter("🔴 Взлом", html=False))
    assert w.flush() == 4
    assert w.chat == ["🌙 Накопилось, пока было тихо:\n\n1. 09:30 · 🔴 Взлом\n2. 09:30 · 🟠 Диск < 5%\n"
                      "3. 09:30 · 🟠 Кнопка\n4. 09:30 · ✅ Прошло\n\nℹ️ N — пункт целиком, с его кнопками."]
    assert w.tg.chat[0].labels == ["ℹ️ 2", "ℹ️ 3", "🔕", "🏠 Главная"] and not w.tg.chat[0].html
    assert w.flush() == 0 and len(w.chat) == 1
    assert asyncio.run(w.courier.open(w.store.shown[3])) is True
    assert w.chat[1] == "🕒 09:30\n🟠 Кнопка" and w.tg.chat[1].labels[0] == json.loads(BUTTONS)["inline_keyboard"][0][0]["text"]
    w.tg.answers = [Answer(Got.LATER)]
    assert asyncio.run(w.courier.open(w.store.shown[3])) is False and w.store.outbox == []


def test_a_line_opens_without_a_ring_and_a_full_length_one_without_its_time():
    w = World()
    night(w, Letter("🟠 a\n" + "x" * 4092))
    w.flush()
    assert asyncio.run(w.courier.open(w.store.shown[1])) and w.chat[1].startswith("🟠 a") and w.tg.chat[1].silent


def test_a_page_telegram_refuses_goes_letter_by_letter():
    w = World()
    night(w, Letter("🟠 a", buttons=BUTTONS), Letter("🟠 b"))
    w.tg.answers = [Answer(Got.REFUSED)] * 2
    assert w.flush() == 2 and w.store.quiet == []
    assert w.chat == ["🕒 09:30\n🟠 a", "🕒 09:30\n🟠 b"]


class NoKeyboards(FakeTelegram):
    async def text(self, text, *, buttons, **how):
        if buttons:
            self.answers.insert(0, Answer(Got.REFUSED, why="BUTTON_DATA_INVALID"))
        return await super().text(text, buttons=buttons, **how)


def test_without_buttons_the_whole_text_comes():
    w = World()
    w.courier.transport = w.tg = NoKeyboards()
    w.send(Letter("🟠 a\nсмысл", short="🟠 a"))
    assert w.chat[0].startswith("🟠 a\nсмысл\n(кнопки под сообщением")
    night(w, Letter("🟠 b\nсмысл b"), Letter("🟠 c\nсмысл c", short="🟠 c"))
    assert w.flush() == 2 and w.store.quiet == []
    assert "смысл b" in w.chat[1] and "смысл c" in w.chat[2] and len(w.chat) == 3, "not the headlines alone"


def test_a_page_delivered_in_part_says_how_many():
    w = World()
    night(w, Letter("🟠 a\nx"), Letter("🟠 b\nx"))
    w.tg.answers = [Answer(got) for got in (Got.REFUSED, Got.DELIVERED, Got.LATER)]
    assert w.flush() == 1 and [x.text for x in w.store.quiet] == ["🟠 b\nx"]


def test_a_note_why_it_was_held_is_not_the_headline():
    assert first_line(Letter("🔕 Случилось в 03:00:\n\n🔴 a.test лежит\nшаги")) == "🔴 a.test лежит"
    assert first_line(Letter("🔕 Тишина кончилась\nвсё спокойно")) == "🔕 Тишина кончилась"


def test_a_long_digest_continues():
    lines = [(Letter(f"🟠 {n}", id=n), "", n < 20) for n in range(30)]
    out = pages(lines, "H")
    assert [len(p.opened) for p in out] == [8, 8, 4] and sum(len(p.letters) for p in out) == 30
    assert out[1].text.startswith(delivery.DIGEST_MORE + "\n\n9. ") and pages([], "H") == []
    long = pages([(Letter("ж" * 500), "", True)] * 40, "H")
    assert all(len(p.text) <= delivery.SAFE_LIMIT for p in long) and "ж" * 299 + "…" in long[0].text


def test_a_failed_page_keeps_its_rows_only():
    w = World()
    night(w, *[Letter(f"🟠 {n}\nx") for n in range(10)])
    w.tg.answers = [Answer(Got.DELIVERED), Answer(Got.LATER)]
    assert w.flush() == 8 and [x.text for x in w.store.quiet] == ["🟠 8\nx", "🟠 9\nx"]
    assert w.flush() == 2 and len(w.chat) == 2


def test_an_unconfirmed_digest_comes_again_as_a_repeat():
    w = World()
    night(w, Letter("🟠 a\nx"))
    w.tg.answers = [Answer(Got.MAYBE)]
    assert w.flush() == 1 and w.store.quiet == [] and 1 in w.store.shown
    w.flush()
    assert w.chat[1].startswith("⚠️ Если это сообщение уже было") and w.chat[1].endswith(w.chat[0])
    assert w.tg.chat[1].labels[0] == "ℹ️ 1"


def test_a_card_comes_after_the_digest_whole():
    w = World()
    night(w, Letter("💬 <b>Комментарий</b>\nтекст", buttons=BUTTONS, extra={"card": True}), Letter("🟠 a"))
    assert w.flush() == 2
    assert w.chat[0].endswith("🟠 a") and w.chat[1] == "🕒 09:30\n💬 <b>Комментарий</b>\nтекст"


def test_two_flushes_at_once_make_one_digest():
    w = World()
    night(w, Letter("a"))

    async def both():
        return await asyncio.gather(w.courier.flush_queue(), w.courier.flush_queue())
    assert sorted(asyncio.run(both())) == [0, 1] and len(w.chat) == 1


def test_the_digest_waits_for_the_end_of_the_silence():
    w = World()
    night(w, Letter("a"))
    w.bot.muted = True
    assert w.flush() == 0 and w.send(Letter("b", Priority.DIGEST)).state is State.QUEUED
    assert w.send(Letter("c"), asked=True).state is State.SENT


def test_a_report_held_by_the_mute_does_not_wait_for_the_morning():
    w = World()
    w.bot.muted = True
    w.send(Letter("отчёт", Priority.DIGEST, kinds=("report",)))
    w.send(Letter("🟠 a", kinds=("disk",)))
    w.bot.muted, w.bot.quiet = False, True
    assert w.flush() == 1 and "отчёт" in w.chat[0] and [x.text for x in w.store.quiet] == ["🟠 a"]
    assert asyncio.run(w.noise.lately(7)).said == 0, "a planned report is not counted in a digest either"


# ── the short form ──

def test_short_with_the_whole_behind_a_button():
    w = World()
    w.send(Letter("🟠 a\nсмысл\nделай", short="🟠 a\nделай"))
    assert w.chat == ["🟠 a\nделай"] and w.store.details == {1: "🟠 a\nсмысл\nделай"}
    assert f"more:1:{details_tag(w.store.details[1])}" in w.tg.chat[0].buttons
    w.send(Letter("🔴 a\nсмысл", Priority.CRITICAL, short="🔴 a"))
    assert w.chat[1] == "🔴 a\nсмысл"
    w.store.broken = {"details_save"}
    w.send(Letter("🟠 b\nсмысл", short="🟠 b"))
    assert w.chat[2] == "🟠 b\nсмысл"


def test_a_retry_does_not_save_the_whole_again():
    w = World(*[Got.LATER] * 5)
    w.send(Letter("🟠 a\nсмысл", short="🟠 a"))
    for _ in range(5):
        w.flush()
    assert len(w.store.details) == 1 and w.chat[0].endswith("\n\n🟠 a") and w.tg.chat[0].labels[0] == "ℹ️ Подробнее"


# ── the end of a trouble ──

def test_the_end_is_written_into_the_message_about_the_beginning():
    w = World()
    w.send(Letter("🟠 <b>медленно</b>", opens="s:1"))
    assert w.send(Letter("✅ x < y", html=False), closes="s:1").state is State.WRITTEN
    edit = w.tg.chat[1]
    assert edit.edited == 1 and edit.text == "✅ x &lt; y\n\nБыло:\n🟠 <b>медленно</b>" and edit.html
    assert w.send(Letter("✅ ещё"), closes="s:1").state is State.SENT, "the end is written once"


def test_a_late_beginning_does_not_take_the_place_of_a_newer_one():
    w = World(Got.LATER)
    w.send(Letter("🟠 старая", opens="k"))
    w.time += timedelta(minutes=5)
    new = w.send(Letter("🟠 новая", opens="k")).message_id
    w.flush()
    assert w.send(Letter("✅ прошло"), closes="k").state is State.WRITTEN
    assert w.tg.chat[-1].edited == new and "🟠 новая" in w.chat[-1]


def test_nor_does_it_when_the_newer_one_is_not_remembered():
    w = World(Got.LATER)
    w.send(Letter("🟠 старая", opens="k"))
    w.time += timedelta(minutes=5)
    w.send(Letter("🔴 новая", Priority.CRITICAL, opens="k"))
    w.flush()
    assert w.send(Letter("✅ прошло"), closes="k").state is State.SENT
    assert w.store.values.get("alert_msg:k") is None, "nothing waits any more: nothing is kept"


def test_the_later_one_is_later_in_any_time_zone():
    w = World(Got.LATER)
    w.send(Letter("🟠 старая", opens="k", at=datetime(2026, 12, 29, 10, tzinfo=timezone(timedelta(hours=3)))))
    new = w.send(Letter("🟠 новая", opens="k", at=datetime(2026, 12, 29, 8, tzinfo=UTC))).message_id
    w.flush()
    w.send(Letter("✅ прошло"), closes="k")
    assert w.tg.chat[-1].edited == new


@pytest.mark.parametrize("how", ["loud", "queued", "edit refused", "late"])
def test_or_is_a_message(how):
    w = World()
    if how == "queued":
        night(w, Letter("🟠 a", opens="k"))
    elif how == "loud":
        w.send(Letter("🟠 старое", opens="k"))
        w.send(Letter("🔴 a", opens="k"), loud=True)
    elif how == "late":
        w.tg.answers = [Answer(Got.LATER)]
        w.send(Letter("🟠 a", opens="k"))
    else:
        w.send(Letter("🟠 a", opens="k"))
        w.tg.answers = [Answer(Got.REFUSED)]
    assert w.send(Letter("✅ b"), closes="k").state is State.SENT


def test_the_beginning_delivered_late_still_takes_its_end():
    w = World(Got.LATER)
    w.send(Letter("🟠 a", opens="k"))
    w.flush()
    assert w.send(Letter("✅ b"), closes="k").state is State.WRITTEN


# ── a picture ──

def test_a_picture_falls_back_to_its_words():
    w = World()
    w.send(Letter("итоги", Priority.DIGEST), photo=b"png")
    assert w.tg.chat[0].photo == b"png"
    w.tg.answers = [Answer(Got.REFUSED)]
    w.send(Letter("итоги", Priority.DIGEST), photo=b"png")
    assert w.tg.chat[1].photo is None and w.chat[1] == "итоги"
    w.tg.answers = [Answer(Got.GONE, why="not enough rights to send photos to the chat")]
    assert w.send(Letter("итоги", Priority.DIGEST), photo=b"png").state is State.SENT, "only pictures are closed"
    assert w.tg.chat.pop().photo is None
    w.tg.answers = [Answer(Got.LATER)]
    w.send(Letter("итоги", Priority.DIGEST), photo=b"png")
    w.flush()
    assert w.chat[2].endswith("итоги")
    w.send(Letter("ж" * 1025), photo=b"png")
    assert w.tg.chat[3].photo is None and w.chat[3] == "ж" * 1025


def test_an_address_is_not_a_part_of_the_caption():
    w = World()
    w.send(Letter(f'<a href="https://x.test/{"a" * 1100}">график</a>'), photo=b"png")
    assert w.tg.chat[0].photo == b"png"


# ── the counter ──

def test_what_counts():
    w = World(Got.LATER)
    w.send(Letter("🟠 a", kinds=("disk",)))                      # kept: not yet a message
    assert asyncio.run(w.noise.lately(7)).said == 0
    w.flush()
    w.send(Letter("отчёт", Priority.DIGEST))
    w.send(Letter("служебное", counts=False))
    night(w, Letter("🟠 a", kinds=("disk",)), Letter("b", kinds=("mail",)), Letter("c", counts=False, kinds=("z",)))
    w.flush()
    lately = asyncio.run(w.noise.lately(7))
    assert (lately.said, lately.asked, lately.reacted) == (2, 2, 0), "a digest is one message"
    asyncio.run(w.noise.reacted(len(w.chat), "mail"))
    asyncio.run(w.noise.reacted(999, "mail"))
    assert asyncio.run(w.noise.by_kind(7)) == {"disk": (2, 0), "mail": (1, 1)}
    assert asyncio.run(w.noise.lately(7)).reacted == 1


def test_the_counter_keeps_35_days_and_says_when_it_began():
    w = World()
    w.send(Letter("a"))
    assert asyncio.run(w.noise.lately(7)).since == asyncio.run(w.noise.lately(1)).since == date(2026, 12, 29)
    w.send(Letter("b", kinds=("disk", "disk")))
    assert asyncio.run(w.noise.by_kind(1)) == {"disk": (1, 0)}, "messages, not mentions"
    w.time += timedelta(days=40)
    w.send(Letter("b"))
    days = json.loads(w.store.values["noise"])["days"]
    assert list(days) == ["2027-02-07"] and asyncio.run(w.noise.lately(7)).since is None
    w.store.values["noise"] = "junk"
    assert asyncio.run(w.noise.lately(7)).said == 0


# ── what is stored ──

def test_older_rows_are_read():
    keyboard = json.loads(BUTTONS)
    old = Letter.unpack("a", BUTTONS, id=1, html=False)
    assert json.loads(old.buttons) == keyboard and not old.html and old.extra == {}
    assert Letter.unpack("a", '{"actions": ["home"]}').extra == {"actions": ["home"]}
    assert Letter.unpack("a", None, id=2) == Letter("a", id=2)
    for junk in ("", "{", "[]", "1"):
        assert Letter.unpack("a", junk) == Letter("a")
    letter = Letter("a", buttons=BUTTONS, short="b")
    assert json.loads(letter.pack())["inline_keyboard"] == keyboard["inline_keyboard"]
    assert replace(Letter.unpack("a", letter.pack()), buttons=BUTTONS) == letter


def test_a_page_moves_through_the_outbox_with_its_kinds():
    w = World()
    night(w, Letter("🟠 a\nx", kinds=("disk",)))
    w.tg.answers = [Answer(Got.MAYBE)]
    w.flush()
    w.flush()
    assert asyncio.run(w.noise.by_kind(7)) == {"disk": (1, 0)}
