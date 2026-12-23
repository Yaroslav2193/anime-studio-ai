"""Shared services, built once and handed to every handler."""
import uuid
from pathlib import Path

from .config import Config
from .db import DB
from .director import Director
from .images import Images
from .llm import LLM
from .tts import TTS
from .video import Video


class App:
    def __init__(self, cfg: Config):
        self.cfg = cfg
        self.media = (cfg.data_dir / "media").resolve()
        self.media.mkdir(parents=True, exist_ok=True)
        self.db = DB(cfg.data_dir / "studio.db")
        self.llm = LLM(cfg)
        self.director = Director(self.db, self.llm)
        self.images = Images(cfg)
        self.video = Video(cfg)
        self.tts = TTS(cfg)

    def new_path(self, ext: str) -> Path:
        return self.media / f"{uuid.uuid4().hex}{ext}"

    def add_asset(self, project_id: int, kind: str, label: str, path: Path, **extra) -> int:
        return self.db.insert("assets", project_id=project_id, kind=kind, label=label,
                              path=path.name, **extra)

    def asset_path(self, asset_id: int | None) -> Path | None:
        row = self.db.get("assets", asset_id) if asset_id else None
        path = self.media / row["path"] if row else None
        return path if path and path.exists() else None
