"""Keyboards, message helpers and dialog states."""
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup, KeyboardButton, ReplyKeyboardMarkup

NEW = "➕ Новый проект"
PROJECTS = "🎬 Мои аниме"
CHARACTER = "🧑 Создать персонажа"
GALLERY = "🎨 Галерея"
SCRIPT = "📖 Сценарий"
BOARD = "🎞 Раскадровка"
PRODUCTION = "🎥 Производство серии"
MATERIALS = "📂 Мои материалы"
SETTINGS = "⚙️ Настройки"


class Ask(StatesGroup):
    title = State()
    idea = State()
    char_name = State()
    char_description = State()
    char_fix = State()
    outfit = State()
    reference = State()
    wishes = State()
    count = State()
    board_wishes = State()
    shot_fix = State()
    shot_video = State()


def menu() -> ReplyKeyboardMarkup:
    rows = [[PROJECTS, NEW], [CHARACTER, GALLERY], [SCRIPT, BOARD], [PRODUCTION, MATERIALS], [SETTINGS]]
    return ReplyKeyboardMarkup(keyboard=[[KeyboardButton(text=t) for t in row] for row in rows],
                               resize_keyboard=True)


def kb(*rows: list[tuple[str, str]]) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=text[:60], callback_data=data) for text, data in row] for row in rows if row])


async def send(message, text: str, markup=None) -> None:
    """Send long text in chunks; buttons go under the last one."""
    chunks = [text[i:i + 4000] for i in range(0, len(text), 4000)] or ["—"]
    for i, chunk in enumerate(chunks):
        await message.answer(chunk, reply_markup=markup if i == len(chunks) - 1 else None)
