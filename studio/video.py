"""Image-to-video. Only real video models: a still picture is never passed off as video."""
import asyncio
import logging
from pathlib import Path

from gradio_client import Client, handle_file

from . import comfy
from .config import Config

log = logging.getLogger(__name__)

NEGATIVE = "3d render, photorealistic, static, nsfw, worst quality, inconsistent motion, blurry, jittery, distorted"


class VideoError(RuntimeError):
    pass


class Video:
    def __init__(self, cfg: Config):
        self.cfg = cfg

    async def generate(self, image: Path, prompt: str, seed: int) -> tuple[bytes, str, str]:
        prompt = f"2D anime animation, smooth motion, consistent character. {prompt}"
        if self.cfg.comfyui_url and self.cfg.comfyui_video_workflow:
            try:
                data, ext = await comfy.run(self.cfg.comfyui_url, self.cfg.comfyui_video_workflow,
                                            {"prompt": prompt, "negative": NEGATIVE, "seed": seed}, image)
                return data, ext, "ComfyUI"
            except comfy.ComfyError as e:
                raise VideoError(str(e)) from e
        try:
            data = await asyncio.to_thread(self._space, image, prompt, seed)
        except Exception as e:  # gradio_client raises many unrelated types
            text = str(e)
            log.warning("Video space failed: %s: %s", type(e).__name__, text[:200])
            if "quota" in text.lower() or "limit" in text.lower():
                reason = "дневной бесплатный лимит видеокарты исчерпан. Повтори завтра"
            else:
                reason = "бесплатный видеосервис недоступен или перегружен. Повтори позже"
            raise VideoError(
                f"Видео не создано: {reason}, подключи свой компьютер с ComfyUI (COMFYUI_URL) "
                "или загрузи готовый ролик кнопкой «Своё видео».") from e
        return data, ".mp4", "Hugging Face LTX-Video"

    def _space(self, image: Path, prompt: str, seed: int) -> bytes:
        client = Client(self.cfg.video_space, token=self.cfg.hf_token or None, verbose=False)
        job = client.submit(
            prompt=prompt, negative_prompt=NEGATIVE, input_image_filepath=handle_file(str(image)),
            input_video_filepath=None, height_ui=512, width_ui=896, mode="image-to-video", duration_ui=3,
            ui_frames_to_use=9, seed_ui=seed, randomize_seed=False, ui_guidance_scale=1,
            improve_texture_flag=True, api_name="/image_to_video")
        result, _ = job.result(timeout=600)
        return Path(result["video"]).read_bytes()
