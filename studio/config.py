"""Settings from the environment. Secrets are only read here and never logged."""
import os
from dataclasses import dataclass, field
from pathlib import Path


def _env(name: str, default: str = "") -> str:
    return os.getenv(name, "").strip() or default


def _ids(raw: str) -> frozenset[int]:
    return frozenset(int(x) for x in raw.replace(";", ",").split(",") if x.strip().isdigit())


@dataclass
class Config:
    bot_token: str = field(default="", repr=False)
    allowed_users: frozenset[int] = frozenset()
    data_dir: Path = Path("data")

    # Any OpenAI-compatible endpoint (Groq, OpenRouter :free, Ollama, LM Studio...)
    llm_base_url: str = ""
    llm_api_key: str = field(default="", repr=False)
    llm_model: str = ""

    horde_api_key: str = field(default="", repr=False)
    hf_token: str = field(default="", repr=False)
    video_space: str = "Lightricks/ltx-video-distilled"

    comfyui_url: str = ""
    comfyui_image_workflow: str = "workflows/image_sdxl.json"
    comfyui_video_workflow: str = ""
    comfyui_checkpoint: str = "animagine-xl-3.1.safetensors"

    voices_dir: Path = Path("voices")
    tts_voice: str = "ru_RU-irina-medium"

    @classmethod
    def from_env(cls) -> "Config":
        volume = _env("RAILWAY_VOLUME_MOUNT_PATH")
        return cls(
            bot_token=_env("TELEGRAM_BOT_TOKEN"),
            allowed_users=_ids(_env("ALLOWED_USER_IDS")),
            data_dir=Path(_env("DATA_DIR", volume or "data")),
            llm_base_url=_env("LLM_BASE_URL").rstrip("/"),
            llm_api_key=_env("LLM_API_KEY"),
            llm_model=_env("LLM_MODEL"),
            horde_api_key=_env("HORDE_API_KEY"),
            hf_token=_env("HF_TOKEN"),
            video_space=_env("VIDEO_SPACE", cls.video_space),
            comfyui_url=_env("COMFYUI_URL").rstrip("/"),
            comfyui_image_workflow=_env("COMFYUI_IMAGE_WORKFLOW", cls.comfyui_image_workflow),
            comfyui_video_workflow=_env("COMFYUI_VIDEO_WORKFLOW"),
            comfyui_checkpoint=_env("COMFYUI_CHECKPOINT", cls.comfyui_checkpoint),
            voices_dir=Path(_env("VOICES_DIR", "voices")),
            tts_voice=_env("TTS_VOICE", cls.tts_voice),
        )
