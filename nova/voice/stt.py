"""Speech-to-text with faster-whisper (runs locally; English, Hindi, Marathi, Hinglish)."""

from __future__ import annotations

import logging
import threading
import time

import numpy as np

from nova.core import load as pc

log = logging.getLogger("nova.stt")

SIZES = ("medium", "small", "base", "tiny")  # biggest first
NEEDS_GB = {"medium": 3.0, "small": 1.5, "base": 0.8}  # free memory wanted before loading one
UNLOAD_AFTER_S = 600

SUPPORTED = {"en", "hi", "mr"}
# Whisper often mislabels short Hindi/Marathi clips as these close languages
LANG_REMAP = {"ur": "hi", "ne": "mr", "pa": "hi", "gu": "mr", "sa": "hi"}


def decode_file(path: str, rate: int = 16000) -> np.ndarray:
    """Decode any audio file (m4a, mp3, ogg, wav...) to float32 mono at `rate` Hz.

    faster_whisper.audio.decode_audio passes an argument newer PyAV releases removed,
    so decode with PyAV directly.
    """
    import av

    chunks = []
    with av.open(path) as container:
        resampler = av.AudioResampler(format="s16", layout="mono", rate=rate)
        for frame in container.decode(audio=0):
            for out in resampler.resample(frame):
                chunks.append(out.to_ndarray().reshape(-1))
        for out in resampler.resample(None):  # flush
            chunks.append(out.to_ndarray().reshape(-1))
    if not chunks:
        return np.zeros(0, dtype=np.float32)
    return np.concatenate(chunks).astype(np.float32) / 32768.0


class SpeechToText:
    def __init__(self, model_size: str = "small", language: str = ""):
        self.model_size = model_size
        self.language = language or None
        self._model = None
        self._used = 0.0
        self._timer: threading.Timer | None = None
        self._lock = threading.Lock()
        self._run_lock = threading.Lock()  # one transcription at a time keeps memory use flat

    def load(self) -> None:
        with self._lock:
            self._used = time.monotonic()
            if self._model is None:
                self._model = self._open()
                self._watch()

    def _open(self):
        """The chosen model, or a smaller one that is already on this PC when memory is short."""
        from faster_whisper import WhisperModel

        def local(size: str):
            return WhisperModel(size, device="cpu", compute_type="int8", local_files_only=True)

        free = pc.free_gb()
        if free < NEEDS_GB.get(self.model_size, 0):
            for size in SIZES[SIZES.index(self.model_size) + 1:]:
                if free < NEEDS_GB.get(size, 0):
                    continue
                try:
                    model = local(size)
                except Exception:
                    continue  # not downloaded
                log.info("only %.1f GB free: using whisper '%s' instead of '%s'", free, size, self.model_size)
                return model
        log.info("Loading whisper model '%s'", self.model_size)
        try:
            return local(self.model_size)  # no internet check at every start
        except Exception:
            log.info("downloading whisper model '%s'", self.model_size)
            return WhisperModel(self.model_size, device="cpu", compute_type="int8")

    def _watch(self) -> None:
        self._timer = threading.Timer(UNLOAD_AFTER_S, self.release_if_unused)
        self._timer.daemon = True
        self._timer.start()

    def release_if_unused(self) -> None:
        """Give the memory back when the PC needs it and nobody has spoken for a while."""
        with self._run_lock, self._lock:
            if self._model is None:
                return
            if pc.tight() and time.monotonic() - self._used >= UNLOAD_AFTER_S - 1:
                self._model = None
                log.info("whisper unloaded: memory is nearly full")
            else:
                self._watch()

    def transcribe(self, audio: np.ndarray, hint: str = "Hey Nova",
                   allowed: set[str] | None = None) -> tuple[str, str]:
        """audio: float32 mono 16 kHz. Returns (text, language).
        `allowed` limits detection to these languages (e.g. the interpreter's pair)."""
        allowed = allowed or SUPPORTED
        # Single pass: let Whisper detect the language while transcribing; only re-run
        # when it picks a language Nova doesn't support.
        text, detected, probs = self._run(audio, self.language, hint)
        if self.language is None and LANG_REMAP.get(detected, detected) not in allowed:
            merged: dict[str, float] = {}
            for code, p in probs:
                code = LANG_REMAP.get(code, code)
                merged[code] = merged.get(code, 0.0) + p
            lang = max(allowed, key=lambda l: merged.get(l, 0.0))
            text, detected, _ = self._run(audio, lang, hint)
        return text, LANG_REMAP.get(detected, detected)

    def _run(self, audio: np.ndarray, language: str | None, hint: str):
        with self._run_lock:
            self.load()  # inside the lock: release_if_unused can't take the model away in between
            return self._run_locked(audio, language, hint)

    def _run_locked(self, audio: np.ndarray, language: str | None, hint: str):
        segments, info = self._model.transcribe(
            audio,
            language=language,
            beam_size=1,
            vad_filter=True,
            initial_prompt=hint,
            condition_on_previous_text=False,
        )
        text = " ".join(s.text.strip() for s in segments).strip()
        return text, info.language, info.all_language_probs or []


