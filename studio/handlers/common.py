from aiogram.types import CallbackQuery, Message

from .. import ui
from ..app import App


async def project_of(app: App, message: Message, user_id: int):
    """The active project, or a hint about how to get one."""
    project = app.db.current_project(user_id)
    if not project:
        await message.answer(f"Сначала создай проект («{ui.NEW}») или выбери его в «{ui.PROJECTS}».")
    return project


async def owned(app: App, call: CallbackQuery, table: str, row_id: str | int):
    """A row referenced by a button, only if it belongs to the person pressing it."""
    row = app.db.owned(table, int(row_id), call.from_user.id)
    if not row:
        await call.answer("Объект не найден.", show_alert=True)
    else:
        await call.answer()
    return row


def queue(app: App, worker, user_id: int, chat_id: int, project_id: int, kind: str, title: str,
          payload: dict) -> bool:
    """Add a job unless an identical one is already waiting."""
    import json
    text = json.dumps(payload, ensure_ascii=False)
    if app.db.one("SELECT 1 FROM jobs WHERE user_id=? AND kind=? AND payload=? AND status IN ('queued','running')",
                  user_id, kind, text):
        return False
    app.db.enqueue(user_id, chat_id, project_id, kind, title, payload)
    worker.wake.set()
    return True
