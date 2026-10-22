"""Image Agent: create pictures from a description.

Uses the user's saved AI keys that can make images (in their priority order), then the free
Pollinations service (no key) as the last resort. Pictures are saved to Pictures\\Nova and shown in chat.
"""

from __future__ import annotations

import base64
import ctypes
import datetime as dt
import logging
import re
import uuid
from pathlib import Path
from urllib.parse import quote

import requests

from nova.core.tools import ToolResult, tool

AGENT = "images"
log = logging.getLogger("nova.images")

SIZES = {"square": (1024, 1024), "portrait": (832, 1216), "landscape": (1216, 832)}
GEMINI_IMAGE_MODELS = ["gemini-3.1-flash-image", "gemini-2.5-flash-image", "gemini-3-pro-image"]


class ImageError(Exception):
    """kind: quota | auth | other"""

    def __init__(self, kind: str, message: str):
        super().__init__(message)
        self.kind = kind


def pictures_dir() -> Path:
    """Pictures\\Nova (follows OneDrive / moved Pictures folders)."""
    base = Path.home() / "Pictures"
    try:
        from ctypes import wintypes

        class GUID(ctypes.Structure):
            _fields_ = [("a", wintypes.DWORD), ("b", wintypes.WORD), ("c", wintypes.WORD), ("d", ctypes.c_ubyte * 8)]

        u = uuid.UUID("33E28130-4E1E-4676-835A-98395C3BC3BB")  # FOLDERID_Pictures
        guid = GUID(u.fields[0], u.fields[1], u.fields[2], (ctypes.c_ubyte * 8)(*u.bytes[8:]))
        out = ctypes.c_wchar_p()
        if ctypes.windll.shell32.SHGetKnownFolderPath(ctypes.byref(guid), 0, None, ctypes.byref(out)) == 0:
            base = Path(out.value)
            ctypes.windll.ole32.CoTaskMemFree(out)
    except (AttributeError, OSError):
        pass
    folder = base / "Nova"
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def image_ext(data: bytes) -> str:
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return ".png"
    if data[:3] == b"\xff\xd8\xff":
        return ".jpg"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return ".webp"
    raise ImageError("other", "the service didn't return an image")


def save_image(data: bytes, prompt: str) -> Path:
    slug = re.sub(r"[^a-z0-9]+", "-", prompt.lower()).strip("-")[:40] or "image"
    path = pictures_dir() / f"{dt.datetime.now():%Y%m%d_%H%M%S}_{slug}{image_ext(data)}"
    path.write_bytes(data)
    return path


def _check(r: requests.Response, name: str) -> None:
    if r.status_code == 200:
        return
    if r.status_code in (401, 403):
        raise ImageError("auth", f"{name} rejected the key")
    if r.status_code in (402, 429):
        raise ImageError("quota", f"{name} has no image quota left")
    raise ImageError("other", f"{name} error {r.status_code}: {r.text[:150]}")


def _decode(r: requests.Response) -> bytes:
    """Image bytes from a response that is either the image itself or JSON with base64/URL."""
    if r.headers.get("content-type", "").startswith("image/"):
        return r.content
    data = r.json()
    item = (data.get("data") or data.get("artifacts") or data.get("images") or [data])[0]
    b64 = item.get("b64_json") or item.get("base64") or item.get("image")
    if b64:
        return base64.b64decode(b64.split(",", 1)[-1])
    if item.get("url"):
        return requests.get(item["url"], timeout=60).content
    raise ImageError("other", "no image in the reply")


# --------------------------------------------------------------------------- backends

def _openai_style(url: str, model: str, extra: dict | None = None):
    def run(key: str, prompt: str, w: int, h: int) -> bytes:
        body = {"model": model, "prompt": prompt, "n": 1, **(extra or {})}
        r = requests.post(url, json=body, headers={"Authorization": f"Bearer {key}"}, timeout=120)
        _check(r, model)
        return _decode(r)
    return run


def _openai(key: str, prompt: str, w: int, h: int) -> bytes:
    size = "1024x1024" if w == h else ("1024x1536" if h > w else "1536x1024")
    return _openai_style("https://api.openai.com/v1/images/generations", "gpt-image-1", {"size": size})(key, prompt, w, h)


