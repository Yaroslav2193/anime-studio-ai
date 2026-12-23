"""Minimal client for a ComfyUI server (your own PC or a rented-free node)."""
import asyncio
import json
import uuid
from pathlib import Path

import aiohttp


class ComfyError(RuntimeError):
    pass


def fill(node, values: dict):
    """Replace %name% placeholders in an API-format workflow, keeping numeric types."""
    if isinstance(node, dict):
        return {k: fill(v, values) for k, v in node.items()}
    if isinstance(node, list):
        return [fill(v, values) for v in node]
    if isinstance(node, str):
        if node.startswith("%") and node.endswith("%") and node[1:-1] in values:
            return values[node[1:-1]]
        for key, value in values.items():
            node = node.replace(f"%{key}%", str(value))
    return node


async def run(base_url: str, workflow_path: str, values: dict, image: Path | None = None,
              timeout: int = 1800) -> tuple[bytes, str]:
    """Queue a workflow and return (file bytes, extension) of its first output."""
    try:
        workflow = json.loads(Path(workflow_path).read_text())
    except (OSError, ValueError) as e:
        raise ComfyError(f"Не читается workflow {workflow_path}") from e
    try:
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=120)) as http:
            if image:
                form = aiohttp.FormData()
                form.add_field("image", image.read_bytes(), filename=f"{uuid.uuid4().hex}{image.suffix}")
                async with http.post(f"{base_url}/upload/image", data=form, raise_for_status=True) as r:
                    values = {**values, "image": (await r.json())["name"]}
            async with http.post(f"{base_url}/prompt", json={"prompt": fill(workflow, values)}) as r:
                if r.status != 200:
                    raise ComfyError(f"ComfyUI отклонил workflow (HTTP {r.status})")
                prompt_id = (await r.json())["prompt_id"]
            for _ in range(timeout // 3):
                async with http.get(f"{base_url}/history/{prompt_id}", raise_for_status=True) as r:
                    entry = (await r.json()).get(prompt_id)
                if entry:
                    if entry.get("status", {}).get("status_str") == "error":
                        raise ComfyError("ComfyUI сообщил об ошибке генерации")
                    for out in entry.get("outputs", {}).values():
                        for files in out.values():
                            for f in files if isinstance(files, list) else []:
                                if isinstance(f, dict) and f.get("filename") and f.get("type") != "temp":
                                    params = {k: f.get(k, "") for k in ("filename", "subfolder", "type")}
                                    async with http.get(f"{base_url}/view", params=params,
                                                        raise_for_status=True) as r:
                                        return await r.read(), Path(f["filename"]).suffix
                    if entry.get("status", {}).get("completed", True):
                        raise ComfyError("Workflow не сохранил ни одного файла")
                await asyncio.sleep(3)
    except (aiohttp.ClientError, asyncio.TimeoutError, KeyError) as e:
        raise ComfyError(f"ComfyUI недоступен ({type(e).__name__})") from e
    raise ComfyError("ComfyUI не закончил вовремя")
