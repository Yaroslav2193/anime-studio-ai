import asyncio
import os
import sqlite3
import logging
from datetime import datetime, timezone

from aiogram import Bot, Dispatcher, F
from aiogram.filters import Command, CommandStart
from aiogram.types import Message, ReplyKeyboardMarkup, KeyboardButton, FSInputFile
from aiogram.fsm.state import State, StatesGroup
from aiogram.fsm.context import FSMContext
from aiogram.fsm.storage.memory import MemoryStorage
from openai import OpenAI

from video import generate_video

BOT_TOKEN = os.environ["TELEGRAM_BOT_TOKEN"]
OPENAI_API_KEY = os.environ["OPENAI_API_KEY"]
OPENAI_MODEL = os.getenv("OPENAI_MODEL", "gpt-6")
DB_PATH = os.getenv("DB_PATH", "anime_studio.db")

logging.basicConfig(level=logging.INFO)
log = logging.getLogger("anime-studio")

client = OpenAI(api_key=OPENAI_API_KEY)
bot = Bot(token=BOT_TOKEN)
dp = Dispatcher(storage=MemoryStorage())

SYSTEM_PROMPT = """
Ты — AI-режиссёр и сценарист оригинальной 2D-аниме-студии.
Работай совместно с пользователем: не принимай важные творческие решения
вместо него. Уточняй детали, предлагай варианты и фиксируй утверждённые решения.
Помогай создавать оригинальных персонажей, мир, сюжет, диалоги и раскадровки.
Не обещай, что текстовый ответ сам по себе является готовой анимацией или видео.
Когда пользователь описывает персонажа, структурируй результат:
имя, роль, возраст персонажа (если задан), внешность, одежда, характер,
способности, голос, визуальные особенности, что нельзя менять.
Пиши по-русски, если пользователь не попросил другой язык.
"""

def db():
    conn = sqlite3.connect(DB_PATH)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS projects (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            title TEXT NOT NULL,
            notes TEXT DEFAULT '',
            created_at TEXT NOT NULL
        )
    """)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS characters (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            project_id INTEGER NOT NULL,
            name TEXT NOT NULL,
            description TEXT NOT NULL,
            approved INTEGER DEFAULT 0,
            created_at TEXT NOT NULL
        )
    """)
    conn.commit()
    return conn

class StudioFlow(StatesGroup):
    project_title = State()
    project_choice = State()
    character_description = State()
    character_name = State()
    video_prompt = State()

def menu():
    return ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(text="🎬 Мои проекты"), KeyboardButton(text="➕ Новый проект")],
            [KeyboardButton(text="🧑 Создать персонажа"), KeyboardButton(text="✍️ Обсудить сценарий")],
            [KeyboardButton(text="🎥 Создать видео"), KeyboardButton(text="❓ Помощь")]
        ],
        resize_keyboard=True
    )

def ask_ai(user_text: str) -> str:
    response = client.responses.create(
        model=OPENAI_MODEL,
        instructions=SYSTEM_PROMPT,
        input=user_text,
    )
    return response.output_text

@dp.message(CommandStart())
async def start(message: Message, state: FSMContext):
    await state.clear()
    await message.answer(
        "🎌 Добро пожаловать в Anime Studio AI!\n\n"
        "Здесь мы вместе создадим оригинальное 2D-аниме: мир, персонажей, "
        "сценарий и раскадровку. Ты утверждаешь творческие решения, "
        "а ИИ помогает их разрабатывать.\n\n"
        "Начни с создания проекта.",
        reply_markup=menu()
    )

@dp.message(Command("help"))
@dp.message(F.text == "❓ Помощь")
async def help_message(message: Message):
    await message.answer(
        "Команды:\n"
        "/start — главное меню\n"
        "/new — создать проект\n"
        "/projects — список проектов\n"
        "/character — добавить персонажа\n"
        "/video — сгенерировать короткое видео\n\n"
        "Кнопка «Обсудить сценарий» позволяет работать над сюжетом с ИИ."
    )

@dp.message(Command("video"))
@dp.message(F.text == "🎥 Создать видео")
async def new_video(message: Message, state: FSMContext):
    await state.set_state(StudioFlow.video_prompt)
    await message.answer("Опиши сцену для короткого ролика (около 2 секунд, без звука).")

@dp.message(Command("new"))
@dp.message(F.text == "➕ Новый проект")
async def new_project(message: Message, state: FSMContext):
    await state.set_state(StudioFlow.project_title)
    await message.answer("Как назовём твоё аниме? Напиши название проекта.")

@dp.message(StudioFlow.project_title)
async def save_project(message: Message, state: FSMContext):
    title = (message.text or "").strip()[:100]
    if not title:
        await message.answer("Напиши название текстом.")
        return
    conn = db()
    cur = conn.cursor()
    cur.execute(
        "INSERT INTO projects(user_id, title, created_at) VALUES (?, ?, ?)",
        (message.from_user.id, title, datetime.now(timezone.utc).isoformat())
    )
    project_id = cur.lastrowid
    conn.commit()
    conn.close()
    await state.clear()
    await message.answer(f"✅ Проект «{title}» создан. Его номер: {project_id}.")
    await message.answer("Теперь можно добавить персонажа или обсудить сюжет.", reply_markup=menu())

@dp.message(Command("projects"))
@dp.message(F.text == "🎬 Мои проекты")
async def list_projects(message: Message):
    conn = db()
    rows = conn.execute(
        "SELECT id, title, created_at FROM projects WHERE user_id=? ORDER BY id DESC",
        (message.from_user.id,)
    ).fetchall()
    conn.close()
    if not rows:
        await message.answer("Пока проектов нет. Нажми «➕ Новый проект».")
        return
    text = "🎬 Твои проекты:\n\n" + "\n".join(
        f"#{row[0]} — {row[1]}" for row in rows
    )
    await message.answer(text)

