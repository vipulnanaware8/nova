"""Live conversation (like Gemini Live / ChatGPT Advanced Voice): talk naturally, interrupt any time.

The microphone streams to a Gemini Live model (native audio) and its spoken answer streams back, so there is no
"record → transcribe → think → speak" wait. Nova's tools (weather, search, PC control, phone, memory, reminders…)
are given to the live model; tool calls run through the Assistant, so permissions and Allow/Deny still apply.
Start: Home › Live talk, tray › Live conversation, or say "live mode". Stop: "stop live mode", the button, Ctrl+Alt+X.
"""

from __future__ import annotations

import asyncio
import logging
import queue
import threading
from typing import Callable

import numpy as np
import sounddevice as sd

log = logging.getLogger("nova.live")

MODELS = ["gemini-2.5-flash-native-audio-latest", "gemini-3.1-flash-live-preview", "gemini-live-1"]
IN_RATE, OUT_RATE = 16000, 24000
BLOCK = 1600  # 100 ms of microphone audio per message
# Agents whose tools the live model may use (the full list of ~120 tools makes live answers slow and confused)
LIVE_AGENTS = {"system", "media", "web", "memory", "reminders", "phone", "clipboard", "smarthome", "google",
               "microsoft", "messaging", "files", "assistant"}
SYSTEM = ("You are {name}, the user's personal assistant on their Windows PC, in a live voice conversation. "
          "Speak naturally and briefly (1-3 sentences unless asked for more), in the user's language (English, Hindi, "
          "Marathi or Hinglish). Use your tools to act and to get live facts (weather, news, search) - never guess "
          "current facts. The app asks the user to confirm risky actions itself. If the user says 'stop live mode' "
          "or 'bye', call end_live_conversation.")


