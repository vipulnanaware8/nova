"""Regression tests for the crashes and log problems found in the Oct-Nov 2026 logs."""

from __future__ import annotations

import logging
import threading
import time
from logging.handlers import RotatingFileHandler

import numpy as np
import pytest

from nova.core import camera

# Stands in for OpenCV inside the helper process. A read can end the process, like the real driver crash did.
FAKE_CV2 = '''
import os
import numpy as np
CAP_DSHOW = 700
class VideoCapture:
    def __init__(self, *a):
        print("noise from a library")  # must not end up in the answers
        self.n = 0
    def isOpened(self): return True
    def read(self):
        self.n += 1
        mode = open(os.environ["FAKE_CAM_MODE"]).read()
        if mode == "crash": os._exit(0x74)
        if mode == "hang": import time; time.sleep(60)
        return True, np.full((4, 6, 3), self.n, dtype=np.uint8)
    def release(self): pass
'''


@pytest.fixture
def cam(tmp_path, monkeypatch):
    (tmp_path / "cv2.py").write_text(FAKE_CV2)
    mode = tmp_path / "mode"
    mode.write_text("ok")
    monkeypatch.setenv("PYTHONPATH", str(tmp_path))
    monkeypatch.setenv("FAKE_CAM_MODE", str(mode))
    helper = camera.Helper()
    monkeypatch.setattr(camera, "HELPER", helper)
    yield mode
    helper.close()


def test_camera_reads_frames_from_the_helper(cam):
    c = camera.Camera()
    assert c.isOpened()
    for n in (1, 2):
        ok, frame = c.read()
        assert ok and frame.shape == (4, 6, 3) and (frame == n).all()
        frame[0, 0] = 9  # writable, like an OpenCV frame
    c.release()


def test_nova_survives_a_camera_crash_and_recovers(cam):
    c = camera.Camera()
    cam.write_text("crash")
    assert c.read() == (False, None)  # the helper died, this process didn't
    assert not c.isOpened()
    c.release()
    cam.write_text("ok")
    again = camera.Camera()
    assert again.isOpened() and again.read()[0]
    again.release()


def test_camera_rests_after_repeated_crashes(cam):
    cam.write_text("crash")
    for _ in range(camera.MAX_CRASHES):
        c = camera.Camera()
        c.read()
        c.release()
    c = camera.Camera()
    assert not c.isOpened()
    c.release()


def test_hung_camera_is_given_up(cam, monkeypatch):
    c = camera.Camera()
    monkeypatch.setattr(camera, "TIMEOUT_S", 0.5)
    cam.write_text("hang")
    t0 = time.monotonic()
    assert c.read() == (False, None) and time.monotonic() - t0 < 10
    c.release()


def test_only_one_camera_user_at_a_time(cam):
    first, second = camera.Camera(), camera.Camera()
    assert first.isOpened() and not second.isOpened()
    second.release()  # must not free the camera the first one still holds
    third = camera.Camera()
    assert not third.isOpened()
    first.release()
    fourth = camera.Camera()
    assert fourth.isOpened()
    fourth.release()


def test_supervisor_does_not_block_log_rotation(tmp_path):
    from nova.__main__ import _OpenPerLine

    path = tmp_path / "nova.log"
    sup = _OpenPerLine(path)
    app = RotatingFileHandler(path, maxBytes=200, backupCount=1, encoding="utf-8")
    line = logging.LogRecord("x", logging.INFO, "", 0, "y" * 90, None, None)
    sup.emit(line)
    for _ in range(4):
        app.emit(line)
    sup.emit(line)
    app.close()
    assert (tmp_path / "nova.log.1").exists() and path.read_text().count("\n") >= 1


def test_wrong_server_is_logged_once(monkeypatch, caplog):
    from types import SimpleNamespace

    from websockets.exceptions import InvalidMessage

    from nova.sync import client as sc

    tries = []
    me = SimpleNamespace(_running=True, _ws=None, on_status=lambda s: None,
                         settings=SimpleNamespace(sync_device_id="d", sync_server_url="http://127.0.0.1:8765"))

    def connect(*a, **k):
        tries.append(1)
        me._running = len(tries) < 5
        raise InvalidMessage("did not receive a valid HTTP response")

    monkeypatch.setattr(sc, "connect", connect)
    monkeypatch.setattr(sc.secrets, "get", lambda name: "token")
    monkeypatch.setattr(sc.time, "sleep", lambda s: None)
    with caplog.at_level(logging.INFO):
        sc.SyncClient._loop(me)
    assert len(tries) == 5 and len(caplog.records) == 1 and caplog.records[0].levelno == logging.WARNING


def test_stopping_speech_does_not_start_the_offline_voice(monkeypatch):
    from nova.voice import tts as tts_mod

    t = tts_mod.TextToSpeech.__new__(tts_mod.TextToSpeech)
    t._stop, t.voices, t.rate, t.speaking = threading.Event(), {"en": "v"}, "+0%", False
    offline = []

    async def cut_off(text, voice):
        t._stop.set()  # the user says "stop" while the sentence is still being made
        raise RuntimeError("failed to decode data")

    monkeypatch.setattr(t, "_edge_synthesize", cut_off, raising=False)
    monkeypatch.setattr(t, "_speak_offline", offline.append, raising=False)
    monkeypatch.setattr(t, "pick_language", lambda *a: "en", raising=False)
    monkeypatch.setattr(t, "_play", lambda *a: None, raising=False)
    t.speak("Hello there.")
    assert offline == []
