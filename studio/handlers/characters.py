from aiogram import Bot, F, Router
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, FSInputFile, Message

from .. import ui
from ..app import App
from ..ui import Ask, kb, send
from .common import owned, project_of, queue

SHEETS = {
    "concept": [("концепт-арт", "full body, standing, concept art, simple background")],
    "views": [("вид спереди", "full body, front view, facing viewer, white background"),
              ("вид сбоку", "full body, side view, profile, white background"),
              ("вид сзади", "full body, from behind, back view, white background")],
    "emotions": [(ru, f"portrait, face close-up, {en} expression") for ru, en in
                 (("радость", "happy smiling"), ("гнев", "angry"), ("грусть", "sad, teary eyes"),
                  ("удивление", "surprised"))],
    "poses": [("боевая стойка", "full body, fighting stance, dynamic pose"),
              ("бег", "full body, running, motion lines"),
              ("прыжок с ударом", "full body, jumping attack, foreshortening")],
}


def card(c) -> tuple[str, object]:
    mark = "✅ паспорт утверждён" if c["approved"] else "черновик паспорта"
    design = "дизайн утверждён" if c["design_asset"] else "дизайн не выбран"
    lock = [("🔓 Разрешить изменения", f"char:unlock:{c['id']}")] if c["approved"] else [
        ("✅ Утвердить паспорт", f"char:ok:{c['id']}"), ("✏️ Исправить", f"char:fix:{c['id']}")]
    return (f"🧑 {c['name']} — {mark}, {design}\n\n{c['passport']}", kb(
        lock,
        [("🎨 Концепт", f"char:concept:{c['id']}"), ("🔄 Виды", f"char:views:{c['id']}")],
        [("😊 Эмоции", f"char:emotions:{c['id']}"), ("🤺 Позы", f"char:poses:{c['id']}")],
        [("👘 Одежда", f"char:outfit:{c['id']}"), ("📎 Свой рисунок", f"char:ref:{c['id']}")],
        [("🖼 Показать дизайн", f"char:design:{c['id']}")]))


async def create(message: Message, state: FSMContext, app: App):
    await state.clear()
    project = await project_of(app, message, message.from_user.id)
    if not project:
        return
    rows = app.db.all("SELECT * FROM characters WHERE project_id=?", project["id"])
    await state.set_state(Ask.char_name)
    await state.update_data(project_id=project["id"])
    await message.answer("Напиши имя нового персонажа" + (" или открой готового:" if rows else "."),
                         reply_markup=kb(*[[(c["name"], f"char:open:{c['id']}")] for c in rows]) if rows else None)


def register_menu(router: Router) -> None:
    router.message.register(create, Command("character"))
    router.message.register(create, F.text == ui.CHARACTER)


def build() -> Router:
    router = Router()

    @router.message(Ask.char_name, F.text)
    async def name(message: Message, state: FSMContext):
        await state.update_data(name=message.text.strip()[:60])
        await state.set_state(Ask.char_description)
        await message.answer("Опиши внешность, одежду, характер, способности и голос.")

    @router.message(Ask.char_description, F.text)
    async def description(message: Message, state: FSMContext, app: App):
        data = await state.get_data()
        project = app.db.owned("projects", data["project_id"], message.from_user.id)
        if not project:
            await state.clear()
            return
        await message.answer("Составляю паспорт…")
        made = await app.director.character(project, data["name"], message.text)
        cid = app.db.insert("characters", project_id=project["id"], name=data["name"],
                            seed=app.director.new_seed(), **made)
        await state.clear()
        await send(message, *card(app.db.get("characters", cid)))

    @router.message(Ask.char_fix, F.text)
    async def fix(message: Message, state: FSMContext, app: App):
        c = app.db.owned("characters", (await state.get_data())["character_id"], message.from_user.id)
        await state.clear()
        if not c or c["approved"]:
            return
        project = app.db.get("projects", c["project_id"])
        made = await app.director.character(project, c["name"], message.text, c["passport"])
        app.db.update("characters", c["id"], **made)
        await send(message, *card(app.db.get("characters", c["id"])))

    @router.message(Ask.outfit, F.text)
    async def outfit(message: Message, state: FSMContext, app: App, worker):
        c = app.db.owned("characters", (await state.get_data())["character_id"], message.from_user.id)
        await state.clear()
        if not c:
            return
        english = await app.llm.chat([{"role": "user", "content":
            "Translate this outfit into short English image tags, reply with tags only: " + message.text}])
        queue(app, worker, message.from_user.id, message.chat.id, c["project_id"], "art", f"{c['name']}: одежда",
              {"character_id": c["id"], "label": f"одежда: {message.text[:60]}",
               "extra": f"full body, wearing {english[:200]}"})
        await message.answer("🕒 Поставил в очередь.")

    @router.message(Ask.reference, F.photo)
    async def reference(message: Message, state: FSMContext, app: App, bot: Bot):
        c = app.db.owned("characters", (await state.get_data())["character_id"], message.from_user.id)
        await state.clear()
        if not c:
            return
        path = app.new_path(".jpg")
        await bot.download(message.photo[-1], destination=path)
        asset = app.add_asset(c["project_id"], "image", f"{c['name']}: свой рисунок", path,
                              character_id=c["id"], source="пользователь")
        await message.answer("Рисунок сохранён в галерее.",
                             reply_markup=kb([("⭐ Утвердить как дизайн", f"asset:design:{asset}")]))

    @router.callback_query(F.data.startswith("char:"))
    async def action(call: CallbackQuery, state: FSMContext, app: App, worker):
        _, what, cid = call.data.split(":")
        c = await owned(app, call, "characters", cid)
        if not c:
            return
        msg = call.message
        if what == "open":
            await state.clear()
            await send(msg, *card(c))
        elif what in ("ok", "unlock"):
            app.db.update("characters", c["id"], approved=int(what == "ok"))
            await send(msg, *card(app.db.get("characters", c["id"])))
        elif what in ("fix", "outfit", "ref"):
            if what == "fix" and c["approved"]:
                await msg.answer("Паспорт утверждён. Сначала нажми «Разрешить изменения».")
                return
            await state.set_state({"fix": Ask.char_fix, "outfit": Ask.outfit, "ref": Ask.reference}[what])
            await state.update_data(character_id=c["id"])
            await msg.answer({"fix": "Что изменить?", "outfit": "Опиши одежду.",
                              "ref": "Пришли рисунок персонажа как фото."}[what])
        elif what == "design":
            path = app.asset_path(c["design_asset"])
            if path:
                await msg.answer_photo(FSInputFile(path), caption=f"Утверждённый дизайн: {c['name']}")
            else:
                await msg.answer("Дизайн ещё не утверждён: сделай концепт и нажми «⭐» под ним.")
        elif what in SHEETS:
            added = sum(queue(app, worker, call.from_user.id, msg.chat.id, c["project_id"], "art",
                              f"{c['name']}: {label}",
                              {"character_id": c["id"], "label": label, "extra": extra})
                        for label, extra in SHEETS[what])
            await msg.answer(f"🕒 В очереди новых картинок: {added}. Бесплатный лимит — около одной в минуту.")

    return router
