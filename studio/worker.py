"""Persistent generation queue: one job at a time, survives restarts."""
import asyncio
import json
import logging

from aiogram import Bot
from aiogram.types import FSInputFile

from . import montage
from .app import App
from .images import ImageError
from .tts import TTSError
from .ui import kb
from .video import VideoError

log = logging.getLogger(__name__)

EXPECTED = (ImageError, VideoError, TTSError, montage.MontageError)


class Worker:
    def __init__(self, app: App, bot: Bot):
        self.app, self.bot = app, bot
        self.wake = asyncio.Event()

    def recover(self) -> None:
        self.app.db.run("UPDATE jobs SET status='queued' WHERE status='running'")

    async def run(self) -> None:
        self.recover()
        while True:
            self.wake.clear()
            if not await self.step():
                try:
                    await asyncio.wait_for(self.wake.wait(), 5)
                except asyncio.TimeoutError:
                    pass

    async def step(self) -> bool:
        db = self.app.db
        job = db.one("SELECT * FROM jobs WHERE status='queued' ORDER BY id LIMIT 1")
        if not job:
            return False
        db.update("jobs", job["id"], status="running")
        try:
            await getattr(self, "do_" + job["kind"])(job, json.loads(job["payload"]))
            db.update("jobs", job["id"], status="done")
        except Exception as e:
            if isinstance(e, EXPECTED):
                text = str(e)
            else:
                log.exception("Job %s crashed", job["id"])
                text = "внутренняя ошибка, подробности в логах сервера."
            db.update("jobs", job["id"], status="failed", error=text)
            try:
                await self.bot.send_message(job["chat_id"], f"⚠️ {job['title']}: {text}"[:4000],
                                            reply_markup=kb([("🔁 Повторить", f"job:retry:{job['id']}")]))
            except Exception:
                log.exception("Could not report job failure")
        return True

    def _alive(self, table: str, row_id: int):
        row = self.app.db.get(table, row_id)
        if not row:
            raise montage.MontageError("объект уже удалён.")
        return row

    async def do_art(self, job, p) -> None:
        """Character concept art, views, emotions, poses, outfits."""
        c = self._alive("characters", p["character_id"])
        data, ext, source = await self.app.images.generate(
            f"solo, {c['tags']}, {p['extra']}", c["seed"], wide=False)
        path = self.app.new_path(ext)
        path.write_bytes(data)
        asset = self.app.add_asset(c["project_id"], "image", f"{c['name']}: {p['label']}", path,
                                   character_id=c["id"], seed=c["seed"], source=source)
        await self.bot.send_photo(job["chat_id"], FSInputFile(path), caption=f"{c['name']}: {p['label']} ({source})",
                                  reply_markup=kb([("⭐ Утвердить как дизайн", f"asset:design:{asset}")],
                                                  [("🗑 Удалить", f"asset:del:{asset}")]))

    async def do_frame(self, job, p) -> None:
        shot = self._alive("shots", p["shot_id"])
        episode = self.app.db.get("episodes", shot["episode_id"])
        cast = [self.app.db.get("characters", i) for i in json.loads(shot["characters"])]
        cast = [c for c in cast if c]
        looks = "; ".join(f"{c['name']}: {c['tags']}" for c in cast)
        seed = self.app.director.new_seed() if p.get("redo") or not cast else cast[0]["seed"]
        data, ext, source = await self.app.images.generate(
            f"{shot['prompt_en']}, {shot['camera']}, {looks}", seed, wide=True)
        path = self.app.new_path(ext)
        path.write_bytes(data)
        label = f"Серия {episode['number']}, кадр {shot['number']}"
        asset = self.app.add_asset(episode["project_id"], "image", label, path, shot_id=shot["id"],
                                   seed=seed, source=source)
        self.app.db.update("shots", shot["id"], image_asset=asset, image_approved=0, video_asset=None)
        await self.bot.send_photo(job["chat_id"], FSInputFile(path), caption=f"{label} ({source})",
                                  reply_markup=kb([("✅ Утвердить кадр", f"shot:okimg:{shot['id']}:{asset}")],
                                                  [("🔁 Перерисовать", f"shot:redraw:{shot['id']}"),
                                                   ("📋 К кадру", f"shot:view:{shot['id']}")]))

    async def do_video(self, job, p) -> None:
        shot = self._alive("shots", p["shot_id"])
        episode = self.app.db.get("episodes", shot["episode_id"])
        image = self.app.asset_path(shot["image_asset"])
        if not image or not shot["image_approved"]:
            raise VideoError("сначала нарисуй и утверди этот кадр.")
        data, ext, source = await self.app.video.generate(
            image, f"{shot['prompt_en']}. Camera: {shot['camera']}", self.app.director.new_seed())
        path = self.app.new_path(ext)
        path.write_bytes(data)
        label = f"Серия {episode['number']}, клип {shot['number']}"
        asset = self.app.add_asset(episode["project_id"], "video", label, path, shot_id=shot["id"], source=source)
        self.app.db.update("shots", shot["id"], video_asset=asset)
        await self.bot.send_video(job["chat_id"], FSInputFile(path), caption=f"{label} ({source})",
                                  reply_markup=kb([("🔁 Переснять", f"shot:video:{shot['id']}"),
                                                   ("📋 К кадру", f"shot:view:{shot['id']}")]))

    async def do_voice(self, job, p) -> None:
        shot = self._alive("shots", p["shot_id"])
        episode = self.app.db.get("episodes", shot["episode_id"])
        path = self.app.new_path(".wav")
        await self.app.tts.synthesize(shot["dialogue"], path)
        label = f"Серия {episode['number']}, реплика {shot['number']}"
        asset = self.app.add_asset(episode["project_id"], "audio", label, path, shot_id=shot["id"], source="Piper")
        self.app.db.update("shots", shot["id"], audio_asset=asset)
        await self.bot.send_audio(job["chat_id"], FSInputFile(path), caption=f"{label}: {shot['dialogue']}"[:1000])

    async def do_assemble(self, job, p) -> None:
        episode = self._alive("episodes", p["episode_id"])
        shots = self.app.db.all("SELECT * FROM shots WHERE episode_id=? ORDER BY number", episode["id"])
        clips, missing = [], []
        for s in shots:
            video = self.app.asset_path(s["video_asset"])
            if video:
                clips.append((video, self.app.asset_path(s["audio_asset"])))
            else:
                missing.append(str(s["number"]))
        if not shots or missing:
            raise montage.MontageError("нет видео для кадров: " + (", ".join(missing) or "раскадровка пуста"))
        path = self.app.new_path(".mp4")
        await montage.assemble(clips, path)
        label = f"Серия {episode['number']}. {episode['title']}"
        self.app.add_asset(episode["project_id"], "episode", label, path, episode_id=episode["id"], source="FFmpeg")
        await self.bot.send_video(job["chat_id"], FSInputFile(path), caption=f"🎬 {label}"[:1000])