LANG_NAMES = {"en": "English", "hi": "Hindi", "mr": "Marathi"}

CLOUD_PROMPT = (
    "Transcribe this voice command for a voice assistant called Nova, word for word, exactly as spoken. "
    "The speaker is from India and uses one of: {langs}. "
    "Write English in English; Hindi or Marathi in Devanagari; Hinglish (Hindi mixed with English words) in "
    "Roman script, e.g. 'kal subah 8 baje gym ka reminder lagao'. "
    "Never use Urdu or Arabic script. Don't translate, summarise or add words. "
    "Reply on one line as LANG|TRANSCRIPT where LANG is en, hi or mr. "
    "If there is no speech, reply en|"
)


def to_wav(audio: np.ndarray, rate: int = 16000) -> bytes:
    import io
    import wave

    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes((np.clip(audio, -1, 1) * 32767).astype(np.int16).tobytes())
    return buf.getvalue()


class CloudSpeechToText:
    """Gemini transcription: in tests ~2x faster than local Whisper on this PC and far more accurate
    for Hindi, Marathi and Hinglish."""

    def __init__(self, api_key: str, model: str, timeout_s: float = 12.0):  # Google rejects < 10 s
        from nova.core import gemini_client

        self.model = model
        self.client = gemini_client.client(api_key, int(timeout_s * 1000))

    def transcribe(self, audio: np.ndarray, hint: str = "", allowed: set[str] | None = None) -> tuple[str, str]:
        from google.genai import types

        allowed = allowed or SUPPORTED
        prompt = CLOUD_PROMPT.format(langs=", ".join(LANG_NAMES[l] for l in sorted(allowed)))
        r = self.client.models.generate_content(
            model=self.model,
            contents=[types.Part.from_bytes(data=to_wav(audio), mime_type="audio/wav"), prompt],
        )
        return parse_cloud_reply(r.text or "", allowed)


def parse_cloud_reply(reply: str, allowed: set[str]) -> tuple[str, str]:
    line = reply.strip().splitlines()[0] if reply.strip() else ""
    lang, sep, text = line.partition("|")
    lang = lang.strip().lower()
    if not sep or lang not in SUPPORTED:  # model ignored the format: guess from the script
        text = line
        lang = "hi" if any("ऀ" <= ch <= "ॿ" for ch in text) else "en"
    if lang not in allowed:
        lang = sorted(allowed)[0]
    return text.strip().strip('"'), lang


class HybridSpeechToText:
    """Cloud recognition when available (fast, accurate); local Whisper as offline fallback.
    The ~500 MB Whisper model is only loaded when it's actually needed."""

    def __init__(self, settings):
        self.settings = settings
        self.local = SpeechToText(settings.stt_model, settings.stt_language)
        self._cloud: CloudSpeechToText | None = None
        self._cloud_key: str | None = None
        self.last_engine = ""

    def _cloud_engine(self) -> CloudSpeechToText | None:
        if self.settings.stt_engine != "cloud":
            return None
        from nova import secrets

        key = secrets.get_gemini_key()
        if not key:
            return None
        if self._cloud is None or key != self._cloud_key:
            self._cloud = CloudSpeechToText(key, self.settings.stt_cloud_model)
            self._cloud_key = key
        return self._cloud

    def load(self) -> None:
        """Preload only what will be used, so memory stays free when the cloud path works."""
        if self._cloud_engine() is None and not pc.tight():
            self.local.load()

    def transcribe(self, audio: np.ndarray, hint: str = "Hey Nova",
                   allowed: set[str] | None = None) -> tuple[str, str]:
        cloud = self._cloud_engine()
        if cloud is not None:
            try:
                result = cloud.transcribe(audio, hint, allowed)
                self.last_engine = "cloud"
                return result
            except Exception as e:  # offline, quota, timeout - fall back to the local model
                log.warning("Cloud speech recognition failed (%s); using local Whisper", e)
        self.last_engine = "local"
        return self.local.transcribe(audio, hint, allowed)


_shared: HybridSpeechToText | None = None
_shared_lock = threading.Lock()


def shared(model_size: str = "small", language: str = "") -> HybridSpeechToText:
    """One recognizer for the whole app (voice commands, phone audio, meetings, interpreter)."""
    global _shared
    with _shared_lock:
        if _shared is None:
            from nova.config import current

            _shared = HybridSpeechToText(current())
        return _shared
