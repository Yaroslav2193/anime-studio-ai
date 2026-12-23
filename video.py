"""Free video generation through a public Hugging Face Space (LTX-Video)."""
import os

from gradio_client import Client

VIDEO_SPACE = os.getenv("VIDEO_SPACE", "Lightricks/ltx-video-distilled")
# Optional free token: gives a larger daily GPU quota than anonymous calls.
HF_TOKEN = os.getenv("HF_TOKEN") or None

STYLE = "2D anime style, cel shading, vibrant colors, detailed background, fully clothed characters, smooth motion. "
NEGATIVE = "3d render, photorealistic, sketch, monochrome, static, nsfw, nudity, worst quality, inconsistent motion, blurry, jittery, distorted"


def generate_video(prompt: str) -> str:
    """Blocking call; returns the path of a short mp4."""
    client = Client(VIDEO_SPACE, token=HF_TOKEN, verbose=False)
    job = client.submit(
        prompt=STYLE + prompt,
        negative_prompt=NEGATIVE,
        input_image_filepath=None,
        input_video_filepath=None,
        height_ui=512,
        width_ui=704,
        mode="text-to-video",
        duration_ui=2,
        ui_frames_to_use=9,
        seed_ui=42,
        randomize_seed=True,
        ui_guidance_scale=1,
        improve_texture_flag=True,
        api_name="/text_to_video",
    )
    video, _seed = job.result(timeout=300)
    return video["video"]
