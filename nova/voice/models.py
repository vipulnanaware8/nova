"""Downloads the offline speech models on first run."""

from __future__ import annotations

import logging
import shutil
import zipfile
from pathlib import Path

import requests

from nova.config import MODELS_DIR

log = logging.getLogger("nova.models")

# Small Indian-English Kaldi model (~36 MB), used only for wake-word spotting
VOSK_MODEL_NAME = "vosk-model-small-en-in-0.4"
VOSK_MODEL_URL = f"https://alphacephei.com/vosk/models/{VOSK_MODEL_NAME}.zip"


def ensure_vosk_model(progress=None) -> Path:
    target = MODELS_DIR / VOSK_MODEL_NAME
    if target.exists():
        return target
    MODELS_DIR.mkdir(parents=True, exist_ok=True)
    zip_path = MODELS_DIR / f"{VOSK_MODEL_NAME}.zip.part"
    log.info("Downloading wake-word model from %s", VOSK_MODEL_URL)
    with requests.get(VOSK_MODEL_URL, stream=True, timeout=30) as r:
        r.raise_for_status()
        total = int(r.headers.get("content-length", 0))
        done = 0
        with open(zip_path, "wb") as f:
            for chunk in r.iter_content(1 << 16):
                f.write(chunk)
                done += len(chunk)
                if progress and total:
                    progress(done / total)
    tmp = MODELS_DIR / f"{VOSK_MODEL_NAME}.tmp"
    shutil.rmtree(tmp, ignore_errors=True)
    with zipfile.ZipFile(zip_path) as zf:
        zf.extractall(tmp)
    # The archive contains a single top-level folder
    inner = next(tmp.iterdir())
    inner.rename(target)
    shutil.rmtree(tmp, ignore_errors=True)
    zip_path.unlink(missing_ok=True)
    return target
