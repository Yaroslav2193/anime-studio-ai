"""Cut shots (with their voice lines) into an episode with FFmpeg."""
import asyncio
import re
import shutil
import tempfile
from pathlib import Path

MAX_TELEGRAM = 49 * 1024 * 1024


class MontageError(RuntimeError):
    pass


def ffmpeg() -> str:
    found = shutil.which("ffmpeg")
    if not found:
        raise MontageError("FFmpeg не установлен на сервере.")
    return found


async def _run(*args: str) -> str:
    proc = await asyncio.create_subprocess_exec(ffmpeg(), "-hide_banner", "-y", *args,
                                                stdout=asyncio.subprocess.DEVNULL,
                                                stderr=asyncio.subprocess.PIPE)
    _, err = await proc.communicate()
    text = err.decode(errors="replace")
    if proc.returncode and not (args[0] == "-i" and len(args) == 2):
        raise MontageError("FFmpeg: " + text.strip().splitlines()[-1][:200])
    return text


async def duration(path: Path) -> float:
    match = re.search(r"Duration: (\d+):(\d+):([\d.]+)", await _run("-i", str(path)))
    if not match:
        raise MontageError(f"Не читается файл {path.name}")
    h, m, s = match.groups()
    return int(h) * 3600 + int(m) * 60 + float(s)


async def assemble(clips: list[tuple[Path, Path | None]], target: Path) -> None:
    """clips: (video, optional voice). Each part is normalised, then concatenated."""
    with tempfile.TemporaryDirectory() as tmp:
        parts = []
        for i, (video, voice) in enumerate(clips):
            part = Path(tmp) / f"{i:03}.mp4"
            length = await duration(video)
            total = max(length, await duration(voice)) if voice else length
            scale = ("scale=1280:720:force_original_aspect_ratio=decrease,pad=1280:720:(ow-iw)/2:(oh-ih)/2,"
                     "setsar=1,fps=24,format=yuv420p")
            if total > length:  # hold the last frame until the line is finished
                scale += f",tpad=stop_mode=clone:stop_duration={total - length:.3f}"
            audio = ["-i", str(voice)] if voice else ["-f", "lavfi", "-i", "anullsrc=r=44100:cl=stereo"]
            await _run("-i", str(video), *audio, "-map", "0:v:0", "-map", "1:a:0", "-vf", scale,
                       "-af", "apad", "-t", f"{total:.3f}", "-c:v", "libx264", "-preset", "veryfast",
                       "-crf", "23", "-c:a", "aac", "-ar", "44100", "-ac", "2", str(part))
            parts.append(part)
        listing = Path(tmp) / "list.txt"
        listing.write_text("".join(f"file '{p}'\n" for p in parts))
        await _run("-f", "concat", "-safe", "0", "-i", str(listing), "-c", "copy",
                   "-movflags", "+faststart", str(target))
    if target.stat().st_size > MAX_TELEGRAM:
        raise MontageError("Серия больше 50 МБ — Telegram не примет файл. Сократи число кадров.")
