"""Meeting Agent (agent 15): live transcript of calls + summary and action items.

Records the PC's speaker output (WASAPI loopback - whatever Teams/Meet/Zoom plays)
and, optionally, the microphone. Every 30 s the audio is transcribed with the
local Whisper model and appended to a Markdown file in Documents\\Nova Meetings.
"""

from __future__ import annotations

import datetime as dt
import logging
import re
import threading
import time
from pathlib import Path

import numpy as np

from nova.core.tools import ASK, ToolResult, tool

log = logging.getLogger("nova.meetings")

AGENT = "meetings"
RATE = 16000
CHUNK_S = 30
MEETINGS_DIR = Path.home() / "Documents" / "Nova Meetings"
MAX_RETURN_CHARS = 60000


class MeetingRecorder:
    def __init__(self, title: str, capture_mic: bool):
        self.title = title
        self.capture_mic = capture_mic
        self.started = dt.datetime.now()
        safe = re.sub(r'[\\/:*?"<>|]+', " ", title).strip() or "Meeting"
        MEETINGS_DIR.mkdir(parents=True, exist_ok=True)
        self.path = MEETINGS_DIR / f"{self.started:%Y-%m-%d %H%M} {safe}.md"
        self.path.write_text(f"# {title}\n\n{self.started:%A %d %B %Y, %I:%M %p}\n\n## Transcript\n\n",
                             encoding="utf-8")
        self._stop = threading.Event()
        self._buffers: dict[str, list[np.ndarray]] = {"call": [], "mic": []}
        self._buf_lock = threading.Lock()
        self._threads: list[threading.Thread] = []
        self.segments = 0
        self.error = ""

    def start(self) -> None:
        import soundcard as sc

        sources = {"call": sc.get_microphone(id=str(sc.default_speaker().name), include_loopback=True)}
        if self.capture_mic:
            sources["mic"] = sc.default_microphone()
        for name, dev in sources.items():
            t = threading.Thread(target=self._capture, args=(name, dev), name=f"meeting-{name}", daemon=True)
            t.start()
            self._threads.append(t)
        t = threading.Thread(target=self._transcriber, name="meeting-stt", daemon=True)
        t.start()
        self._threads.append(t)

    def stop(self) -> None:
        self._stop.set()
        for t in self._threads:
            t.join(timeout=60)
        self._flush()  # whatever is left after the last full chunk

    def _capture(self, name: str, device) -> None:
        try:
            with device.recorder(samplerate=RATE, channels=1, blocksize=RATE // 10) as rec:
                while not self._stop.is_set():
                    data = rec.record(numframes=RATE // 2)[:, 0].astype(np.float32)
                    with self._buf_lock:
                        self._buffers[name].append(data)
        except Exception as e:
            log.exception("meeting capture %s failed", name)
            self.error = f"{name} capture failed: {e}"

    def _transcriber(self) -> None:
        next_flush = time.monotonic() + CHUNK_S
        while not self._stop.wait(1):
            if time.monotonic() >= next_flush:
                next_flush += CHUNK_S
                self._flush()

    def _take_audio(self) -> np.ndarray:
        with self._buf_lock:
            parts = {k: (np.concatenate(v) if v else np.zeros(0, np.float32)) for k, v in self._buffers.items()}
            for v in self._buffers.values():
                v.clear()
        call, mic = parts["call"], parts["mic"]
        n = max(len(call), len(mic))
        if n == 0:
            return np.zeros(0, np.float32)
        mix = np.zeros(n, np.float32)
        mix[: len(call)] += call
        mix[: len(mic)] += mic
        peak = float(np.abs(mix).max())
        return mix / peak * 0.9 if peak > 1.0 else mix

    def _flush(self) -> None:
        audio = self._take_audio()
        if len(audio) < RATE or float(np.sqrt(np.mean(audio ** 2))) < 0.003:
            return  # under a second, or silence
        from nova.config import current
        from nova.voice.stt import shared

        offset = dt.datetime.now() - dt.timedelta(seconds=len(audio) / RATE)
        try:
            s = current()
            text, _lang = shared(s.stt_model, s.stt_language).transcribe(audio, hint="Meeting transcript.")
        except Exception:
            log.exception("meeting transcription failed")
            return
        if text:
            self.segments += 1
            with open(self.path, "a", encoding="utf-8") as f:
                f.write(f"**{offset:%H:%M}** {text}\n\n")

    def transcript(self) -> str:
        body = self.path.read_text(encoding="utf-8")
        return body.split("## Transcript", 1)[-1].strip()


_active: MeetingRecorder | None = None
_last_path: Path | None = None


@tool(
    "start_meeting_notes",
    AGENT,
    "Start transcribing the current call or meeting (Teams, Meet, Zoom, any audio on the PC) to a notes "
    "file. Call stop_meeting_notes when it ends.",
    {"title": {"type": "string", "description": "Meeting name, e.g. 'Weekly sync with Priya'"}},
    ["title"],
    level=ASK,
    confirm=lambda a: f"Start transcribing '{a.get('title')}'? Make sure everyone in the meeting is okay "
                      "with it being transcribed.",
)
def start_meeting_notes(title: str) -> ToolResult:
    global _active
    if _active is not None:
        return ToolResult(f"Already taking notes for '{_active.title}'.", ok=False)
    from nova.config import current

    rec = MeetingRecorder(title, current().meeting_capture_mic)
    try:
        rec.start()
    except Exception as e:
        return ToolResult(f"Couldn't start recording: {e}", ok=False)
    _active = rec
    return ToolResult(f"Taking notes for '{title}'. Transcript: {rec.path}")


@tool(
    "stop_meeting_notes",
    AGENT,
    "Stop the meeting transcription and get the full transcript. Then write a short summary with "
    "decisions and action items (who does what, by when) and save it with save_meeting_summary.",
    logged=True,
)
def stop_meeting_notes() -> ToolResult:
    global _active, _last_path
    if _active is None:
        return ToolResult("No meeting is being transcribed.", ok=False)
    rec, _active = _active, None
    rec.stop()
    _last_path = rec.path
    text = rec.transcript()
    minutes = (dt.datetime.now() - rec.started).seconds // 60
    if not text:
        return ToolResult(f"Stopped after {minutes} min, but no speech was captured. {rec.error}".strip())
    if len(text) > MAX_RETURN_CHARS:
        text = text[:MAX_RETURN_CHARS // 2] + "\n\n[... middle of transcript omitted ...]\n\n" + text[-MAX_RETURN_CHARS // 2:]
    return ToolResult(f"Stopped after {minutes} min. File: {rec.path}\n\nTranscript:\n{text}")


@tool(
    "save_meeting_summary",
    AGENT,
    "Save the meeting summary and action items at the top of the last meeting's notes file and open it.",
    {"summary_markdown": {"type": "string"}},
    ["summary_markdown"],
)
def save_meeting_summary(summary_markdown: str) -> ToolResult:
    import os

    if _last_path is None or not _last_path.exists():
        return ToolResult("There's no finished meeting to save a summary for.", ok=False)
    body = _last_path.read_text(encoding="utf-8")
    head, _, rest = body.partition("## Transcript")
    _last_path.write_text(f"{head}## Summary\n\n{summary_markdown.strip()}\n\n## Transcript{rest}", encoding="utf-8")
    os.startfile(_last_path)
    return ToolResult(f"Saved and opened {_last_path.name}.")


@tool(
    "meeting_notes_status",
    AGENT,
    "Check whether meeting notes are being taken and how long it's been running.",
    logged=False,
)
def meeting_notes_status() -> ToolResult:
    if _active is None:
        return ToolResult("Not taking meeting notes.")
    minutes = (dt.datetime.now() - _active.started).seconds // 60
    return ToolResult(f"Taking notes for '{_active.title}' for {minutes} min "
                      f"({_active.segments} transcript chunks). {_active.error}".strip())
