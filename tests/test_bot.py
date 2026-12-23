"""End-to-end through the real aiogram dispatcher; Telegram and AI providers are faked."""
import asyncio
import datetime
import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from aiogram import Bot
from aiogram.client.session.base import BaseSession
from aiogram.types import Chat, File, Message, Update, User

from studio import ui
from studio.app import App
from studio.bot import build_dispatcher
from studio.config import Config
from studio.llm import LLM, LLMError, parse_json
from studio.video import VideoError
from studio.worker import Worker

PNG = bytes.fromhex("89504e470d0a1a0a0000000d4948445200000001000000010806000000"
                    "1f15c4890000000d49444154789c6360000002000154a24f5d0000000049454e44ae426082")


class FakeTelegram(BaseSession):
    def __init__(self):
        super().__init__()
        self.sent = []

    async def make_request(self, bot, method, timeout=None):
        self.sent.append(method)
        if method.__api_method__ == "getFile":
            return File(file_id="f", file_unique_id="f", file_path="x.png")
        if method.__returning__ is bool:
            return True
        return Message(message_id=len(self.sent), date=datetime.datetime.now(),
                       chat=Chat(id=1, type="private"), text="ok").as_(bot)

    async def stream_content(self, *a, **k):
        yield PNG

    async def close(self):
        pass


async def fake_chat(self, messages):
    text = messages[-1]["content"]
    if "паспорт персонажа" in text:
        return json.dumps({"passport": "Роль: героиня", "tags": "girl, silver hair"})
    if "Разбей историю" in text:
        return '[{"title": "Начало", "synopsis": "Бой"}]'
    shot = {"description": "Удар", "prompt_en": "punch", "camera": "close", "dialogue": "Стой!",
            "characters": ["Аки"]}
    if "раскадровку" in text:
        return "Вот: " + json.dumps([shot, {**shot, "dialogue": ""}], ensure_ascii=False)
    if "Исправь кадр" in text:
        return json.dumps({**shot, "description": "Новый удар"}, ensure_ascii=False)
    return "Ответ режиссёра"


class BotTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.app = App(Config(data_dir=self.tmp, voices_dir=self.tmp / "voices"))
        self.telegram = FakeTelegram()
        self.bot = Bot("42:TEST", session=self.telegram)
        self.worker = Worker(self.app, self.bot)
        self.dp = build_dispatcher(self.app, self.worker)
        self.original_chat, LLM.chat = LLM.chat, fake_chat
        clip = self.tmp / "clip.mp4"
        subprocess.run(["ffmpeg", "-loglevel", "error", "-f", "lavfi", "-i", "testsrc=d=1:s=320x240", str(clip)],
                       check=True)

        async def image(prompt, seed, wide):
            return PNG, ".png", "fake"

        async def video(path, prompt, seed):
            return clip.read_bytes(), ".mp4", "fake"

        async def speak(text, target):
            subprocess.run(["ffmpeg", "-loglevel", "error", "-f", "lavfi", "-i", "sine=d=2", str(target)],
                           check=True)

        self.app.images.generate, self.app.video.generate, self.app.tts.synthesize = image, video, speak
        self.n = 0

    async def asyncTearDown(self):
        LLM.chat = self.original_chat
        shutil.rmtree(self.tmp)

    async def feed(self, uid=7, **payload):
        self.n += 1
        user = User(id=uid, is_bot=False, first_name="u")
        message = dict(message_id=self.n, date=datetime.datetime.now(), chat=Chat(id=uid, type="private"))
        if "data" in payload:
            update = Update(update_id=self.n, callback_query={
                "id": str(self.n), "from": user, "chat_instance": "x", "data": payload["data"],
                "message": Message(**message, text="m")})
        else:
            update = Update(update_id=self.n, message=Message(**message, from_user=user, **payload))
        before = len(self.telegram.sent)
        await self.dp.feed_update(self.bot, update)
        out = self.telegram.sent[before:]
        self.assertNotIn("Что-то пошло не так", self.texts(out))
        return out

    async def say(self, text, **kw):
        return self.texts(await self.feed(text=text, **kw))

    async def press(self, data, **kw):
        return self.texts(await self.feed(data=data, **kw))

    @staticmethod
    def texts(methods):
        return "\n".join(str(getattr(m, "text", None) or getattr(m, "caption", None) or "") for m in methods)

    async def drain(self):
        while await self.worker.step():
            pass
        failed = self.app.db.all("SELECT title, error FROM jobs WHERE status='failed'")
        return [f"{j['title']}: {j['error']}" for j in failed]

    async def test_full_production(self):
        db = self.app.db
        for button in (ui.GALLERY, ui.SCRIPT, ui.BOARD, ui.PRODUCTION, ui.MATERIALS, ui.CHARACTER):
            self.assertIn("Сначала создай проект", await self.say(button))
        await self.say("/start")
        await self.say(ui.NEW)
        self.assertIn("создан", await self.say("Клинок"))
        self.assertIn("Ответ режиссёра", await self.say("боевик про духов"))
        await self.say(ui.PROJECTS)
        await self.press("proj:open:1")
        self.assertIn("Ответ режиссёра", await self.say("что дальше?"))

        await self.say(ui.CHARACTER)
        await self.say("Аки")
        self.assertIn("героиня", await self.say("девушка с серебряными волосами"))
        await self.press("char:fix:1")
        await self.say("добавь шрам")
        await self.press("char:ok:1")
        self.assertIn("Паспорт утверждён", await self.press("char:fix:1"))
        for kind in ("concept", "views", "emotions", "poses"):
            await self.press(f"char:{kind}:1")
        await self.press("char:outfit:1")
        await self.say("красное кимоно")
        await self.press("char:ref:1")
        await self.feed(photo=[{"file_id": "f", "file_unique_id": "f", "width": 1, "height": 1}])
        self.assertEqual(await self.drain(), [])
        self.assertIn("Дизайн утверждён", await self.press("asset:design:1"))
        await self.press("char:design:1")
        self.assertIn("утверждённый дизайн", await self.press("asset:del:1"))
        await self.say(ui.GALLERY)
        await self.press("gal:1:1")

        await self.say(ui.SCRIPT)
        for kind, column in (("universe", "universe"), ("plot", "plot")):
            await self.press(f"scr:{kind}:1")
            await self.say("мрачный тон")
            await self.press("scr:again:1")
            await self.say("светлее")
            await self.press("scr:ok:1")
            self.assertEqual(db.get("projects", 1)[column], "Ответ режиссёра")
        await self.press("scr:split:1")
        self.assertIn("число", await self.say("много"))
        self.assertIn("Серия 1", await self.say("1"))

        await self.say(ui.BOARD)
        await self.press("board:open:1")
        self.assertIn("Кадр 1", await self.say("на твой вкус"))
        self.assertIn("Сначала утверди", await self.press("shot:draw:1"))
        self.assertIn("Сначала нарисуй", await self.press("shot:video:1"))
        await self.press("shot:fix:1")
        self.assertIn("Новый удар", await self.say("сильнее"))
        await self.press("shot:ok:1")
        await self.press("shot:ok:2")
        await self.say(ui.PRODUCTION)
        await self.press("prod:open:1")
        await self.press("prod:draw:1")
        self.assertEqual(await self.drain(), [])
        for sid in (1, 2):
            await self.press(f"shot:okimg:{sid}:{db.get('shots', sid)['image_asset']}")
        self.assertIn("нет видео", await self.press("prod:cut:1"))
        await self.press("prod:video:1")
        await self.press("prod:voice:1")
        self.assertEqual(await self.drain(), [])
        await self.press("prod:cut:1")
        self.assertEqual(await self.drain(), [])
        episode = db.one("SELECT * FROM assets WHERE kind='episode'")
        probe = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration:stream=codec_type",
                                "-of", "json", str(self.app.media / episode["path"])],
                               capture_output=True, text=True, check=True)
        info = json.loads(probe.stdout)
        self.assertAlmostEqual(float(info["format"]["duration"]), 3.0, delta=0.3)  # 2s voice + 1s shot
        self.assertEqual({s["codec_type"] for s in info["streams"]}, {"video", "audio"})

        await self.press("shot:upload:2")
        await self.feed(video={"file_id": "f", "file_unique_id": "f", "width": 1, "height": 1, "duration": 1})
        await self.press("shot:view:1")
        await self.say(ui.MATERIALS)
        await self.press("mat:export:1")
        await self.press(f"asset:send:{episode['id']}")
        await self.say(ui.SETTINGS)
        await self.press("sys:queue")
        await self.press("sys:clear")

        # Everything survives a restart.
        again = App(self.app.cfg)
        self.assertEqual(again.db.current_project(7)["title"], "Клинок")
        self.assertEqual(again.db.get("shots", 1)["image_approved"], 1)

        # Another Telegram user cannot touch any of it.
        for data in ("proj:del:1", "char:open:1", "asset:send:1", "shot:view:1", "prod:cut:1",
                     "board:open:1", "scr:plot:1", "gal:1:0", "mat:export:1"):
            self.assertEqual(await self.press(data, uid=8), "Объект не найден.", data)
        await self.press("proj:del:1")
        self.assertEqual(db.one("SELECT COUNT(*) n FROM shots")["n"], 0)

    async def test_failures_are_reported(self):
        async def broken(path, prompt, seed):
            raise VideoError("Видео не создано: лимит")

        pid = self.app.db.insert("projects", user_id=7, title="t")
        self.app.db.enqueue(7, 7, pid, "video", "Кадр 1", {"shot_id": 99})
        await self.worker.step()
        self.assertIn("удалён", self.texts(self.telegram.sent))
        self.app.db.run("UPDATE jobs SET status='running'")
        self.worker.recover()
        self.assertEqual(self.app.db.one("SELECT status FROM jobs")["status"], "queued")
        self.app.db.set_project(7, pid)

        async def down(self_, messages):
            raise LLMError("модели не отвечают")

        LLM.chat = down
        self.assertIn("модели не отвечают", await self.say("привет"))

    async def test_access_list(self):
        self.app.cfg.allowed_users = frozenset({1})
        dp = build_dispatcher(self.app, self.worker)
        self.dp = dp
        self.assertIn("личная студия", await self.say("/start"))


class UnitTest(unittest.TestCase):
    def test_parse_json(self):
        self.assertEqual(parse_json('```json\n[{"a": 1}]\n```'), [{"a": 1}])

    def test_paid_endpoints_are_ignored_and_secrets_hidden(self):
        for url, model in (("https://api.openai.com/v1", "x"), ("https://openrouter.ai/api/v1", "paid/model")):
            llm = LLM(Config(llm_base_url=url, llm_model=model))
            self.assertEqual(len(llm.endpoints()), 1)
        self.assertNotIn("SECRET", repr(Config(bot_token="SECRET", llm_api_key="SECRET", hf_token="SECRET")))


if __name__ == "__main__":
    unittest.main()
