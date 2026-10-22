"""Text-to-speech: Microsoft Edge neural voices online, Windows SAPI voices offline."""

from __future__ import annotations

import asyncio
import contextlib
import logging
import queue
import re
import threading

import numpy as np
import sounddevice as sd

log = logging.getLogger("nova.tts")

DEVANAGARI = re.compile(r"[ऀ-ॿ]")
EDGE_SAMPLE_RATE = 24000


def split_for_speech(text: str, min_len: int = 60) -> list[str]:
    """Split into sentence groups of at least `min_len` chars (tiny chunks sound choppy)."""
    parts = re.split(r"(?<=[.!?।])\s+", text)
    chunks: list[str] = []
    for p in parts:
        if chunks and len(chunks[-1]) < min_len:
            chunks[-1] += " " + p
        else:
            chunks.append(p)
    return [c for c in chunks if c.strip()]


def clean_for_speech(text: str) -> str:
    text = re.sub(r"```.*?```", " ", text, flags=re.S)
    text = re.sub(r"https?://\S+", "", text)
    text = re.sub(r"[*_#`>|]", "", text)
    return re.sub(r"\s+", " ", text).strip()


class TextToSpeech:
    def __init__(self, voices: dict[str, str], rate: str = "+0%"):
        self.voices = voices
        self.rate = rate
        self._stop = threading.Event()
        self.speaking = False
        self.level = 0.0  # 0..1 loudness of the audio playing now

    def pick_language(self, text: str, heard_language: str) -> str:
        if DEVANAGARI.search(text):
            return "mr" if heard_language == "mr" else "hi"
        return "en"

    def speak(self, text: str, heard_language: str = "en") -> None:
        """Blocking. Interrupt with stop()."""
        text = clean_for_speech(text)
        if not text:
            return
        self._stop.clear()
        self.speaking = True
        try:
            lang = self.pick_language(text, heard_language)
            voice = self.voices.get(lang, self.voices["en"])
            # Pipeline: play each sentence while the next one is synthesized, so speech starts sooner
            chunks = split_for_speech(text)
            ready: queue.Queue = queue.Queue()

            def producer():
                for chunk in chunks:
                    if self._stop.is_set():
                        break
                    try:
                        ready.put(asyncio.run(self._edge_synthesize(chunk, voice)))
                    except Exception as e:  # offline or service error
                        ready.put(e)
                        return
                ready.put(None)

            threading.Thread(target=producer, name="tts-synth", daemon=True).start()
            spoken = 0
            while not self._stop.is_set():
                item = ready.get()
                if item is None:
                    break
                if isinstance(item, Exception):
                    log.warning("Edge TTS failed (%s); using offline voice", item)
                    self._speak_offline(" ".join(chunks[spoken:]))
                    break
                self._play(item, EDGE_SAMPLE_RATE)
                spoken += 1
        finally:
            self.speaking = False

    def stop(self) -> None:
        self._stop.set()
        sd.stop()

    async def _edge_synthesize(self, text: str, voice: str) -> np.ndarray:
        import edge_tts
        import miniaudio

        mp3 = bytearray()
        # aclosing: stopping mid-stream must still close edge-tts's web session
        # (a bare break left it open -> "Unclosed client session" / "Task was destroyed" errors)
        async with contextlib.aclosing(edge_tts.Communicate(text, voice, rate=self.rate).stream()) as stream:
            async for chunk in stream:
                if self._stop.is_set():
                    break
                if chunk["type"] == "audio":
                    mp3.extend(chunk["data"])
        decoded = miniaudio.decode(
            bytes(mp3),
            output_format=miniaudio.SampleFormat.SIGNED16,
            nchannels=1,
            sample_rate=EDGE_SAMPLE_RATE,
        )
        return np.frombuffer(decoded.samples, dtype=np.int16)

    def _play(self, pcm: np.ndarray, rate: int) -> None:
        sd.play(pcm, rate)
        duration = len(pcm) / rate
        # Poll so stop() can interrupt playback
        waited = 0.0
        window = int(rate * 0.05)
        while waited < duration + 0.05 and not self._stop.is_set():
            # Loudness of what's playing right now, for the orb's voice waveform
            seg = pcm[int(waited * rate):int(waited * rate) + window].astype(np.float32) / 32768.0
            self.level = min(1.0, float(np.sqrt(np.mean(seg * seg))) * 5) if seg.size else 0.0
            sd.sleep(50)
            waited += 0.05
        self.level = 0.0
        sd.stop()

    def _speak_offline(self, text: str) -> None:
        import pyttsx3

        engine = pyttsx3.init()
        engine.connect("started-word", lambda *a, **k: self._stop.is_set() and engine.stop())
        engine.say(text)
        engine.runAndWait()


def chime(kind: str = "listen") -> None:
    """Short non-blocking tone: rising for 'listen', falling for 'done'."""
    rate = 24000
    t = np.linspace(0, 0.12, int(rate * 0.12), endpoint=False)
    freqs = (660, 880) if kind == "listen" else (880, 560)
    tone = np.concatenate([np.sin(2 * np.pi * f * t) for f in freqs])
    env = np.minimum(1, np.minimum(np.arange(len(tone)), np.arange(len(tone))[::-1]) / 300)
    sd.play((tone * env * 0.25).astype(np.float32), rate)
