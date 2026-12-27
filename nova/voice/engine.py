"""Always-on voice loop: wake word -> record -> transcribe (SRS IN-1..IN-6).

One microphone stream feeds a single worker thread. In IDLE mode audio goes to a
tiny Vosk grammar recognizer that only knows the wake phrases; after a wake
word (or push-to-talk) the command is recorded until the user stops talking and
is transcribed by Whisper.
"""

from __future__ import annotations

import json
import logging
import queue
import re
import threading
from typing import Callable

import numpy as np
import sounddevice as sd

from nova.config import Settings
from nova.voice.claps import ClapDetector
from nova.voice.stt import shared

log = logging.getLogger("nova.voice")

SAMPLE_RATE = 16000
BLOCK = 1600  # 100 ms
BLOCK_S = BLOCK / SAMPLE_RATE
NO_SPEECH_TIMEOUT_S = 5.0
SETTLE_S = 0.3  # start of a recording that is skipped: echo of a clap or of Nova's own voice
WAKE_CONFIDENCE = 0.6
UTTERANCE_BUFFER_S = 10.0

IDLE, RECORD, ANSWER, CONTINUOUS = "idle", "record", "answer", "continuous"

YES_WORDS = {"yes", "yeah", "yep", "sure", "ok", "okay", "confirm", "do it", "go ahead",
             "haan", "han", "ha", "ho", "haa", "theek", "thik", "chalega",
             "हाँ", "हां", "हो", "ठीक", "करो", "कर"}
NO_WORDS = {"no", "nope", "cancel", "stop", "don't", "dont", "nahi", "nahin", "naahi", "nako",
            "नहीं", "नही", "नाही", "नको", "रुको", "मत"}


def classify_answer(text: str) -> bool | None:
    t = text.lower()
    words = set(re.findall(r"[\wऀ-ॿ']+", t))
    if words & NO_WORDS or "don't" in t:
        return False
    if words & YES_WORDS or any(p in t for p in ("do it", "go ahead")):
        return True
    return None


