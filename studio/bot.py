"""Wiring: access control, error handling, dispatcher."""
import logging

from aiogram import BaseMiddleware, Dispatcher
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.types import ErrorEvent

from .app import App
from .handlers import build_router
from .llm import LLMError

log = logging.getLogger(__name__)


class Access(BaseMiddleware):
    """Private chats only; optionally only the listed Telegram users."""

    def __init__(self, allowed: frozenset[int]):
        self.allowed = allowed

    async def __call__(self, handler, event, data):
        user = data.get("event_from_user")
        chat = data.get("event_chat")
        if not user or (chat and chat.type != "private"):
            return None
        if self.allowed and user.id not in self.allowed:
            if event.message:
                await event.message.answer(f"Это личная студия. Твой Telegram ID: {user.id}")
            return None
        return await handler(event, data)


async def on_error(event: ErrorEvent):
    error = event.exception
    if isinstance(error, LLMError):
        text = f"⚠️ {error}\nНажми кнопку меню и попробуй ещё раз."
    else:
        log.error("Handler failed", exc_info=error)
        text = "⚠️ Что-то пошло не так. Попробуй ещё раз или нажми /start."
    update = event.update
    message = update.message or (update.callback_query and update.callback_query.message)
    if message:
        await message.answer(text)


def build_dispatcher(app: App, worker) -> Dispatcher:
    dp = Dispatcher(storage=MemoryStorage(), app=app, worker=worker)
    dp.update.outer_middleware(Access(app.cfg.allowed_users))
    dp.errors.register(on_error)
    dp.include_router(build_router())
    return dp
