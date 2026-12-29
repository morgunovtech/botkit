"""The Transport of botkit.delivery over aiogram: what each of Telegram's
answers means for a message. The only module here that imports aiogram, and
the package does not depend on it: the bot that imports this module has it.
"""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable

import aiohttp
from aiogram import Bot
from aiogram.exceptions import (
    TelegramBadRequest,
    TelegramForbiddenError,
    TelegramMigrateToChat,
    TelegramNetworkError,
    TelegramRetryAfter,
)
from aiogram.types import BufferedInputFile, InlineKeyboardMarkup, LinkPreviewOptions

from botkit.delivery import Answer, Got

logger = logging.getLogger(__name__)

# The request left and the answer was lost on the way back: Telegram may have shown the message.
_UNCONFIRMED = (TimeoutError, aiohttp.ClientOSError, aiohttp.ServerDisconnectedError, aiohttp.ClientPayloadError)
# About the chat, not about this form of the message: nothing will be taken there now.
_CLOSED = ("chat not found", "not enough rights", "have no rights", "chat_write_forbidden", "chat was deactivated")
_NO_PREVIEW = LinkPreviewOptions(is_disabled=True)


def keyboard(raw: str | None) -> InlineKeyboardMarkup | None:
    if not raw:
        return None
    try:
        return InlineKeyboardMarkup.model_validate_json(raw)
    except ValueError:
        logger.error("A stored keyboard does not read — sending without it")
        return None


def answer_of(error: Exception) -> Answer:
    # The type and Telegram's own words only: a network error may carry the API address with the token.
    why = type(error).__name__
    match error:
        case TelegramRetryAfter():
            return Answer(Got.LATER, wait=error.retry_after, why=why)
        case TelegramForbiddenError():
            return Answer(Got.GONE, why=error.message)
        case TelegramBadRequest():
            gone = any(words in error.message.lower() for words in _CLOSED)
            return Answer(Got.GONE if gone else Got.REFUSED, why=error.message)
        case TelegramNetworkError():
            # aiogram 3.34 keeps the cause in .original and no longer chains it: it may carry the token.
            cause = getattr(error, "original", None) or error.__cause__
            return Answer(Got.MAYBE if isinstance(cause, _UNCONFIRMED)
                          and not isinstance(cause, aiohttp.ClientConnectorError) else Got.LATER, why=why)
    return Answer(Got.LATER, why=why)


class AiogramTransport:
    """bot() and chat() are read at every request: both may appear later than
    this object. moved(new_id): the group became a supergroup — the bot keeps
    the new id and returns True, and the request is made again."""

    def __init__(self, bot: Callable[[], Bot], chat: Callable[[], int | str],
                 moved: Callable[[int], Awaitable[bool]] | None = None) -> None:
        self._bot, self._chat, self._moved = bot, chat, moved

    async def _ask(self, method: str, **values) -> Answer:
        try:
            try:
                sent = await getattr(self._bot(), method)(chat_id=self._chat(), **values)
            except TelegramMigrateToChat as e:
                if self._moved is None or not await self._moved(e.migrate_to_chat_id):
                    raise
                sent = await getattr(self._bot(), method)(chat_id=self._chat(), **values)
        except Exception as e:
            return answer_of(e)
        return Answer(Got.DELIVERED, getattr(sent, "message_id", None))

    async def text(self, text: str, *, buttons: str | None, html: bool, silent: bool, preview: bool) -> Answer:
        more = {} if preview else {"link_preview_options": _NO_PREVIEW}
        return await self._ask("send_message", text=text, reply_markup=keyboard(buttons),
                               parse_mode="HTML" if html else None, disable_notification=silent, **more)

    async def photo(self, photo: bytes, caption: str, *, buttons: str | None, html: bool, silent: bool) -> Answer:
        return await self._ask("send_photo", photo=BufferedInputFile(photo, "chart.png"), caption=caption,
                               reply_markup=keyboard(buttons), parse_mode="HTML" if html else None,
                               disable_notification=silent)

    async def edit(self, message_id: int, text: str, *, buttons: str | None, html: bool) -> Answer:
        answer = await self._ask("edit_message_text", message_id=message_id, text=text,
                                 reply_markup=keyboard(buttons), parse_mode="HTML" if html else None)
        same = answer.got is Got.REFUSED and "not modified" in answer.why
        return Answer(Got.DELIVERED, message_id) if same else answer