class VoiceEngine:
    def __init__(
        self,
        settings: Settings,
        on_command: Callable[[str, str, bool | None], None],
        on_stop: Callable[[], None],
        on_state: Callable[[str], None],
        on_level: Callable[[float], None],
        is_busy: Callable[[], bool],
        is_speaking: Callable[[], bool] = lambda: False,
        voice_id=None,
        on_clap: Callable[[], None] = lambda: None,
    ):
        self.settings = settings
        self.on_command = on_command
        self.on_stop = on_stop
        self.on_state = on_state
        self.on_level = on_level
        self.is_busy = is_busy
        self.is_speaking = is_speaking
        self.voice_id = voice_id  # nova.voice.voiceid.VoiceID or None
        self.on_clap = on_clap
        self.claps = ClapDetector()
        self._barge_frames = 0
        self._headphones = (0.0, False)  # (checked_at, result)
        self._sample_request = threading.Event()
        self._sample_done = threading.Event()
        self._sample_audio = None
        self.stt = shared(settings.stt_model, settings.stt_language)
        self.last_language = "en"

        self._q: queue.Queue[bytes] = queue.Queue()
        self._running = False
        self._thread: threading.Thread | None = None
        self._stream: sd.RawInputStream | None = None
        self._recognizer = None
        self._mode = IDLE
        self._ptt = threading.Event()
        self._answer_request = threading.Event()
        self._answer_done = threading.Event()
        self._answer_text: str | None = None
        self._noise = 0.01
        # Continuous mode (live interpreter): every utterance goes to on_continuous, no wake word
        self.continuous = False
        self.allowed_languages: set[str] | None = None
        self.on_continuous: Callable[[str, str], None] | None = None

    # ------------------------------------------------------------------ public

    def set_continuous(self, on: bool, languages: set[str] | None = None,
                       handler: Callable[[str, str], None] | None = None) -> None:
        self.allowed_languages = languages if on else None
        self.on_continuous = handler if on else None
        self.continuous = on

    def start(self, vosk_model_path=None) -> None:
        if self.settings.wake_word_enabled and vosk_model_path:
            from vosk import KaldiRecognizer, Model, SetLogLevel

            SetLogLevel(-1)
            model = Model(str(vosk_model_path))
            # "hey" + the name wake Nova; the name alone and "stop" are kept for interrupting her
            grammar = sorted({w for p in self.settings.wake_phrases for w in p.lower().split()}
                             | {"hey", "nova", self.settings.assistant_name.lower(), "stop"})
            self._recognizer = KaldiRecognizer(model, SAMPLE_RATE, json.dumps(grammar + ["[unk]"]))
            self._recognizer.SetWords(True)
        self._running = True
        self._stream = sd.RawInputStream(
            samplerate=SAMPLE_RATE, blocksize=BLOCK, channels=1, dtype="int16",
            callback=lambda data, frames, t, status: self._q.put(bytes(data)),
        )
        self._stream.start()
        self._thread = threading.Thread(target=self._loop, name="voice", daemon=True)
        self._thread.start()
        threading.Thread(target=self.stt.load, name="stt-load", daemon=True).start()

    def shutdown(self) -> None:
        self._running = False
        if self._stream:
            self._stream.stop()
            self._stream.close()

    def push_to_talk(self) -> None:
        self._ptt.set()

    def record_sample(self, timeout: float = 15.0):
        """Record one spoken sentence (no wake word) for Voice ID enrollment. Blocking."""
        self._sample_done.clear()
        self._sample_audio = None
        self._sample_request.set()
        self._sample_done.wait(timeout)
        return self._sample_audio

    def ask(self, timeout: float = 8.0) -> bool | None:
        """Record one short answer and classify it as yes/no. Blocking."""
        self._answer_done.clear()
        self._answer_text = None
        self._answer_request.set()
        if not self._answer_done.wait(timeout + 10):
            return None
        return classify_answer(self._answer_text or "")

    # ----------------------------------------------------------------- private

    def _loop(self) -> None:
        utterance: list[bytes] = []
        max_utt_blocks = int(UTTERANCE_BUFFER_S / BLOCK_S)
        while self._running:
            try:
                data = self._q.get(timeout=0.5)
            except queue.Empty:
                continue

            if self._sample_request.is_set():
                self._sample_request.clear()
                frames, started, _ = self._capture_utterance(data, ignore_s=0.0, max_s=8.0)
                self._sample_audio = _to_float(b"".join(frames)) if started else None
                self._sample_done.set()
                utterance.clear()
                continue
            if self._answer_request.is_set():
                self._answer_request.clear()
                self._record(ANSWER, first=data)
                utterance.clear()
                continue
            if self._ptt.is_set():
                self._ptt.clear()
                if self.is_busy():
                    self.on_stop()
                self._record(RECORD, first=data)
                utterance.clear()
                continue

            rms = _rms(data)
            speaking = self.is_speaking()
            if not speaking:
                self._update_noise(rms)  # Nova's own voice isn't room noise

            # Barge-in: talking over Nova stops her and starts listening
            if speaking and self._barge_any():
                self._barge_frames = self._barge_frames + 1 if rms > max(self._noise * 4, 0.03) else 0
                if self._barge_frames >= 3:
                    self._barge_frames = 0
                    utterance.clear()
                    self.on_stop()
                    self._record(RECORD)
                    continue
            else:
                self._barge_frames = 0

            if self.continuous:
                utterance.clear()
                if self.is_busy():
                    continue  # don't pick up Nova's own translation through the speakers
                if rms > max(self._noise * 3, 0.015):
                    self._record(CONTINUOUS, first=data)
                continue

            if self._clapped(data):
                utterance.clear()
                self.on_clap()
                self._record(RECORD)
                continue

            if self._recognizer is None:
                continue
            utterance.append(data)
            if len(utterance) > max_utt_blocks:
                del utterance[0]
            if self._recognizer.AcceptWaveform(data):
                result = json.loads(self._recognizer.Result())
                self._on_final(result, utterance)
                utterance.clear()

    def _clapped(self, data: bytes) -> bool:
        """Two claps wake Nova. Not while she speaks or works: her own voice or a film could cancel a task."""
        if not self.settings.clap_wake or self.is_busy():
            self.claps.reset()
            return False
        if self.claps.feed(data):
            log.info("wake: double clap")
            return True
        return False

    def _on_final(self, result: dict, utterance: list[bytes]) -> None:
        words = result.get("result", [])
        names = {self.settings.assistant_name.lower(), "nova"}
        busy = self.is_busy()
        wake_end = find_wake(words, names)
        name_heard = [w for w in words if w["word"] in names and w.get("conf", 0) >= WAKE_CONFIDENCE]
        tokens = [w["word"] for w in words]

        if wake_end is None:
            # Only the full "Hey Nova" wakes Nova up. While she's talking or working, "Nova" alone
            # (or "Nova stop") still interrupts her.
            if busy and name_heard:
                log.info("interrupt: %s", tokens)
                self.on_stop()
                if "stop" not in tokens:
                    self._record(RECORD)
            return
        log.info("wake: %s", tokens)
        if "stop" in tokens and busy:
            self.on_stop()
            return
        if busy:
            self.on_stop()  # barge-in: interrupt the current reply, then listen

        # "Hey Nova, open chrome" spoken in one breath: the command is already in the buffer
        trailing_speech = any(w["word"] == "[unk]" and w["start"] >= wake_end for w in words)
        if trailing_speech and utterance:
            audio = _to_float(b"".join(utterance))
            self.on_state("transcribing")
            owner = self.voice_id.identify(audio) if self.voice_id is not None else None
            text, lang = self.stt.transcribe(audio)
            text = _strip_wake(text, names)
            if len(text) > 2:
                self._deliver(text, lang, owner)
                return
        self._record(RECORD)

    def _update_noise(self, rms: float) -> None:
        """Track the room's background level while idle. Falls quickly and rises slowly, so a fan or
        traffic is learned within ~20 s, while speech (short and loud) barely moves it."""
        rms = max(rms, 0.002)
        rate = 0.1 if rms < self._noise else 0.005
        self._noise += (rms - self._noise) * rate

    def _capture_utterance(self, first: bytes | None, ignore_s: float, max_s: float):
        """Record until the speaker stops. Returns (frames, speech_found, elapsed_s).

        - The first `ignore_s` seconds (echo of a clap or of Nova's voice) can't count as speech and are dropped.
        - "Stopped talking" is judged relative to how loud this speaker was, so steady background
          noise (fans, traffic) doesn't keep the recording open.
        - 0.3 s before speech starts is kept so the first syllable isn't clipped.
        """
        threshold = max(self._noise * 3, 0.015)
        preroll_blocks = int(0.3 / BLOCK_S)
        frames: list[bytes] = []
        pending: list[bytes] = []
        started = False
        silence = elapsed = peak = 0.0
        recent: list[float] = []
        carry = [first] if first and not ignore_s else []  # interpreter: the block that triggered recording
        while self._running:
            if carry:
                data = carry.pop()
            else:
                try:
                    data = self._q.get(timeout=0.5)
                except queue.Empty:
                    continue
            elapsed += BLOCK_S
            if elapsed <= ignore_s + 1e-6:  # float sums of 0.1 overshoot slightly
                continue
            rms = _rms(data)
            recent = (recent + [rms])[-3:]
            level = sum(recent) / len(recent)  # smoothed, so short gaps between words don't end it
            self.on_level(min(1.0, rms / (threshold * 4)))
            if not started:
                pending = (pending + [data])[-preroll_blocks:]
                if rms > threshold:
                    started = True
                    frames.extend(pending)
                    peak = rms
                elif elapsed >= NO_SPEECH_TIMEOUT_S:
                    break
                continue
            frames.append(data)
            peak = max(peak * 0.995, rms)
            end_level = max(threshold, peak * 0.18)
            silence = silence + BLOCK_S if level < end_level else 0.0
            if silence >= self.settings.silence_timeout_s or elapsed >= max_s:
                break
        return frames, started, elapsed

    def _record(self, mode: str, first: bytes | None = None) -> None:
        self.claps.reset()  # the detector doesn't hear what is recorded here
        self._mode = mode
        self.on_state("listening")
        frames, started, elapsed = self._capture_utterance(
            first, ignore_s=0.0 if mode == CONTINUOUS else SETTLE_S,
            max_s=6.0 if mode == ANSWER else self.settings.max_record_s,
        )
        self.on_level(0.0)
        self._mode = IDLE
        if self._recognizer is not None:
            self._recognizer.Reset()

        text, lang = "", self.last_language
        if started:
            self.on_state("transcribing")
            audio = _to_float(b"".join(frames))
            owner_box: list = []
            check = None
            if self.voice_id is not None and self.voice_id.active and mode != CONTINUOUS:
                # Voice ID runs while the speech is being transcribed, so it adds no waiting time
                check = threading.Thread(target=lambda: owner_box.append(self.voice_id.identify(audio)), daemon=True)
                check.start()
            text, lang = self.stt.transcribe(audio, allowed=self.allowed_languages)
            if check is not None:
                check.join(timeout=5)
            self._owner = owner_box[0] if owner_box else None
            if mode != CONTINUOUS:
                text = _strip_wake(text, {self.settings.assistant_name.lower(), "nova"})
        _drain(self._q)

        if mode == CONTINUOUS:
            self.on_state("idle")
            if text and self.on_continuous:
                self.on_continuous(text, lang)  # translates and speaks (blocking)
                _drain(self._q)  # discard audio captured while Nova was speaking
            return

        if mode == ANSWER:
            self._answer_text = text
            self._answer_done.set()
            self.on_state("idle")
            return
        if text:
            self._deliver(text, lang, getattr(self, "_owner", None))
        else:
            self.on_state("idle")

    def _deliver(self, text: str, lang: str, owner: dict | None = None) -> None:
        self.last_language = lang
        self.on_command(text, lang, owner)

    def _barge_any(self) -> bool:
        """Should any speech interrupt Nova? 'auto' = only with headphones (no echo from speakers)."""
        mode = self.settings.barge_in
        if mode in ("any", "name"):
            return mode == "any"
        import time as _time

        checked, result = self._headphones
        if _time.monotonic() - checked > 10:
            result = uses_headphones()
            self._headphones = (_time.monotonic(), result)
        return result


