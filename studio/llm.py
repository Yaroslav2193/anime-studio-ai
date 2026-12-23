"""Text generation through OpenAI-compatible chat APIs. Free endpoints only."""
import asyncio
import json
import logging
import re
import time

import aiohttp

from .config import Config

log = logging.getLogger(__name__)

# Works without any key or account; used by default and as a fallback.
ANONYMOUS = ("https://text.pollinations.ai/openai", "", "openai")
ANONYMOUS_GAP = 46  # its limit: one reply per 45 seconds per network


class LLMError(RuntimeError):
    pass


class LLM:
    def __init__(self, cfg: Config):
        self.cfg = cfg
        self._lock = asyncio.Lock()
        self._last_anonymous = 0.0

    async def _post(self, http, url, headers, body):
        """Return (status, json). Calls to the keyless endpoint are queued and spaced."""
        if url != ANONYMOUS[0]:
            async with http.post(url, headers=headers, json=body) as r:
                return r.status, await r.json(content_type=None) if r.status == 200 else None
        async with self._lock:
            await asyncio.sleep(max(0, self._last_anonymous + ANONYMOUS_GAP - time.monotonic()))
            try:
                async with http.post(url, headers=headers, json=body) as r:
                    return r.status, await r.json(content_type=None) if r.status == 200 else None
            finally:
                self._last_anonymous = time.monotonic()

    def endpoints(self) -> list[tuple[str, str, str]]:
        found = []
        cfg = self.cfg
        if cfg.llm_base_url and cfg.llm_model:
            if "api.openai.com" in cfg.llm_base_url:
                log.warning("LLM_BASE_URL points to a paid API, ignoring it")
            elif "openrouter.ai" in cfg.llm_base_url and not cfg.llm_model.endswith(":free"):
                log.warning("Only ':free' OpenRouter models are allowed, ignoring LLM_MODEL")
            else:
                found.append((cfg.llm_base_url + "/chat/completions", cfg.llm_api_key, cfg.llm_model))
        found.append(ANONYMOUS)
        return found

    async def chat(self, messages: list[dict]) -> str:
        errors = []
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=150)) as http:
            for url, key, model in self.endpoints():
                headers = {"Authorization": f"Bearer {key}"} if key else {}
                for attempt in range(3):
                    try:
                        status, data = await self._post(http, url, headers, {"model": model, "messages": messages})
                        if status != 200:
                            errors.append(f"{model}: HTTP {status}")
                            if status not in (402, 429, 500, 502, 503):
                                break
                            await asyncio.sleep(4 * (attempt + 1))
                            continue
                        text = (data["choices"][0]["message"].get("content") or "").strip()
                        if text:
                            return text
                        errors.append(f"{model}: пустой ответ")
                    except (aiohttp.ClientError, asyncio.TimeoutError, KeyError, IndexError, ValueError) as e:
                        errors.append(f"{model}: {type(e).__name__}")
        log.warning("LLM failed: %s", errors)
        raise LLMError("Бесплатные текстовые модели сейчас не отвечают (" + "; ".join(errors[-3:]) + ")")

    async def json(self, messages: list[dict]):
        """Ask for JSON and parse it, retrying once if the model adds noise."""
        for _ in range(2):
            raw = await self.chat(messages)
            try:
                return parse_json(raw)
            except ValueError:
                messages = messages + [{"role": "assistant", "content": raw},
                                       {"role": "user", "content": "Верни только корректный JSON."}]
        raise LLMError("Модель вернула ответ в неверном формате, попробуй ещё раз.")


def parse_json(text: str):
    match = re.search(r"[\[{].*[\]}]", text, re.S)
    if not match:
        raise ValueError("no JSON")
    return json.loads(match.group(0))
