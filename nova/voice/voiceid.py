"""Voice ID: recognise the owner and family members by voice (guest mode for everyone else).

Uses a WeSpeaker ResNet34 speaker-embedding model through sherpa-onnx (runs on the PC, no
audio leaves it). Enrollment averages a few sentences into a voice profile, stored encrypted
with Windows DPAPI. In tests on this PC: same voice ~0.8 similarity, other voices ~0.5.
"""

from __future__ import annotations

import logging
import threading

import numpy as np
import requests

from nova import secure_store
from nova.config import MODELS_DIR

log = logging.getLogger("nova.voiceid")

MODEL_NAME = "wespeaker_en_voxceleb_resnet34_LM.onnx"
MODEL_URL = f"https://github.com/k2-fsa/sherpa-onnx/releases/download/speaker-recongition-models/{MODEL_NAME}"
PROFILE = "voice_profile"
MEMBERS = "voice_members"  # family profiles (CE-11)
KINDS = ("adult", "kid")
MIN_SECONDS = 1.0
RATE = 16000

ENROLL_SENTENCES = [
    "Hey Nova, what's on my calendar today?",
    "Please open Chrome and play some music on YouTube.",
    "Remind me to call my family at seven in the evening.",
    "Nova, kal subah aath baje mujhe yaad dilana.",
]


def ensure_model() -> str:
    path = MODELS_DIR / MODEL_NAME
    if not path.exists():
        MODELS_DIR.mkdir(parents=True, exist_ok=True)
        part = path.with_suffix(".part")
        log.info("Downloading Voice ID model")
        with requests.get(MODEL_URL, stream=True, timeout=60) as r:
            r.raise_for_status()
            with open(part, "wb") as f:
                for chunk in r.iter_content(1 << 16):
                    f.write(chunk)
        part.replace(path)
    return str(path)


class VoiceID:
    def __init__(self, settings):
        self.settings = settings
        self._extractor = None
        self._lock = threading.Lock()
        data = secure_store.load(PROFILE)
        self._profile = np.array(data["embedding"], dtype=np.float32) if data else None
        members = (secure_store.load(MEMBERS) or {}).get("members", [])
        self._members = [dict(m, embedding=np.array(m["embedding"], dtype=np.float32)) for m in members]

    @property
    def enrolled(self) -> bool:
        return self._profile is not None

    @property
    def active(self) -> bool:
        return self.settings.voice_id_enabled and (self.enrolled or bool(self._members))

    # ------------------------------------------------------------ family

    def members(self) -> list[dict]:
        """Family members (without their voice data)."""
        return [{"id": m["id"], "name": m["name"], "kind": m["kind"]} for m in self._members]

    def enroll_member(self, name: str, kind: str, clips: list[np.ndarray]) -> float:
        profile, consistency = self._build(clips)
        import uuid

        member = {"id": uuid.uuid4().hex[:8], "name": name.strip() or "Family member",
                  "kind": kind if kind in KINDS else "adult", "embedding": profile}
        self._members.append(member)
        self._save_members()
        return consistency

    def remove_member(self, member_id: str) -> bool:
        before = len(self._members)
        self._members = [m for m in self._members if m["id"] != member_id]
        self._save_members()
        return len(self._members) < before

    def _save_members(self) -> None:
        secure_store.save(MEMBERS, {"members": [dict(m, embedding=m["embedding"].tolist()) for m in self._members]})

    def _build(self, clips: list[np.ndarray]) -> tuple[np.ndarray, float]:
        embs = [e for e in (self.embed(c) for c in clips) if e is not None]
        if len(embs) < 2:
            raise ValueError("I couldn't hear enough speech. Please read the sentences a bit louder.")
        profile = np.mean(embs, axis=0)
        profile /= np.linalg.norm(profile)
        return profile, float(np.mean([e @ profile for e in embs]))

    def identify(self, audio: np.ndarray) -> dict | None:
        """Who is speaking: {"id": "owner"|member id|"guest", "name", "kind": "owner"|"adult"|"kid"|"guest"}.
        None = can't tell (too short / not set up) - treated as the owner, like before."""
        if not self.active:
            return None
        try:
            e = self.embed(audio)
        except Exception:
            log.exception("voice id failed")
            return None
        if e is None:
            return None
        candidates = []
        if self._profile is not None:
            candidates.append((float(e @ self._profile), {"id": "owner", "name": self.settings.user_name, "kind": "owner"}))
        for m in self._members:
            candidates.append((float(e @ m["embedding"]), {"id": m["id"], "name": m["name"], "kind": m["kind"]}))
        score, who = max(candidates, key=lambda c: c[0])
        log.info("voice id: %s %.2f", who["id"], score)
        if score < self.settings.voice_id_threshold:
            return {"id": "guest", "name": "", "kind": "guest"}
        return who

    def _load(self):
        with self._lock:
            if self._extractor is None:
                import sherpa_onnx

                cfg = sherpa_onnx.SpeakerEmbeddingExtractorConfig(model=ensure_model(), num_threads=1)
                self._extractor = sherpa_onnx.SpeakerEmbeddingExtractor(cfg)
            return self._extractor

    def embed(self, audio: np.ndarray) -> np.ndarray | None:
        if len(audio) < MIN_SECONDS * RATE:
            return None
        ex = self._load()
        stream = ex.create_stream()
        stream.accept_waveform(RATE, audio.astype(np.float32))
        stream.input_finished()
        e = np.array(ex.compute(stream), dtype=np.float32)
        return e / (np.linalg.norm(e) + 1e-9)

    def enroll(self, clips: list[np.ndarray]) -> float:
        """Build the owner's profile from several sentences. Returns how consistent they were (0-1)."""
        profile, consistency = self._build(clips)
        secure_store.save(PROFILE, {"embedding": profile.tolist(), "samples": len(clips)})
        self._profile = profile
        return consistency

    def reset(self) -> None:
        secure_store.delete(PROFILE)
        self._profile = None

    def score(self, audio: np.ndarray) -> float | None:
        if self._profile is None:
            return None
        e = self.embed(audio)
        return None if e is None else float(e @ self._profile)

    def is_owner(self, audio: np.ndarray) -> bool | None:
        """True = owner, False = someone else, None = can't tell (too short / not set up).
        Unclear cases count as the owner so short commands like "next song" still work."""
        if not self.active:
            return None
        try:
            s = self.score(audio)
        except Exception:
            log.exception("voice id failed")
            return None
        if s is None:
            return None
        log.info("voice id score %.2f", s)
        return s >= self.settings.voice_id_threshold