def _rms(data: bytes) -> float:
    a = np.frombuffer(data, dtype=np.int16).astype(np.float32) / 32768.0
    return float(np.sqrt(np.mean(a * a))) if a.size else 0.0


def _to_float(data: bytes) -> np.ndarray:
    return np.frombuffer(data, dtype=np.int16).astype(np.float32) / 32768.0


def _drain(q: queue.Queue) -> None:
    try:
        while True:
            q.get_nowait()
    except queue.Empty:
        pass


def _strip_wake(text: str, names: set[str]) -> str:
    # \b doesn't work after Devanagari vowel signs, so use an explicit lookahead
    pattern = (r"^\W*(?:(?:hey|hi|ok|okay|हे)\W+)?(?:" + "|".join(map(re.escape, names))
               + r"|नोवा)(?![\wऀ-ॿ])\W*")
    return re.sub(pattern, "", text, flags=re.I).strip()


HEADPHONE_WORDS = ("headphone", "headset", "earbud", "earphone", "airpods", "buds", "hands-free", "handsfree")


def uses_headphones() -> bool:
    try:
        import soundcard as sc

        name = sc.default_speaker().name.lower()
    except Exception:
        return False
    return any(w in name for w in HEADPHONE_WORDS)


WAKE_WORD_CONFIDENCE = 0.7  # both "hey" and "nova" must be heard clearly
WAKE_MAX_GAP_S = 0.8  # ...and said together, not "hey" ... long pause ... "nova"


