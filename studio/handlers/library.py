"""Gallery, materials and export."""
from aiogram import F, Router
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.types import BufferedInputFile, CallbackQuery, FSInputFile, Message

from .. import ui
from ..app import App
from ..ui import kb
from .common import owned, project_of


async def show_image(message: Message, app: App, project_id: int, offset: int):
    total = app.db.one("SELECT COUNT(*) n FROM assets WHERE project_id=? AND kind='image'", project_id)["n"]
    if not total:
        await message.answer("Галерея пуста. Создай концепт-арт персонажа или нарисуй кадр.")
        return
    offset %= total
    a = app.db.one("SELECT * FROM assets WHERE project_id=? AND kind='image' ORDER BY id DESC LIMIT 1 OFFSET ?",
                   project_id, offset)
    nav = [("◀️", f"gal:{project_id}:{offset - 1}"), ("▶️", f"gal:{project_id}:{offset + 1}")]
    extra = [("⭐ Утвердить как дизайн", f"asset:design:{a['id']}")] if a["character_id"] else []
    markup = kb(nav, extra, [("🗑 Удалить", f"asset:del:{a['id']}")])
    path = app.asset_path(a["id"])
    caption = f"{a['label']} — {offset + 1}/{total}"
    if path:
        await message.answer_photo(FSInputFile(path), caption=caption, reply_markup=markup)
    else:
        await message.answer(caption + "\nФайл утерян (нет постоянного диска).", reply_markup=markup)


async def gallery(message: Message, state: FSMContext, app: App):
    await state.clear()
    project = await project_of(app, message, message.from_user.id)
    if project:
        await show_image(message, app, project["id"], 0)


async def materials(message: Message, state: FSMContext, app: App):
    await state.clear()
    project = await project_of(app, message, message.from_user.id)
    if not project:
        return
    counts = {r["kind"]: r["n"] for r in app.db.all(
        "SELECT kind, COUNT(*) n FROM assets WHERE project_id=? GROUP BY kind", project["id"])}
    files = app.db.all("SELECT * FROM assets WHERE project_id=? AND kind IN ('episode','video') "
                       "ORDER BY (kind='episode') DESC, id DESC LIMIT 15", project["id"])
    await message.answer(
        f"📂 {project['title']}\nКартинок: {counts.get('image', 0)}, клипов: {counts.get('video', 0)}, "
        f"реплик: {counts.get('audio', 0)}, серий: {counts.get('episode', 0)}",
        reply_markup=kb([("📄 Скачать сценарий и паспорта", f"mat:export:{project['id']}")],
                        *[[(a["label"], f"asset:send:{a['id']}")] for a in files]))


def export_text(app: App, project) -> str:
    out = [f"# {project['title']}", "## Мир", project["universe"] or "—", "## Сюжет", project["plot"] or "—",
           "## Персонажи"]
    for c in app.db.all("SELECT * FROM characters WHERE project_id=?", project["id"]):
        out += [f"### {c['name']}" + (" (утверждён)" if c["approved"] else ""), c["passport"],
                f"Visual tags: {c['tags']} | seed {c['seed']}"]
    for e in app.db.all("SELECT * FROM episodes WHERE project_id=? ORDER BY number", project["id"]):
        out += [f"## Серия {e['number']}. {e['title']}", e["synopsis"]]
        for s in app.db.all("SELECT * FROM shots WHERE episode_id=? ORDER BY number", e["id"]):
            out.append(f"{s['number']}. {s['description']} [{s['camera']}]"
                       + (f"\n   — {s['dialogue']}" if s["dialogue"] else ""))
    return "\n\n".join(out)


def register_menu(router: Router) -> None:
    router.message.register(gallery, Command("gallery"))
    router.message.register(gallery, F.text == ui.GALLERY)
    router.message.register(materials, Command("materials"))
    router.message.register(materials, F.text == ui.MATERIALS)


def build() -> Router:
    router = Router()

    @router.callback_query(F.data.startswith("gal:"))
    async def page(call: CallbackQuery, app: App):
        _, pid, offset = call.data.split(":")
        if await owned(app, call, "projects", pid):
            await show_image(call.message, app, int(pid), int(offset))

    @router.callback_query(F.data.startswith("mat:export:"))
    async def export(call: CallbackQuery, app: App):
        p = await owned(app, call, "projects", call.data.split(":")[2])
        if p:
            await call.message.answer_document(BufferedInputFile(export_text(app, p).encode(), "project.md"))

    @router.callback_query(F.data.startswith("asset:"))
    async def asset(call: CallbackQuery, app: App):
        _, what, aid = call.data.split(":")
        a = await owned(app, call, "assets", aid)
        if not a:
            return
        msg = call.message
        if what == "design" and a["character_id"]:
            values = {"design_asset": a["id"]}
            if a["seed"]:  # reuse the seed that produced the approved look
                values["seed"] = a["seed"]
            app.db.update("characters", a["character_id"], **values)
            await msg.answer("⭐ Дизайн утверждён и будет использоваться в следующих сценах.")
        elif what == "del":
            if app.db.one("SELECT 1 FROM characters WHERE design_asset=?", a["id"]):
                await msg.answer("Это утверждённый дизайн. Сначала утверди другой.")
                return
            app.db.run("UPDATE shots SET image_asset=NULL, image_approved=0 WHERE image_asset=?", a["id"])
            (app.media / a["path"]).unlink(missing_ok=True)
            app.db.run("DELETE FROM assets WHERE id=?", a["id"])
            await msg.answer("Удалено.")
        elif what == "send":
            path = app.asset_path(a["id"])
            if path:
                await msg.answer_video(FSInputFile(path), caption=a["label"])
            else:
                await msg.answer("Файл утерян (нет постоянного диска).")

    return router
