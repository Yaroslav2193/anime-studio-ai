from aiogram import F, Router
from aiogram.filters import Command, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message

from .. import ui
from ..app import App
from ..ui import Ask, kb, send
from .common import owned

WELCOME = ("🎌 Anime Studio AI — твоя студия 2D-аниме на бесплатных моделях.\n\n"
           "Порядок работы: проект → мир и сюжет → персонажи → серии → раскадровка → "
           "кадры → видео → озвучка → монтаж.\n"
           "Ты утверждаешь каждое решение. Обычное сообщение — разговор с ИИ-режиссёром.")


async def start(message: Message, state: FSMContext):
    await state.clear()
    await message.answer(WELCOME, reply_markup=ui.menu())


async def new_project(message: Message, state: FSMContext):
    await state.set_state(Ask.title)
    await message.answer("Как назовём аниме?")


async def list_projects(message: Message, state: FSMContext, app: App):
    await state.clear()
    rows = app.db.all("SELECT * FROM projects WHERE user_id=? ORDER BY id DESC LIMIT 30", message.from_user.id)
    if not rows:
        await message.answer(f"Проектов пока нет. Нажми «{ui.NEW}».")
        return
    current = app.db.current_project(message.from_user.id)
    await message.answer("Твои аниме:", reply_markup=kb(*[[(
        ("✅ " if current and current["id"] == p["id"] else "") + p["title"], f"proj:open:{p['id']}")]
        for p in rows]))


def register_menu(router: Router) -> None:
    router.message.register(start, CommandStart())
    router.message.register(start, Command("cancel", "help"))
    router.message.register(new_project, Command("new"))
    router.message.register(new_project, F.text == ui.NEW)
    router.message.register(list_projects, Command("projects"))
    router.message.register(list_projects, F.text == ui.PROJECTS)


def build() -> Router:
    router = Router()

    @router.message(Ask.title, F.text)
    async def title(message: Message, state: FSMContext, app: App):
        name = message.text.strip()[:100]
        project_id = app.db.insert("projects", user_id=message.from_user.id, title=name)
        app.db.set_project(message.from_user.id, project_id)
        await state.set_state(Ask.idea)
        await message.answer(f"✅ Проект «{name}» создан и выбран.\n\n"
                             "Опиши идею: жанр, героев, настроение. Я предложу варианты. (/cancel — пропустить)")

    @router.message(Ask.idea, F.text)
    async def idea(message: Message, state: FSMContext, app: App):
        await state.clear()
        project = app.db.current_project(message.from_user.id)
        if project:
            await send(message, await app.director.talk(
                project, f"Идея проекта: {message.text}\nПредложи 3 варианта концепции."), ui.menu())

    @router.callback_query(F.data.startswith("proj:"))
    async def project_action(call: CallbackQuery, app: App):
        _, action, pid = call.data.split(":")
        p = await owned(app, call, "projects", pid)
        if not p:
            return
        if action == "open":
            app.db.set_project(call.from_user.id, p["id"])
            counts = app.db.one(
                "SELECT (SELECT COUNT(*) FROM characters WHERE project_id=?) c,"
                "(SELECT COUNT(*) FROM episodes WHERE project_id=?) e", p["id"], p["id"])
            await send(call.message, f"✅ Активный проект: {p['title']}\nПерсонажей: {counts['c']}, "
                       f"серий: {counts['e']}\nМир: {'утверждён' if p['universe'] else 'нет'}, "
                       f"сюжет: {'утверждён' if p['plot'] else 'нет'}",
                       kb([("🗑 Удалить проект", f"proj:ask:{p['id']}")]))
        elif action == "ask":
            await call.message.answer(f"Удалить «{p['title']}» со всеми персонажами и файлами?",
                                      reply_markup=kb([("Да, удалить", f"proj:del:{p['id']}")]))
        elif action == "del":
            for asset in app.db.all("SELECT path FROM assets WHERE project_id=?", p["id"]):
                (app.media / asset["path"]).unlink(missing_ok=True)
            app.db.run("DELETE FROM projects WHERE id=?", p["id"])
            await call.message.answer("Проект удалён.")

    return router
