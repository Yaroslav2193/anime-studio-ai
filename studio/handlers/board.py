"""Storyboard: generate, review, correct and approve every shot."""
import json

from aiogram import Bot, F, Router
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, FSInputFile, Message

from .. import montage, ui
from ..app import App
from ..ui import Ask, kb, send
from .common import owned, project_of, queue


def cast_ids(app: App, project_id: int, names: list[str]) -> str:
    wanted = {n.strip().lower() for n in names}
    rows = app.db.all("SELECT id, name FROM characters WHERE project_id=?", project_id)
    return json.dumps([r["id"] for r in rows if r["name"].lower() in wanted])


def shot_view(app: App, s) -> tuple[str, object]:
    names = [c["name"] for i in json.loads(s["characters"]) if (c := app.db.get("characters", i))]
    status = [("✅" if s["approved"] else "⬜") + " текст", ("✅" if s["image_approved"] else "⬜") + " кадр",
              ("✅" if s["video_asset"] else "⬜") + " видео", ("✅" if s["audio_asset"] else "⬜") + " голос"]
    text = (f"🎞 Кадр {s['number']}\n{s['description']}\nКамера: {s['camera'] or '—'}\n"
            f"Реплика: {s['dialogue'] or '—'}\nПерсонажи: {', '.join(names) or '—'}\n{' · '.join(status)}")
    sid = s["id"]
    prev_next = []
    for label, op, order in (("◀️", "<", "DESC"), ("▶️", ">", "ASC")):
        row = app.db.one(f"SELECT id FROM shots WHERE episode_id=? AND number{op}? ORDER BY number {order}",
                         s["episode_id"], s["number"])
        if row:
            prev_next.append((label, f"shot:view:{row['id']}"))
    return text, kb(
        [] if s["approved"] else [("✅ Утвердить текст", f"shot:ok:{sid}")],
        [("✏️ Исправить", f"shot:fix:{sid}"), ("🖼 Нарисовать", f"shot:draw:{sid}")],
        [("🎥 Видео", f"shot:video:{sid}"), ("📤 Своё видео", f"shot:upload:{sid}")],
        [("🎙 Озвучить", f"shot:voice:{sid}")], prev_next)


async def choose_episode(message: Message, state: FSMContext, app: App, prefix: str, title: str):
    await state.clear()
    project = await project_of(app, message, message.from_user.id)
    if not project:
        return
    rows = app.db.all("SELECT * FROM episodes WHERE project_id=? ORDER BY number", project["id"])
    if not rows:
        await message.answer(f"Сначала разбей историю на серии в «{ui.SCRIPT}».")
        return
    await message.answer(title, reply_markup=kb(*[[(f"{e['number']}. {e['title']}", f"{prefix}:{e['id']}")]
                                                  for e in rows]))


async def board(message: Message, state: FSMContext, app: App):
    await choose_episode(message, state, app, "board:open", "Раскадровка какой серии?")


def register_menu(router: Router) -> None:
    router.message.register(board, Command("storyboard"))
    router.message.register(board, F.text == ui.BOARD)


