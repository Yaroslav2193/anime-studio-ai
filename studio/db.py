"""SQLite storage. Every lookup that takes an id from Telegram also checks the owner."""
import json
import sqlite3
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS users(
  user_id INTEGER PRIMARY KEY, project_id INTEGER);
CREATE TABLE IF NOT EXISTS projects(
  id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL, title TEXT NOT NULL,
  universe TEXT NOT NULL DEFAULT '', plot TEXT NOT NULL DEFAULT '',
  created TEXT DEFAULT CURRENT_TIMESTAMP);
CREATE TABLE IF NOT EXISTS messages(
  id INTEGER PRIMARY KEY AUTOINCREMENT, project_id INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
  role TEXT NOT NULL, content TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS characters(
  id INTEGER PRIMARY KEY AUTOINCREMENT, project_id INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
  name TEXT NOT NULL, passport TEXT NOT NULL, tags TEXT NOT NULL, seed INTEGER NOT NULL,
  approved INTEGER NOT NULL DEFAULT 0, design_asset INTEGER);
CREATE TABLE IF NOT EXISTS episodes(
  id INTEGER PRIMARY KEY AUTOINCREMENT, project_id INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
  number INTEGER NOT NULL, title TEXT NOT NULL, synopsis TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS shots(
  id INTEGER PRIMARY KEY AUTOINCREMENT, episode_id INTEGER NOT NULL REFERENCES episodes(id) ON DELETE CASCADE,
  number INTEGER NOT NULL, description TEXT NOT NULL, prompt_en TEXT NOT NULL,
  dialogue TEXT NOT NULL DEFAULT '', camera TEXT NOT NULL DEFAULT '', characters TEXT NOT NULL DEFAULT '[]',
  approved INTEGER NOT NULL DEFAULT 0, image_asset INTEGER, image_approved INTEGER NOT NULL DEFAULT 0,
  video_asset INTEGER, audio_asset INTEGER);
CREATE TABLE IF NOT EXISTS assets(
  id INTEGER PRIMARY KEY AUTOINCREMENT, project_id INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
  character_id INTEGER, shot_id INTEGER, episode_id INTEGER, kind TEXT NOT NULL,
  label TEXT NOT NULL, path TEXT NOT NULL, seed INTEGER, source TEXT NOT NULL DEFAULT '',
  created TEXT DEFAULT CURRENT_TIMESTAMP);
CREATE TABLE IF NOT EXISTS jobs(
  id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL, chat_id INTEGER NOT NULL,
  project_id INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
  kind TEXT NOT NULL, title TEXT NOT NULL, payload TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'queued', error TEXT NOT NULL DEFAULT '');
"""

# How each table reaches its owning project.
_OWNER_SQL = {
    "projects": "SELECT t.* FROM projects t WHERE t.id=? AND t.user_id=?",
    "characters": "SELECT t.* FROM characters t JOIN projects p ON p.id=t.project_id WHERE t.id=? AND p.user_id=?",
    "episodes": "SELECT t.* FROM episodes t JOIN projects p ON p.id=t.project_id WHERE t.id=? AND p.user_id=?",
    "assets": "SELECT t.* FROM assets t JOIN projects p ON p.id=t.project_id WHERE t.id=? AND p.user_id=?",
    "shots": "SELECT t.* FROM shots t JOIN episodes e ON e.id=t.episode_id "
             "JOIN projects p ON p.id=e.project_id WHERE t.id=? AND p.user_id=?",
}


class DB:
    def __init__(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(path)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA foreign_keys=ON")
        self.conn.execute("PRAGMA journal_mode=WAL")
        self.conn.executescript(SCHEMA)

    def all(self, sql: str, *args) -> list[sqlite3.Row]:
        return self.conn.execute(sql, args).fetchall()

    def one(self, sql: str, *args) -> sqlite3.Row | None:
        return self.conn.execute(sql, args).fetchone()

    def run(self, sql: str, *args) -> int:
        with self.conn:
            return self.conn.execute(sql, args).lastrowid

    def insert(self, table: str, **values) -> int:
        cols = ",".join(values)
        marks = ",".join("?" * len(values))
        return self.run(f"INSERT INTO {table}({cols}) VALUES({marks})", *values.values())

    def update(self, table: str, row_id: int, **values) -> None:
        sets = ",".join(f"{k}=?" for k in values)
        self.run(f"UPDATE {table} SET {sets} WHERE id=?", *values.values(), row_id)

    def get(self, table: str, row_id: int) -> sqlite3.Row | None:
        return self.one(f"SELECT * FROM {table} WHERE id=?", row_id)

    def owned(self, table: str, row_id: int, user_id: int) -> sqlite3.Row | None:
        return self.one(_OWNER_SQL[table], row_id, user_id)

    def current_project(self, user_id: int) -> sqlite3.Row | None:
        return self.one(
            "SELECT p.* FROM users u JOIN projects p ON p.id=u.project_id AND p.user_id=u.user_id "
            "WHERE u.user_id=?", user_id)

    def set_project(self, user_id: int, project_id: int) -> None:
        self.run("INSERT INTO users(user_id, project_id) VALUES(?,?) "
                 "ON CONFLICT(user_id) DO UPDATE SET project_id=excluded.project_id", user_id, project_id)

    def enqueue(self, user_id: int, chat_id: int, project_id: int, kind: str, title: str, payload: dict) -> int:
        return self.insert("jobs", user_id=user_id, chat_id=chat_id, project_id=project_id,
                           kind=kind, title=title, payload=json.dumps(payload, ensure_ascii=False))