class LiveConversation:
    def __init__(self, api_key: str, assistant, assistant_name: str = "Nova",
                 on_text: Callable[[str, str], None] = lambda who, text: None,
                 on_state: Callable[[str], None] = lambda s: None,
                 on_level: Callable[[float], None] = lambda v: None):
        self.api_key = api_key
        self.assistant = assistant
        self.name = assistant_name
        self.on_text, self.on_state, self.on_level = on_text, on_state, on_level
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._play: queue.Queue[bytes] = queue.Queue()
        self._speaking = False
        self.model = ""

    @property
    def running(self) -> bool:
        return bool(self._thread and self._thread.is_alive())

    def start(self) -> None:
        if self.running:
            return
        self._stop.clear()
        self._thread = threading.Thread(target=lambda: asyncio.run(self._main()), name="live-voice", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()

    # ------------------------------------------------------------------ tools
    def _declarations(self):
        from google.genai import types

        decls = [types.FunctionDeclaration(name=t.name, description=t.description, parameters_json_schema=t.schema())
                 for t in self.assistant._tools() if t.agent in LIVE_AGENTS]
        decls.append(types.FunctionDeclaration(name="end_live_conversation", description="End the live voice conversation.",
                                               parameters_json_schema={"type": "object", "properties": {}}))
        return [types.Tool(function_declarations=decls)]

    def _run_tool(self, name: str, args: dict) -> str:
        from nova.core.providers import ToolCall

        if name == "end_live_conversation":
            self._stop.set()
            return "Ending the conversation."
        try:
            return self.assistant._execute(ToolCall(id="live", name=name, args=args or {})).text
        except Exception as e:  # report to the model, like the normal loop
            log.exception("live tool %s failed", name)
            return f"{type(e).__name__}: {e}"

    # -------------------------------------------------------------- session
    async def _main(self) -> None:
        from google.genai import types

        from nova.core import gemini_client

        client = gemini_client.client(self.api_key)
        config = types.LiveConnectConfig(
            response_modalities=["AUDIO"],
            system_instruction=SYSTEM.format(name=self.name),
            tools=self._declarations(),
            input_audio_transcription=types.AudioTranscriptionConfig(),
            output_audio_transcription=types.AudioTranscriptionConfig(),
        )
        last_error = None
        for model in MODELS:
            try:
                async with client.aio.live.connect(model=model, config=config) as session:
                    self.model = model
                    self.on_state("live")
                    log.info("live conversation started on %s", model)
                    await self._converse(session)
                    last_error = None
                    break
            except Exception as e:
                last_error = e
                log.warning("live model %s failed: %s", model, e)
        if last_error is not None:
            self.on_text("nova", f"Live conversation couldn't start ({type(last_error).__name__}). Try again in a minute.")
        self.on_state("ended")

    async def _converse(self, session) -> None:
        from google.genai import types

        loop = asyncio.get_running_loop()
        mic: asyncio.Queue[bytes] = asyncio.Queue(maxsize=50)
        noise = [300.0]

        def on_mic(indata, frames, time_info, status):  # sounddevice thread
            pcm = indata.copy()
            level = float(np.sqrt(np.mean(pcm.astype(np.float32) ** 2)))
            self.on_level(min(level / 3000.0, 1.0))
            if self._speaking and level < noise[0] * 4:
                pcm[:] = 0  # Nova's own voice from the speakers: send silence unless the user talks over it
            elif not self._speaking:
                noise[0] = 0.98 * noise[0] + 0.02 * max(level, 50.0)
            loop.call_soon_threadsafe(lambda b=pcm.tobytes(): mic.full() or mic.put_nowait(b))

        def player():  # plays Nova's voice; dropped at once when the user interrupts
            with sd.OutputStream(samplerate=OUT_RATE, channels=1, dtype="int16") as out:
                while not self._stop.is_set():
                    try:
                        chunk = self._play.get(timeout=0.2)
                    except queue.Empty:
                        self._speaking = False
                        continue
                    self._speaking = True
                    out.write(np.frombuffer(chunk, dtype=np.int16))

        threading.Thread(target=player, name="live-player", daemon=True).start()

        async def send_mic():
            while not self._stop.is_set():
                data = await mic.get()
                await session.send_realtime_input(audio=types.Blob(data=data, mime_type=f"audio/pcm;rate={IN_RATE}"))

        async def receive():
            heard, said = "", ""
            while not self._stop.is_set():
                async for msg in session.receive():
                    if self._stop.is_set():
                        return
                    if msg.tool_call:
                        responses = []
                        for f in msg.tool_call.function_calls:
                            self.on_state(f"tool:{f.name}")
                            result = await asyncio.to_thread(self._run_tool, f.name, dict(f.args or {}))
                            responses.append(types.FunctionResponse(id=f.id, name=f.name, response={"result": result}))
                        await session.send_tool_response(function_responses=responses)
                        continue
                    sc = msg.server_content
                    if not sc:
                        continue
                    if sc.interrupted:  # the user talked over Nova: stop speaking immediately
                        while not self._play.empty():
                            self._play.get_nowait()
                    if sc.model_turn:
                        for part in sc.model_turn.parts or []:
                            if part.inline_data and part.inline_data.data:
                                self._play.put(part.inline_data.data)
                    if sc.input_transcription and sc.input_transcription.text:
                        heard += sc.input_transcription.text
                    if sc.output_transcription and sc.output_transcription.text:
                        said += sc.output_transcription.text
                    if sc.turn_complete:
                        if heard.strip():
                            self.on_text("user", heard.strip())
                        if said.strip():
                            self.on_text("nova", said.strip())
                        heard, said = "", ""

        with sd.InputStream(samplerate=IN_RATE, channels=1, dtype="int16", blocksize=BLOCK, callback=on_mic):
            tasks = [asyncio.create_task(send_mic()), asyncio.create_task(receive())]
            while not self._stop.is_set() and not all(t.done() for t in tasks):
                await asyncio.sleep(0.2)
            for t in tasks:
                t.cancel()
