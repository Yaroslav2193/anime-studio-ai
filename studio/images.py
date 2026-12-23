"""Image generation: ComfyUI (if configured) -> Pollinations -> AI Horde. No paid providers."""
import asyncio
import logging
import time
import urllib.parse

import aiohttp

from . import comfy
from .config import Config

log = logging.getLogger(__name__)

STYLE = "flat 2D anime drawing, cel shading, bold clean line art, hand-drawn japanese TV anime screencap"
NEGATIVE = "3d, photorealistic, lowres, bad anatomy, bad hands, watermark, text, nsfw, nudity"
HORDE = "https://aihorde.net/api/v2"
HORDE_MODELS = ["Animagine XL", "Nova Anime XL", "Hassaku XL", "Flat-2D Animerge"]
POLLINATIONS_GAP = 46  # anonymous limit: one image per 45 seconds per network


class ImageError(RuntimeError):
    pass


class Images:
    def __init__(self, cfg: Config):
        self.cfg = cfg
        self._last_pollinations = 0.0

    async def generate(self, prompt: str, seed: int, wide: bool) -> tuple[bytes, str, str]:
        """Return (bytes, extension, provider name)."""
        width, height = (1024, 576) if wide else (768, 1024)
        prompt = f"{STYLE}. {prompt}"
        errors = []
        providers = [("Pollinations", self._pollinations), ("AI Horde", self._horde)]
        if self.cfg.horde_api_key:  # a free account gets queue priority and true anime models
            providers.reverse()
        if self.cfg.comfyui_url:
            providers.insert(0, ("ComfyUI", self._comfy))
        for name, provider in providers:
            try:
                data, ext = await provider(prompt, seed, width, height)
                return data, ext, name
            except (ImageError, comfy.ComfyError, aiohttp.ClientError, asyncio.TimeoutError) as e:
                log.warning("%s failed: %s", name, type(e).__name__)
                errors.append(f"{name}: {e if isinstance(e, (ImageError, comfy.ComfyError)) else 'нет связи'}")
        raise ImageError("Картинку создать не удалось. " + "; ".join(errors))

    async def _comfy(self, prompt, seed, width, height):
        return await comfy.run(self.cfg.comfyui_url, self.cfg.comfyui_image_workflow, {
            "prompt": prompt, "negative": NEGATIVE, "seed": seed, "width": width, "height": height,
            "checkpoint": self.cfg.comfyui_checkpoint})

    async def _pollinations(self, prompt, seed, width, height):
        url = "https://image.pollinations.ai/prompt/" + urllib.parse.quote(prompt[:900], safe="")
        params = {"width": width, "height": height, "seed": seed, "safe": "true", "nologo": "true"}
        status = 0
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=120)) as http:
            for _ in range(4):
                await asyncio.sleep(max(0, self._last_pollinations + POLLINATIONS_GAP - time.monotonic()))
                async with http.get(url, params=params) as r:
                    status = r.status
                    self._last_pollinations = time.monotonic()
                    if status == 200 and r.content_type.startswith("image/"):
                        return await r.read(), ".jpg"
                if status not in (402, 429, 500, 502, 503):
                    break
        raise ImageError(f"бесплатный лимит или перегрузка (HTTP {status})")

    async def _horde(self, prompt, seed, width, height):
        headers = {"apikey": self.cfg.horde_api_key or "0000000000", "Client-Agent": "anime-studio-ai:1.0:github"}
        small = (768, 448) if width > height else (512, 704)
        body = {"prompt": f"{prompt} ### {NEGATIVE}", "models": HORDE_MODELS, "nsfw": False, "censor_nsfw": True,
                "r2": True, "params": {"width": small[0], "height": small[1], "steps": 22, "cfg_scale": 6,
                                       "sampler_name": "k_euler_a", "seed": str(seed), "n": 1}}
        async with aiohttp.ClientSession(headers=headers, timeout=aiohttp.ClientTimeout(total=60)) as http:
            async with http.post(f"{HORDE}/generate/async", json=body) as r:
                if r.status != 202:
                    raise ImageError(f"AI Horde отклонил запрос (HTTP {r.status})")
                job = (await r.json())["id"]
            deadline = time.monotonic() + 600
            while time.monotonic() < deadline:
                await asyncio.sleep(10)
                async with http.get(f"{HORDE}/generate/check/{job}") as r:
                    state = await r.json()
                if state.get("done"):
                    async with http.get(f"{HORDE}/generate/status/{job}") as r:
                        found = (await r.json()).get("generations") or []
                    if found and not found[0].get("censored"):
                        async with aiohttp.ClientSession() as plain, plain.get(found[0]["img"]) as img:
                            img.raise_for_status()
                            return await img.read(), ".webp"
                    break
                if state.get("faulted") or state.get("is_possible") is False or state.get("wait_time", 0) > 600:
                    break
            await http.delete(f"{HORDE}/generate/status/{job}")
        raise ImageError("очередь AI Horde слишком длинная (бесплатный ключ HORDE_API_KEY ускоряет)")
