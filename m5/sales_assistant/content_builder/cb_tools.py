"""Tools for the content builder: web search + Gemini image generation.

Image tools write straight to disk under this folder. If GOOGLE_API_KEY is not
set they save the image prompt to a .txt file instead, so the text workflow
still runs end to end.
"""

from __future__ import annotations

import os
import re
from io import BytesIO
from pathlib import Path
from typing import Literal

from langchain_core.tools import tool

HERE = Path(__file__).resolve().parent
IMAGE_MODEL = os.environ.get("CONTENT_IMAGE_MODEL", "gemini-2.5-flash-image")


def _slug(text: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    return "-".join(s.split("-")[:6]) or "untitled"


# ── Web search ───────────────────────────────────────────────────────────────
@tool
def web_search(query: str, max_results: int = 5, topic: Literal["general", "news"] = "general") -> dict:
    """Search the web. Use 'news' for recent events, 'general' for everything else."""
    key = os.environ.get("TAVILY_API_KEY")
    if not key:
        return {"error": "TAVILY_API_KEY is not set; web search unavailable."}
    from tavily import TavilyClient

    return TavilyClient(api_key=key).search(query, max_results=max_results, topic=topic)


# ── Image generation ─────────────────────────────────────────────────────────
STYLE = (
    "Style: modern flat technical illustration, isometric where it helps, clean vector "
    "shapes, dark navy background with blue/violet/orange accents, high contrast, "
    "plenty of whitespace, suitable as a professional engineering blog header."
)


def _build_image_prompt(title: str, key_concepts: list[str], scene: str, aspect_ratio: str) -> str:
    """Turn the post's actual content into a concrete, topic-specific image prompt."""
    concepts = [c.strip() for c in key_concepts if c.strip()][:5]
    labels = "\n".join(f"  - \"{c}\"" for c in concepts)
    return (
        f"Create a {aspect_ratio} explanatory technical illustration for an article titled "
        f"\"{title}\".\n\n"
        f"Scene (what to draw, concretely): {scene.strip()}\n\n"
        "The image must visibly depict these specific components/ideas from the article, "
        "each as a distinct, recognisable element with a short, correctly spelled label:\n"
        f"{labels}\n\n"
        "Show how the elements relate (arrows, data flow, layers, before/after) so a "
        "technical reader can tell what the article is about at a glance. "
        f"Render the title \"{title}\" once, large and legible, in a clean sans-serif font. "
        "No other text besides the title and the labels above. No generic abstract "
        "shapes, stock-photo people, or meaningless glowing grids.\n\n"
        f"{STYLE}"
    )


def _generate_image(prompt: str, out_path: Path, aspect_ratio: str) -> str:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    key = os.environ.get("GOOGLE_API_KEY") or os.environ.get("GEMINI_API_KEY")
    rel = out_path.relative_to(HERE).as_posix()
    # Always keep the exact prompt next to the image so results can be debugged.
    txt = out_path.with_suffix(".prompt.txt")
    txt.write_text(f"aspect_ratio: {aspect_ratio}\n\n{prompt}\n", encoding="utf-8")
    if not key:
        return (f"GOOGLE_API_KEY not set - saved the image prompt to /{txt.relative_to(HERE).as_posix()} "
                "instead of an image. Continue without the image.")

    from google import genai
    from google.genai import types
    from PIL import Image

    client = genai.Client(api_key=key)
    try:
        config = types.GenerateContentConfig(
            response_modalities=["IMAGE"],
            image_config=types.ImageConfig(aspect_ratio=aspect_ratio),
        )
    except (AttributeError, TypeError):  # older google-genai without ImageConfig
        config = types.GenerateContentConfig(response_modalities=["IMAGE"])
    try:
        resp = client.models.generate_content(model=IMAGE_MODEL, contents=[prompt], config=config)
    except Exception as e:  # surface API errors to the agent instead of crashing the run
        return f"Image generation failed: {e}"

    for part in (resp.candidates[0].content.parts if resp.candidates else []):
        if getattr(part, "inline_data", None) and part.inline_data.data:
            Image.open(BytesIO(part.inline_data.data)).save(out_path)
            return f"Saved image to /{rel}"
    return "Image generation returned no image (possibly blocked by safety filters)."


@tool
def generate_cover(slug: str, title: str, key_concepts: list[str], scene: str) -> str:
    """Generate a 16:9 blog hero image that visually explains the post; saves /blogs/<slug>/hero.png.

    title: the post's H1 title (rendered on the image).
    key_concepts: 3-5 SPECIFIC components/ideas from the post, 1-3 words each, using the
        real names from the article (e.g. ["PagedAttention", "RadixAttention", "KV cache"]),
        never generic words like "AI" or "cloud".
    scene: 1-3 sentences describing a concrete, diagram-like scene that explains the post's
        core idea (e.g. "Requests flow into a shared KV-cache tree; one prefix branch is
        reused by many requests while a scheduler batches the rest.").
    """
    prompt = _build_image_prompt(title, key_concepts, scene, "16:9")
    return _generate_image(prompt, HERE / "blogs" / _slug(slug) / "hero.png", "16:9")


@tool
def generate_social_image(platform: Literal["linkedin", "tweets"], slug: str, title: str,
                          key_concepts: list[str], scene: str) -> str:
    """Generate a social image that visually explains the post; saves /<platform>/<slug>/image.png.

    LinkedIn images are 1:1, X/Twitter images are 16:9.
    title / key_concepts / scene: same meaning as in generate_cover - use the post's real,
    specific concepts and describe a concrete diagram-like scene.
    """
    ratio = "1:1" if platform == "linkedin" else "16:9"
    prompt = _build_image_prompt(title, key_concepts, scene, ratio)
    return _generate_image(prompt, HERE / platform / _slug(slug) / "image.png", ratio)
