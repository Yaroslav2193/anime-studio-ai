"""Offline speech with Piper (open source). Voices are downloaded once."""
import asyncio
import sys
import wave
from pathlib import Path

from .config import Config


class TTSError(RuntimeError):
    pass


class TTS:
    def __init__(self, cfg: Config):
        self.cfg = cfg
        self._voice = None

    @property
    def model(self) -> Path:
        return self.cfg.voices_dir / f"{self.cfg.tts_voice}.onnx"

    async def synthesize(self, text: str, target: Path) -> None:
        if not self.model.exists():
            self.cfg.voices_dir.mkdir(parents=True, exist_ok=True)
            proc = await asyncio.create_subprocess_exec(
                sys.executable, "-m", "piper.download_voices", self.cfg.tts_voice,
                "--data-dir", str(self.cfg.voices_dir))
            if await proc.wait() or not self.model.exists():
                raise TTSError("Не удалось скачать голос Piper.")
        try:
            await asyncio.to_thread(self._speak, text, target)
        except Exception as e:
            raise TTSError(f"Озвучка не удалась ({type(e).__name__}).") from e

    def _speak(self, text: str, target: Path) -> None:
        from piper import PiperVoice

        if self._voice is None:
            self._voice = PiperVoice.load(self.model)
        with wave.open(str(target), "wb") as out:
            self._voice.synthesize_wav(text, out)