def build() -> Router:
    router = Router()

    @router.callback_query(F.data.startswith("board:"))
    async def board_action(call: CallbackQuery, state: FSMContext, app: App):
        _, what, eid = call.data.split(":")
        episode = await owned(app, call, "episodes", eid)
        if not episode:
            return
        first = app.db.one("SELECT * FROM shots WHERE episode_id=? ORDER BY number", episode["id"])
        if what == "open" and first:
            await send(call.message, *shot_view(app, first))
            await call.message.answer("Переделать всю раскадровку?", reply_markup=kb(
                [("♻️ Сделать заново", f"board:redo:{episode['id']}")]))
        else:
            await state.set_state(Ask.board_wishes)
            await state.set_data({"episode_id": episode["id"]})
            warn = "Старые кадры серии будут заменены. /cancel — отмена.\n" if first else ""
            await call.message.answer(warn + "Что важно в этой серии? (или «на твой вкус»)")

    @router.message(Ask.board_wishes, F.text)
    async def board_wishes(message: Message, state: FSMContext, app: App):
        eid = (await state.get_data())["episode_id"]
        await state.clear()
        episode = app.db.owned("episodes", eid, message.from_user.id)
        if not episode:
            return
        project = app.db.get("projects", episode["project_id"])
        await message.answer("Рисую раскадровку словами…")
        shots = await app.director.storyboard(project, episode, message.text)
        app.db.run("DELETE FROM shots WHERE episode_id=?", episode["id"])
        for i, shot in enumerate(shots, 1):
            names = shot.pop("names")
            app.db.insert("shots", episode_id=episode["id"], number=i,
                          characters=cast_ids(app, project["id"], names), **shot)
        first = app.db.one("SELECT * FROM shots WHERE episode_id=? ORDER BY number", episode["id"])
        await message.answer(f"Готово кадров: {len(shots)}. Проверь и утверди каждый.")
        await send(message, *shot_view(app, first))

    @router.message(Ask.shot_fix, F.text)
    async def shot_fix(message: Message, state: FSMContext, app: App):
        sid = (await state.get_data())["shot_id"]
        await state.clear()
        s = app.db.owned("shots", sid, message.from_user.id)
        if not s:
            return
        project = app.db.get("projects", app.db.get("episodes", s["episode_id"])["project_id"])
        new = await app.director.fix_shot(project, s, message.text)
        names = new.pop("names")
        app.db.update("shots", s["id"], **new, characters=cast_ids(app, project["id"], names) if names
                      else s["characters"], approved=0, image_asset=None, image_approved=0,
                      video_asset=None, audio_asset=None)
        await send(message, *shot_view(app, app.db.get("shots", s["id"])))

    @router.message(Ask.shot_video, F.video | F.document)
    async def upload(message: Message, state: FSMContext, app: App, bot: Bot):
        sid = (await state.get_data())["shot_id"]
        s = app.db.owned("shots", sid, message.from_user.id)
        media = message.video or message.document
        if not s:
            await state.clear()
            return
        if (media.file_size or 0) > 20 * 1024 * 1024:
            await message.answer("Telegram даёт ботам скачивать файлы до 20 МБ. Пришли ролик поменьше.")
            return
        path = app.new_path(".mp4")
        await bot.download(media, destination=path)
        try:
            await montage.duration(path)
        except montage.MontageError:
            path.unlink(missing_ok=True)
            await message.answer("Это не видеофайл. Пришли MP4.")
            return
        await state.clear()
        episode = app.db.get("episodes", s["episode_id"])
        asset = app.add_asset(episode["project_id"], "video", f"Серия {episode['number']}, клип {s['number']}",
                              path, shot_id=s["id"], source="пользователь")
        app.db.update("shots", s["id"], video_asset=asset)
        await send(message, *shot_view(app, app.db.get("shots", s["id"])))

    @router.callback_query(F.data.startswith("shot:"))
    async def shot_action(call: CallbackQuery, state: FSMContext, app: App, worker):
        parts = call.data.split(":")
        what, sid = parts[1], parts[2]
        s = await owned(app, call, "shots", sid)
        if not s:
            return
        msg = call.message
        pid = app.db.get("episodes", s["episode_id"])["project_id"]

        def add(kind: str, title: str, **payload):
            return queue(app, worker, call.from_user.id, msg.chat.id, pid, kind,
                         f"Кадр {s['number']}: {title}", {"shot_id": s["id"], **payload})

        if what == "view":
            path = app.asset_path(s["image_asset"])
            if path:
                await msg.answer_photo(FSInputFile(path), reply_markup=None if s["image_approved"] else kb(
                    [("✅ Утвердить кадр", f"shot:okimg:{s['id']}:{s['image_asset']}")]))
            await send(msg, *shot_view(app, s))
        elif what == "ok":
            app.db.update("shots", s["id"], approved=1)
            await send(msg, *shot_view(app, app.db.get("shots", s["id"])))
        elif what == "okimg":
            if s["image_asset"] != int(parts[3]):
                await msg.answer("Это старая версия кадра. Открой кадр и утверди текущую.")
                return
            app.db.update("shots", s["id"], image_approved=1)
            await send(msg, *shot_view(app, app.db.get("shots", s["id"])))
        elif what in ("draw", "redraw"):
            if not s["approved"]:
                await msg.answer("Сначала утверди текст кадра.")
                return
            ok = add("frame", "рисунок", redo=what == "redraw" or bool(s["image_asset"]))
            await msg.answer("🕒 Кадр в очереди." if ok else "Уже в очереди.")
        elif what == "video":
            if not s["image_approved"]:
                await msg.answer("Сначала нарисуй и утверди кадр.")
                return
            await msg.answer("🕒 Видео в очереди." if add("video", "видео") else "Уже в очереди.")
        elif what == "voice":
            if not s["dialogue"]:
                await msg.answer("В этом кадре нет реплики.")
                return
            await msg.answer("🕒 Озвучка в очереди." if add("voice", "озвучка") else "Уже в очереди.")
        elif what in ("fix", "upload"):
            await state.set_state(Ask.shot_fix if what == "fix" else Ask.shot_video)
            await state.set_data({"shot_id": s["id"]})
            await msg.answer("Что исправить в кадре?" if what == "fix" else "Пришли MP4 до 20 МБ.")

    return router