@dp.message(Command("character"))
@dp.message(F.text == "🧑 Создать персонажа")
async def new_character(message: Message, state: FSMContext):
    conn = db()
    projects = conn.execute(
        "SELECT id, title FROM projects WHERE user_id=? ORDER BY id DESC",
        (message.from_user.id,)
    ).fetchall()
    conn.close()
    if not projects:
        await message.answer("Сначала создай проект: нажми «➕ Новый проект».")
        return
    if len(projects) == 1:
        await state.update_data(project_id=projects[0][0])
        await state.set_state(StudioFlow.character_description)
        await message.answer(
            f"Добавляем персонажа в проект «{projects[0][1]}».\n"
            "Опиши его внешность, одежду, характер и способности."
        )
    else:
        choices = "\n".join(f"{p[0]} — {p[1]}" for p in projects)
        await message.answer(
            "Пока выбери проект, отправив его номер отдельным сообщением:\n" + choices
        )
        await state.update_data(choosing_project=True)
        await state.set_state(StudioFlow.character_name)

@dp.message(StudioFlow.project_choice)
async def choose_project(message: Message, state: FSMContext):
    data = await state.get_data()
    if not data.get("choosing_project"):
        return
    try:
        project_id = int((message.text or "").strip())
    except ValueError:
        await message.answer("Отправь числовой номер проекта.")
        return
    conn = db()
    row = conn.execute(
        "SELECT id FROM projects WHERE id=? AND user_id=?",
        (project_id, message.from_user.id)
    ).fetchone()
    conn.close()
    if not row:
        await message.answer("Не нашёл такой проект. Проверь номер.")
        return
    await state.update_data(project_id=project_id, choosing_project=False)
    await state.set_state(StudioFlow.character_description)
    await message.answer("Опиши персонажа: внешность, одежду, характер и способности.")

@dp.message(StudioFlow.character_description)
async def describe_character(message: Message, state: FSMContext):
    description = (message.text or "").strip()
    if len(description) < 10:
        await message.answer("Добавь немного подробностей, чтобы описание было полезным.")
        return
    await state.update_data(description=description)
    try:
        result = ask_ai(
            "Преобразуй описание персонажа в подробный паспорт персонажа для "
            "оригинального 2D-аниме. Не добавляй факты, которых нет: неизвестное "
            "помечай как «не задано». В конце задай вопрос, что пользователь хочет "
            "изменить или утвердить.\n\nОписание:\n" + description
        )
    except Exception:
        log.exception("OpenAI request failed")
        await message.answer("Не удалось обратиться к ИИ. Проверь API-ключ, модель и баланс API.")
        return
    await message.answer(result)
    await message.answer("Если описание подходит, напиши имя персонажа. Если нет — сначала пришли исправления.")
    await state.set_state(StudioFlow.character_name)
    await message.answer("Отправь имя персонажа, чтобы сохранить его паспорт.")

@dp.message(StudioFlow.character_name)
async def save_character(message: Message, state: FSMContext):
    data = await state.get_data()
    name = (message.text or "").strip()[:100]
    if not name:
        await message.answer("Напиши имя персонажа.")
        return
    conn = db()
    conn.execute(
        "INSERT INTO characters(project_id, name, description, approved, created_at) "
        "VALUES (?, ?, ?, 0, ?)",
        (data["project_id"], name, data["description"], datetime.now(timezone.utc).isoformat())
    )
    conn.commit()
    conn.close()
    await state.clear()
    await message.answer(
        f"✅ Черновик персонажа «{name}» сохранён.\n"
        "Статус: ожидает твоего утверждения. В следующем обновлении добавим "
        "просмотр галереи, редактирование и явное утверждение дизайна.",
        reply_markup=menu()
    )

@dp.message(F.text == "✍️ Обсудить сценарий")
async def script_mode(message: Message):
    await message.answer("Опиши идею сцены, конфликт или сюжетный поворот. Я помогу разработать его.")

@dp.message(StudioFlow.video_prompt)
async def make_video(message: Message, state: FSMContext):
    text = (message.text or "").strip()
    if not text:
        await message.answer("Опиши сцену текстом.")
        return
    await state.clear()
    await message.answer("⏳ Генерирую видео. Это может занять пару минут.")
    try:
        # The video model understands English much better than Russian.
        try:
            prompt = await asyncio.to_thread(
                ask_ai,
                "Переведи описание сцены на английский для генератора видео. "
                "Ответь только переводом.\n\n" + text,
            )
        except Exception:
            log.exception("Prompt translation failed, using the original text")
            prompt = text
        path = await asyncio.to_thread(generate_video, prompt)
        await message.answer_video(FSInputFile(path), reply_markup=menu())
    except Exception:
        log.exception("Video generation failed")
        await message.answer(
            "Не удалось создать видео. Возможно, бесплатный лимит на сегодня "
            "исчерпан или сервис перегружен. Попробуй позже.",
            reply_markup=menu()
        )
        return
    os.remove(path)

@dp.message()
async def general_chat(message: Message):
    text = (message.text or "").strip()
    if not text:
        await message.answer("Пока я умею работать с текстовыми сообщениями.")
        return
    try:
        answer = ask_ai(text)
        await message.answer(answer[:4000])
    except Exception:
        log.exception("OpenAI request failed")
        await message.answer(
            "Не удалось получить ответ от ИИ. Проверь OPENAI_API_KEY, "
            "OPENAI_MODEL и доступность API."
        )

async def main():
    db().close()
    log.info("Anime Studio AI bot is starting")
    await dp.start_polling(bot)

if __name__ == "__main__":
    asyncio.run(main())
