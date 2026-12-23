"""Episode production: batch generation and final cut."""
from aiogram import F, Router
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message

from .. import ui
from ..app import App
from ..ui import kb
from .board import choose_episode
from .common import owned, queue


async def production(message: Message, state: FSMContext, app: App):
    await choose_episode(message, state, app, "prod:open", "Какую серию производим?")


def register_menu(router: Router) -> None:
    router.message.register(production, Command("production"))
    router.message.register(production, F.text == ui.PRODUCTION)


def build() -> Router:
    router = Router()

    @router.callback_query(F.data.startswith("prod:"))
    async def action(call: CallbackQuery, app: App, worker):
        _, what, eid = call.data.split(":")
        e = await owned(app, call, "episodes", eid)
        if not e:
            return
        msg = call.message
        shots = app.db.all("SELECT * FROM shots WHERE episode_id=? ORDER BY number", e["id"])
        if not shots:
            await msg.answer(f"Сначала сделай раскадровку в «{ui.BOARD}».")
            return
        if what == "open":
            n = len(shots)
            await msg.answer(
                f"🎥 Серия {e['number']}. {e['title']}\n"
                f"Утверждён текст: {sum(s['approved'] for s in shots)}/{n}\n"
                f"Утверждены кадры: {sum(s['image_approved'] for s in shots)}/{n}\n"
                f"Видеоклипы: {sum(bool(s['video_asset']) for s in shots)}/{n}\n"
                f"Озвучено реплик: {sum(bool(s['audio_asset']) for s in shots)}/"
                f"{sum(bool(s['dialogue']) for s in shots)}",
                reply_markup=kb([("🖼 Нарисовать кадры", f"prod:draw:{e['id']}")],
                                [("🎥 Снять видео", f"prod:video:{e['id']}")],
                                [("🎙 Озвучить", f"prod:voice:{e['id']}")],
                                [("🎬 Собрать серию", f"prod:cut:{e['id']}")]))
            return
        if what == "cut":
            missing = [str(s["number"]) for s in shots if not app.asset_path(s["video_asset"])]
            if missing:
                await msg.answer(f"Нельзя собрать серию: нет видео для кадров {', '.join(missing)}. "
                                 "Статичные картинки я за видео не выдаю.")
            else:
                queue(app, worker, call.from_user.id, msg.chat.id, e["project_id"], "assemble",
                      f"Монтаж серии {e['number']}", {"episode_id": e["id"]})
                await msg.answer("🕒 Монтаж в очереди.")
            return
        kind, title, ready = {
            "draw": ("frame", "рисунок", lambda s: s["approved"] and not s["image_asset"]),
            "video": ("video", "видео", lambda s: s["image_approved"] and not s["video_asset"]),
            "voice": ("voice", "озвучка", lambda s: s["dialogue"] and not s["audio_asset"]),
        }[what]
        added = sum(queue(app, worker, call.from_user.id, msg.chat.id, e["project_id"], kind,
                          f"Кадр {s['number']}: {title}",
                          {"shot_id": s["id"], **({"redo": False} if kind == "frame" else {})})
                    for s in shots if ready(s))
        hint = {"draw": " Рисуются только кадры с утверждённым текстом.",
                "video": " Видео делается только из утверждённых кадров; бесплатный лимит мал.",
                "voice": ""}[what]
        await msg.answer(f"🕒 Добавлено задач: {added}.{hint}")

    return router
