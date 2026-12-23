"""Universe, plot and episode split: propose, correct, approve."""
from aiogram import F, Router
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message

from .. import ui
from ..app import App
from ..ui import Ask, kb, send
from .common import owned, project_of

NAMES = {"universe": "Мир", "plot": "Сюжет"}


async def script(message: Message, state: FSMContext, app: App):
    await state.clear()
    project = await project_of(app, message, message.from_user.id)
    if not project:
        return
    pid = project["id"]
    text = [f"📖 {project['title']}"]
    for kind, title in NAMES.items():
        text.append(f"{title}:\n{project[kind] or 'не утверждён'}")
    for e in app.db.all("SELECT * FROM episodes WHERE project_id=? ORDER BY number", pid):
        text.append(f"Серия {e['number']}. {e['title']}\n{e['synopsis']}")
    await send(message, "\n\n".join(text), kb(
        [("🌍 Мир", f"scr:universe:{pid}"), ("🧭 Сюжет", f"scr:plot:{pid}")],
        [("🎬 Разбить на серии", f"scr:split:{pid}")]))


def register_menu(router: Router) -> None:
    router.message.register(script, Command("script"))
    router.message.register(script, F.text == ui.SCRIPT)


async def propose(message: Message, state: FSMContext, app: App, project, kind: str, wishes: str):
    previous = (await state.get_data()).get("draft", "")
    await message.answer("Пишу вариант…")
    draft = await app.director.proposal(project, kind, wishes, previous)
    await state.set_state(Ask.wishes)
    await state.set_data({"project_id": project["id"], "kind": kind, "draft": draft, "wishes": wishes})
    await send(message, draft + "\n\nНапиши правки сообщением или утверди.", kb(
        [("✅ Утвердить", f"scr:ok:{project['id']}"), ("🔁 Другой вариант", f"scr:again:{project['id']}")]))


def build() -> Router:
    router = Router()

    @router.message(Ask.wishes, F.text)
    async def wishes(message: Message, state: FSMContext, app: App):
        data = await state.get_data()
        project = app.db.owned("projects", data["project_id"], message.from_user.id)
        if project:
            await propose(message, state, app, project, data["kind"], message.text)

    @router.message(Ask.count, F.text)
    async def count(message: Message, state: FSMContext, app: App):
        if not message.text.strip().isdigit() or not 1 <= int(message.text) <= 12:
            await message.answer("Напиши число от 1 до 12.")
            return
        data = await state.get_data()
        await state.clear()
        project = app.db.owned("projects", data["project_id"], message.from_user.id)
        if not project:
            return
        await message.answer("Делю историю на серии…")
        made = await app.director.episodes(project, int(message.text))
        start = app.db.one("SELECT COALESCE(MAX(number),0) n FROM episodes WHERE project_id=?", project["id"])["n"]
        for i, e in enumerate(made, start + 1):
            app.db.insert("episodes", project_id=project["id"], number=i, **e)
        await send(message, "\n\n".join(f"Серия {i}. {e['title']}\n{e['synopsis']}"
                                        for i, e in enumerate(made, start + 1))
                   + f"\n\nСерии добавлены. Дальше — «{ui.BOARD}».", ui.menu())

    @router.callback_query(F.data.startswith("scr:"))
    async def action(call: CallbackQuery, state: FSMContext, app: App):
        _, what, pid = call.data.split(":")
        project = await owned(app, call, "projects", pid)
        if not project:
            return
        msg = call.message
        data = await state.get_data()
        if what in NAMES:
            await state.set_state(Ask.wishes)
            await state.set_data({"project_id": project["id"], "kind": what, "draft": project[what]})
            locked = " Утверждённый вариант изменится только после нового «Утвердить»." if project[what] else ""
            await msg.answer(f"{NAMES[what]}: напиши пожелания или правки.{locked}")
        elif what in ("ok", "again"):
            if not data.get("draft") or data.get("project_id") != project["id"]:
                await msg.answer("Черновик устарел, создай вариант заново.")
            elif what == "ok":
                app.db.update("projects", project["id"], **{data["kind"]: data["draft"]})
                await state.clear()
                await msg.answer(f"✅ {NAMES[data['kind']]} утверждён.")
            else:
                await state.update_data(draft="")
                await propose(msg, state, app, project, data["kind"],
                              data.get("wishes", "") + " (предложи заметно другой вариант)")
        elif what == "split":
            await state.set_state(Ask.count)
            await state.set_data({"project_id": project["id"]})
            await msg.answer("Сколько новых серий сделать? (1–12)")

    return router