def _together(key: str, prompt: str, w: int, h: int) -> bytes:
    return _openai_style("https://api.together.xyz/v1/images/generations", "black-forest-labs/FLUX.1-schnell",
                         {"width": w, "height": h, "steps": 4, "response_format": "b64_json"})(key, prompt, w, h)


def _xai(key: str, prompt: str, w: int, h: int) -> bytes:
    return _openai_style("https://api.x.ai/v1/images/generations", "grok-2-image",
                         {"response_format": "b64_json"})(key, prompt, w, h)


NVIDIA_URL = "https://ai.api.nvidia.com/v1/genai/"


def _nvidia(key: str, prompt: str, w: int, h: int) -> bytes:
    headers = {"Authorization": f"Bearer {key}", "Accept": "application/json"}
    # FLUX only takes certain sizes; SD3 (backup if FLUX isn't offered to the key) takes an aspect ratio
    fw, fh = (1024, 1024) if w == h else ((768, 1344) if h > w else (1344, 768))
    ratio = "1:1" if w == h else ("9:16" if h > w else "16:9")
    seed = uuid.uuid4().int % 4_000_000_000
    # FLUX.1-dev = best quality (slower); schnell = fast; SD3 = last resort
    attempts = [("black-forest-labs/flux.1-dev",
                 {"prompt": prompt, "width": fw, "height": fh, "steps": 30, "cfg_scale": 3.5, "seed": seed}),
                ("black-forest-labs/flux.1-schnell", {"prompt": prompt, "width": fw, "height": fh, "steps": 4, "seed": seed}),
                ("stabilityai/stable-diffusion-3-medium", {"prompt": prompt, "aspect_ratio": ratio, "steps": 40})]
    for model, body in attempts:
        r = requests.post(NVIDIA_URL + model, headers=headers, json=body, timeout=120)
        if r.status_code in (404, 422) or (r.status_code >= 500 and model.endswith("flux.1-dev")):
            continue  # not offered to this key / rejected settings / busy: try the next model
        _check(r, "NVIDIA " + model.split("/")[-1])
        return _decode(r)
    raise ImageError("other", "no NVIDIA image model is available to this key")


def _huggingface(key: str, prompt: str, w: int, h: int) -> bytes:
    r = requests.post("https://router.huggingface.co/hf-inference/models/black-forest-labs/FLUX.1-schnell",
                      headers={"Authorization": f"Bearer {key}"}, json={"inputs": prompt}, timeout=120)
    _check(r, "Hugging Face FLUX")
    return _decode(r)


def _gemini(key: str, prompt: str, w: int, h: int) -> bytes:
    ratio = "1:1" if w == h else ("3:4" if h > w else "4:3")
    last: ImageError | None = None
    for model in GEMINI_IMAGE_MODELS:
        r = requests.post(f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
                          params={"key": key}, timeout=120, json={
                              "contents": [{"role": "user", "parts": [{"text": prompt}]}],
                              "generationConfig": {"responseModalities": ["TEXT", "IMAGE"],
                                                   "imageConfig": {"aspectRatio": ratio}}})
        if r.status_code == 404:
            continue
        try:
            _check(r, "Gemini")
        except ImageError as e:
            last = e
            if e.kind == "quota":
                continue  # each model has its own quota
            raise
        for cand in r.json().get("candidates") or []:
            for part in (cand.get("content") or {}).get("parts") or []:
                inline = part.get("inlineData") or part.get("inline_data")
                if inline and inline.get("data"):
                    return base64.b64decode(inline["data"])
        last = ImageError("other", "Gemini returned no image (maybe blocked by its safety filter)")
    raise last or ImageError("other", "no Gemini image model available")


def _pollinations(key: str, prompt: str, w: int, h: int) -> bytes:
    # free tier: "402 payment required" when busy/used up, sometimes a long queue -> don't wait for ever
    r = requests.get(f"https://image.pollinations.ai/prompt/{quote(prompt[:900])}", timeout=60,
                     params={"width": w, "height": h, "nologo": "true", "seed": uuid.uuid4().int % 1_000_000})
    _check(r, "Pollinations")
    return r.content


