"""Settings, queue, provider health, free chat and fallbacks."""
import asyncio

import aiohttp
from aiogram import F, Router
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message

from .. import montage, ui
from ..app import App
from ..images import HORDE
from ..ui import kb, send
from .common import project_of

LIMITS = ("Ограничения бесплатных тарифов:\n"
          "• Текст без ключа: один ответ в 45 секунд.\n"
          "• Картинки (Pollinations): 1 в ~45 секунд, возможен водяной знак.\n"
          "• AI Horde: запасной вариант, очередь без ключа бывает долгой.\n"
          "• Видео (Hugging Face): несколько коротких клипов в день.\n"
          "• Внешние сервисы видят тексты запросов и картинки. Не отправляй личное.")


async def ping(url: str) -> bool:
    try:
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=15)) as http, http.get(url) as r:
            return r.status < 400
    except (aiohttp.ClientError, asyncio.TimeoutError):
        return False


async def health(app: App) -> str:
    cfg = app.cfg
    checks = {
        "Текст (без ключа, Pollinations)": ping("https://text.pollinations.ai/models"),
        "Картинки (Pollinations)": ping("https://image.pollinations.ai/models"),
        "Картинки (AI Horde)": ping(f"{HORDE}/status/heartbeat"),
        "Видео (Hugging Face Space)": ping(f"https://huggingface.co/api/spaces/{cfg.video_space}/runtime"),
    }
    if cfg.comfyui_url:
        checks["ComfyUI"] = ping(f"{cfg.comfyui_url}/system_stats")
    results = await asyncio.gather(*checks.values())
    lines = [f"{'🟢' if ok else '🔴'} {name}" for name, ok in zip(checks, results)]
    try:
        montage.ffmpeg()
        lines.append("🟢 FFmpeg")
    except montage.MontageError:
        lines.append("🔴 FFmpeg не установлен")
    lines.append("🟢 Голос Piper установлен" if app.tts.model.exists() else "🟡 Голос Piper скачается при озвучке")
    models = [m for _, _, m in app.llm.endpoints()]
    lines.append("Текстовые модели по порядку: " + ", ".join(models))
    lines.append("Ключ HF_TOKEN: " + ("задан" if cfg.hf_token else "не задан (лимит видео меньше)"))
    return "\n".join(lines)


async def settings(message: Message, state: FSMContext, app: App):
    await state.clear()
    jobs = app.db.one("SELECT COALESCE(SUM(status='queued'),0) q, COALESCE(SUM(status='running'),0) r "
                      "FROM jobs WHERE user_id=?", message.from_user.id)
    disk = "" if app.cfg.data_dir.is_absolute() else \
        "\n\n⚠️ Постоянный диск не подключён: на Railway проекты пропадут при новом деплое."
    await message.answer(f"⚙️ Настройки\nОчередь: ждут {jobs['q']}, выполняется {jobs['r']}\n\n{LIMITS}{disk}",
                         reply_markup=kb([("🔍 Проверить сервисы", "sys:health")],
                                         [("📋 Очередь", "sys:queue"), ("✖️ Очистить очередь", "sys:clear")]))


def register_menu(router: Router) -> None:
    router.message.register(settings, Command("settings"))
    router.message.register(settings, F.text == ui.SETTINGS)


def build() -> Router:
    router = Router()

    @router.callback_query(F.data.startswith("sys:"))
    async def system(call: CallbackQuery, app: App):
        await call.answer()
        what = call.data.split(":")[1]
        uid = call.from_user.id
        if what == "health":
            await call.message.answer(await health(app))
        elif what == "clear":
            app.db.run("UPDATE jobs SET status='cancelled' WHERE user_id=? AND status='queued'", uid)
            await call.message.answer("Ожидающие задачи отменены.")
        else:
            rows = app.db.all("SELECT * FROM jobs WHERE user_id=? ORDER BY id DESC LIMIT 15", uid)
            marks = {"queued": "🕒", "running": "⚙️", "done": "✅", "failed": "⚠️", "cancelled": "✖️"}
            await send(call.message, "\n".join(f"{marks[j['status']]} {j['title']}" for j in rows) or "Очередь пуста.")

    @router.callback_query(F.data.startswith("job:retry:"))
    async def retry(call: CallbackQuery, app: App, worker):
        job = app.db.one("SELECT * FROM jobs WHERE id=? AND user_id=? AND status='failed'",
                         int(call.data.split(":")[2]), call.from_user.id)
        if job:
            app.db.update("jobs", job["id"], status="queued", error="")
            worker.wake.set()
        await call.answer("Снова в очереди" if job else "Эта задача уже не в ошибке")

    @router.callback_query()
    async def stale(call: CallbackQuery):
        await call.answer("Кнопка устарела.")

    @router.message(F.text.startswith("/"))
    async def unknown(message: Message):
        await message.answer("Не знаю такой команды. /start — меню.")

    @router.message(F.text)
    async def chat(message: Message, state: FSMContext, app: App):
        if await state.get_state():
            return
        project = await project_of(app, message, message.from_user.id)
        if project:
            if len(app.llm.endpoints()) == 1:
                await message.answer("⏳ Думаю. Без ключа бесплатный лимит — один ответ в 45 секунд.")
            await send(message, await app.director.talk(project, message.text))

    @router.message()
    async def other(message: Message):
        await message.answer("Сейчас я жду другое. Напиши текст или нажми /cancel.")

    return router
