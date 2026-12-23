"""The AI director: prompts plus per-project memory and approved decisions."""
import random

from .db import DB
from .llm import LLM, LLMError

SYSTEM = """Ты — режиссёр и сценарист оригинальной японской 2D-аниме студии.
Отвечай по-русски, без Markdown-разметки, по делу.
Предлагай варианты и жди решения пользователя. Утверждённые решения ниже менять нельзя:
если идея им противоречит, скажи об этом и спроси разрешения. Только оригинальные персонажи и миры."""


def context(db: DB, project) -> str:
    parts = [f"Проект: {project['title']}"]
    if project["universe"]:
        parts.append("УТВЕРЖДЁННЫЙ МИР:\n" + project["universe"])
    if project["plot"]:
        parts.append("УТВЕРЖДЁННЫЙ СЮЖЕТ:\n" + project["plot"])
    for c in db.all("SELECT * FROM characters WHERE project_id=?", project["id"]):
        state = "УТВЕРЖДЁН" if c["approved"] else "черновик"
        parts.append(f"Персонаж {c['name']} ({state}):\n{c['passport'][:900]}")
    for e in db.all("SELECT * FROM episodes WHERE project_id=? ORDER BY number", project["id"]):
        parts.append(f"Серия {e['number']}. {e['title']}: {e['synopsis']}")
    return "\n\n".join(parts)


class Director:
    def __init__(self, db: DB, llm: LLM):
        self.db, self.llm = db, llm

    def _messages(self, project, request: str) -> list[dict]:
        return [{"role": "system", "content": SYSTEM + "\n\n" + context(self.db, project)},
                {"role": "user", "content": request}]

    async def talk(self, project, text: str) -> str:
        history = self.db.all("SELECT role, content FROM messages WHERE project_id=? ORDER BY id DESC LIMIT 12",
                              project["id"])
        messages = self._messages(project, text)
        messages[1:1] = [dict(row) for row in reversed(history)]
        answer = await self.llm.chat(messages)
        self.db.insert("messages", project_id=project["id"], role="user", content=text)
        self.db.insert("messages", project_id=project["id"], role="assistant", content=answer)
        return answer

    async def proposal(self, project, kind: str, wishes: str, previous: str = "") -> str:
        task = {"universe": "Опиши мир (вселенную) аниме: эпоха, правила, силы, конфликт, стиль.",
                "plot": "Напиши общий сюжет сезона: завязка, развитие, кульминация, финал."}[kind]
        if previous:
            task += f"\nПредыдущий вариант:\n{previous}\nИсправь его с учётом пожеланий, остальное сохрани."
        return await self.llm.chat(self._messages(project, f"{task}\nПожелания: {wishes}\nДо 2500 знаков."))

    async def character(self, project, name: str, description: str, old_passport: str = "") -> dict:
        task = (f"Составь паспорт персонажа по имени «{name}».\nОписание пользователя: {description}\n")
        if old_passport:
            task += f"Текущий паспорт:\n{old_passport}\nИзмени только то, что просит пользователь.\n"
        task += ('Верни только JSON: {"passport": "текст по-русски: роль, возраст, внешность, одежда, '
                 'характер, способности, голос, что нельзя менять (неуказанное помечай «не задано»)", '
                 '"tags": "English comma-separated visual tags only: gender, age look, hair, eyes, '
                 'body, clothes, accessories (plain words, no \"key:\" labels)"}')
        data = await self.llm.json(self._messages(project, task))
        if not isinstance(data, dict) or not data.get("passport") or not data.get("tags"):
            raise LLMError("Не удалось составить паспорт, попробуй ещё раз.")
        passport = data["passport"]
        if isinstance(passport, dict):
            passport = "\n".join(f"{k}: {v}" for k, v in passport.items())
        tags = data["tags"]
        if isinstance(tags, list):
            tags = ", ".join(map(str, tags))
        return {"passport": str(passport), "tags": str(tags)[:400]}

    def new_seed(self) -> int:
        return random.randint(1, 2**31 - 1)

    async def episodes(self, project, count: int) -> list[dict]:
        data = await self.llm.json(self._messages(project, (
            f"Разбей историю на {count} серий. Верни только JSON-массив: "
            '[{"title": "...", "synopsis": "2-3 предложения"}]')))
        if not isinstance(data, list):
            raise LLMError("Не удалось разбить на серии, попробуй ещё раз.")
        out = [{"title": str(x.get("title", "Без названия"))[:100], "synopsis": str(x.get("synopsis", ""))}
               for x in data if isinstance(x, dict)][:count]
        if not out:
            raise LLMError("Не удалось разбить на серии, попробуй ещё раз.")
        return out

    def _names(self, project) -> str:
        rows = self.db.all("SELECT name FROM characters WHERE project_id=?", project["id"])
        return ", ".join(r["name"] for r in rows) or "персонажей пока нет"

    async def storyboard(self, project, episode, wishes: str) -> list[dict]:
        data = await self.llm.json(self._messages(project, (
            f"Сделай раскадровку серии {episode['number']} «{episode['title']}»: {episode['synopsis']}\n"
            f"Пожелания: {wishes}\n6-8 коротких кадров по 2-4 секунды. Верни только JSON-массив, поля: "
            "description (по-русски, что происходит), prompt_en (English: action, pose, background, lighting), "
            'camera (English: shot size and movement), dialogue (по-русски, одна реплика или ""), '
            f"characters (массив имён в точности как здесь, не переводи их: {self._names(project)}).")))
        if not isinstance(data, list):
            raise LLMError("Не удалось сделать раскадровку, попробуй ещё раз.")
        shots = [self._shot(x) for x in data if isinstance(x, dict) and x.get("description")][:8]
        if not shots:
            raise LLMError("Не удалось сделать раскадровку, попробуй ещё раз.")
        return shots

    async def fix_shot(self, project, shot, wishes: str) -> dict:
        data = await self.llm.json(self._messages(project, (
            f"Исправь кадр.\nОписание: {shot['description']}\nprompt_en: {shot['prompt_en']}\n"
            f"camera: {shot['camera']}\ndialogue: {shot['dialogue']}\ncharacters: {shot['characters']}\n"
            f"Правки пользователя: {wishes}\nОстальное не меняй. Верни только JSON-объект с теми же полями.")))
        if not isinstance(data, dict) or not data.get("description"):
            raise LLMError("Не удалось исправить кадр, попробуй ещё раз.")
        return self._shot(data)

    @staticmethod
    def _shot(x: dict) -> dict:
        names = x.get("characters")
        return {"description": str(x["description"]),
                "prompt_en": str(x.get("prompt_en") or x["description"]),
                "camera": str(x.get("camera") or ""),
                "dialogue": str(x.get("dialogue") or ""),
                "names": [str(n) for n in names] if isinstance(names, list) else []}