BACKENDS = {"openai": _openai, "gemini": _gemini, "nvidia": _nvidia, "xai": _xai, "together": _together,
            "huggingface": _huggingface}
NAMES = {"pollinations": "Pollinations (free)"}


def plan(settings) -> list[tuple[str, str]]:
    """(service, key) to try, in the user's key order, then the free fallback."""
    from nova.core import aikeys

    out = [(e["provider"], e["key"]) for e in aikeys.entries(settings) if e["provider"] in BACKENDS]
    if settings.image_free_fallback:
        out.append(("pollinations", ""))
    return out


ENHANCE = ("Rewrite the picture request below as ONE detailed English image-generation prompt of 50-90 words: "
           "main subject and what it is doing, setting/background, art style or photo style (lens, film), lighting, "
           "colour palette, composition and mood, plus quality words (highly detailed, sharp focus). Keep exactly "
           "what the user asked for (text to show, names, counts); add nothing they would not want. "
           "Reply with the prompt only.\n\nRequest: ")


def enhance_prompt(prompt: str) -> str:
    """Short requests ("a cat on a sofa") make flat pictures; a fast text model expands them like an art director.
    Falls back to the original on any problem. Long, already-detailed prompts are kept."""
    if len(prompt) > 220:
        return prompt
    from nova import secrets as _secrets

    key = _secrets.get_gemini_key()
    if not key:
        return prompt
    try:
        r = requests.post("https://generativelanguage.googleapis.com/v1beta/models/gemini-flash-lite-latest:generateContent",
                          params={"key": key}, timeout=15,
                          json={"contents": [{"parts": [{"text": ENHANCE + prompt}]}],
                                "generationConfig": {"temperature": 0.8, "maxOutputTokens": 220}})
        text = "".join(p.get("text", "") for p in r.json()["candidates"][0]["content"]["parts"]).strip().strip('"')
        return text if 30 < len(text) < 1200 else prompt
    except (requests.RequestException, KeyError, IndexError, ValueError) as e:
        log.info("prompt enhancement skipped: %s", e)
        return prompt


def create(prompt: str, shape: str = "square", settings=None) -> tuple[Path, str]:
    """Make one picture. Returns (saved path, service name)."""
    from nova.config import current
    from nova.core import aikeys

    settings = settings or current()
    w, h = SIZES.get(shape, SIZES["square"])
    prompt = enhance_prompt(prompt)
    errors = []
    for service, key in plan(settings):
        fn = _pollinations if service == "pollinations" else BACKENDS[service]
        name = NAMES.get(service) or aikeys.SPECS[service].name
        try:
            data = fn(key, prompt, w, h)
            return save_image(data, prompt), name
        except (ImageError, requests.RequestException, ValueError, KeyError) as e:
            log.warning("image via %s failed: %s", service, e)
            errors.append(f"{name}: {e}")
    raise ImageError("other", "; ".join(errors) or "no image service is set up")


@tool(
    "generate_image",
    AGENT,
    "Create a picture from a description (drawings, photos, logos, wallpapers, art). Write the prompt in "
    "English and make it detailed: subject, style, colours, lighting, composition. The picture is shown "
    "in the chat and saved to Pictures\\Nova automatically - don't describe it back in detail.",
    {
        "prompt": {"type": "string", "description": "Detailed English description of the picture"},
        "shape": {"type": "string", "enum": ["square", "portrait", "landscape"],
                  "description": "square (default), portrait (tall, phone wallpaper) or landscape (wide, PC wallpaper)"},
    },
    ["prompt"],
)
def generate_image(prompt: str, shape: str = "square") -> ToolResult:
    try:
        path, service = create(prompt, shape)
    except ImageError as e:
        from nova.config import current

        tip = "" if any(s == "nvidia" for s, _ in plan(current())) else (
            " Tell the user: for reliable pictures, add a free NVIDIA key (build.nvidia.com, no card needed) "
            "in Settings > AI keys.")
        return ToolResult(f"Couldn't create the picture: {e}.{tip}", ok=False)
    return ToolResult(f"Picture created with {service} and saved to {path}. It is already shown to the user.",
                      files=[str(path)])