def find_wake(words: list[dict], names: set[str]) -> float | None:
    """End time of a clearly spoken "Hey Nova" in a Vosk result, or None.

    A lone "Nova" (often a mis-hearing of other speech) does not count, so Nova only wakes
    when called by the full phrase."""
    for prev, cur in zip(words, words[1:]):
        if (prev["word"] == "hey" and cur["word"] in names
                and prev.get("conf", 0) >= WAKE_WORD_CONFIDENCE and cur.get("conf", 0) >= WAKE_WORD_CONFIDENCE
                and cur["start"] - prev["end"] <= WAKE_MAX_GAP_S):
            return cur["end"]
    return None


WAKE_GREETINGS = {"hey", "hi", "hay", "he", "hai", "ok", "okay", "हे", "है", "हाय"}
# How speech-to-text often writes "Nova"
NOVA_SPELLINGS = {"nova", "noah", "nava", "novaa", "nowa", "nover", "novah", "noba", "नोवा", "नोवाह"}


def split_wake(text: str, names: set[str], max_lead: int = 0) -> str | None:
    """For hands-free phone audio: if the transcript starts with "Hey Nova" (allowing common
    mis-spellings), return what follows it ("" if nothing); otherwise None (not for Nova).
    max_lead: words allowed before "Hey Nova" (the phone's background listener sends ~2 s of
    audio from before the wake word, which can hold the end of an earlier sentence)."""
    import difflib

    tokens = list(re.finditer(r"[\w\u0900-\u097F']+", text))
    words = [t.group().lower() for t in tokens]
    known = {n.lower() for n in names} | NOVA_SPELLINGS

    def is_name(w: str) -> bool:
        return w in known or max(difflib.SequenceMatcher(None, w, n).ratio() for n in known) >= 0.75

    for i in range(min(max_lead, len(words) - 2) + 1):
        if i + 1 < len(words) and words[i] in WAKE_GREETINGS and is_name(words[i + 1]):
            return re.sub(r"^\W+", "", text[tokens[i + 1].end():]).strip()
    return None
