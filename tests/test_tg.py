"""botkit.tg: every answer of Telegram, through aiogram's own errors."""

import asyncio
from types import SimpleNamespace

import aiohttp
import pytest
from aiogram import exceptions as e
from aiogram.methods import SendMessage

from botkit.delivery import Got
from botkit.tg import AiogramTransport, keyboard

METHOD = SendMessage(chat_id=1, text="a")


def network(cause):
    error = e.TelegramNetworkError(METHOD, "HTTP Client says")
    error.original = cause
    return error


class Bot:
    def __init__(self, *errors):
        self.errors, self.calls = list(errors), []

    def __getattr__(self, method):
        async def call(**values):
            self.calls.append((method, values))
            if self.errors:
                raise self.errors.pop(0)
            return SimpleNamespace(message_id=7)
        return call


def ask(bot, chat=1, moved=None, what="text"):
    transport = AiogramTransport(lambda: bot, lambda: chat, moved)
    if what == "edit":
        return asyncio.run(transport.edit(5, "a", buttons=None, html=True))
    return asyncio.run(transport.text("a", buttons=None, html=True, silent=True, preview=False))


@pytest.mark.parametrize(("error", "got"), [
    (e.TelegramRetryAfter(METHOD, "flood", 9), Got.LATER),
    (e.TelegramForbiddenError(METHOD, "bot was blocked by the user"), Got.GONE),
    (e.TelegramBadRequest(METHOD, "Bad Request: chat not found"), Got.GONE),
    (e.TelegramBadRequest(METHOD, "Bad Request: not enough rights to send text messages to the chat"), Got.GONE),
    (e.TelegramBadRequest(METHOD, "can't parse entities"), Got.REFUSED),
    (e.TelegramServerError(METHOD, "Bad Gateway"), Got.LATER),
    (e.TelegramUnauthorizedError(METHOD, "Unauthorized"), Got.LATER),
    (network(TimeoutError()), Got.MAYBE),
    (network(aiohttp.ServerDisconnectedError()), Got.MAYBE),
    (network(aiohttp.ClientOSError(54, "Connection reset by peer")), Got.MAYBE),
    (network(aiohttp.ClientConnectorError(None, OSError("refused"))), Got.LATER),
    (network(OSError("no route")), Got.LATER),
    (RuntimeError("anything"), Got.LATER),
])
def test_what_an_error_means(error, got):
    answer = ask(Bot(error))
    assert answer.got is got and answer.wait == (9 if isinstance(error, e.TelegramRetryAfter) else None)


def test_the_token_does_not_reach_the_log():
    secret = "https://api.telegram.org/bot1:SECRET/sendMessage"
    for error in (network(OSError(secret)), RuntimeError(secret)):
        assert "SECRET" not in ask(Bot(error)).why


def test_the_request():
    bot = Bot()
    assert ask(bot).message_id == 7
    method, values = bot.calls[0]
    assert method == "send_message" and values["parse_mode"] == "HTML" and values["disable_notification"]
    assert values["link_preview_options"].is_disabled


def test_the_group_became_a_supergroup():
    chat, kept = [1], []

    async def moved(new):
        kept.append(new)
        chat[0] = new
        return True
    bot = Bot(e.TelegramMigrateToChat(METHOD, "migrated", -100))
    transport = AiogramTransport(lambda: bot, lambda: chat[0], moved)
    answer = asyncio.run(transport.text("a", buttons=None, html=False, silent=True, preview=True))
    assert answer.got is Got.DELIVERED and kept == [-100] and [v["chat_id"] for _, v in bot.calls] == [1, -100]
    assert ask(Bot(e.TelegramMigrateToChat(METHOD, "migrated", -100))).got is Got.LATER


def test_an_edit_that_changes_nothing_is_done():
    assert ask(Bot(e.TelegramBadRequest(METHOD, "message is not modified")), what="edit").got is Got.DELIVERED
    assert ask(Bot(e.TelegramBadRequest(METHOD, "message to edit not found")), what="edit").got is Got.REFUSED


def test_a_keyboard_that_does_not_read_is_left_out():
    assert keyboard(None) is None and keyboard("{") is None
    stored = '{"inline_keyboard": [[{"text": "a", "callback_data": "b"}]]}'
    assert keyboard(stored).inline_keyboard[0][0].callback_data == "b"
