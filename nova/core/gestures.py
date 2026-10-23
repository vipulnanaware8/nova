"""Hand gestures through the webcam (everything stays on this PC).

Watches only while it's useful - Nova is speaking, music/video is playing, or an Allow/Deny question is
shown - so the camera isn't on all day:
- open palm held up  -> stop Nova talking (or play / pause music when she isn't talking)
- wave               -> play / pause music
- thumbs up / down   -> Allow / Deny

Models (OpenCV zoo, MediaPipe ports): palm detector (192x192) finds hands, hand-landmark model (224x224)
gives 21 points per hand; the gesture is read from which fingers are stretched out.
"""

from __future__ import annotations

import logging
import threading
import time
from collections import deque
from typing import Callable

import numpy as np

from nova.config import MODELS_DIR, Settings

log = logging.getLogger("nova.gestures")

PALM_MODEL = MODELS_DIR / "palm_detection_mediapipe_2023feb.onnx"
HAND_MODEL = MODELS_DIR / "handpose_estimation_mediapipe_2023feb.onnx"
FPS = 8
IDLE_RELEASE_S = 3.0  # close the camera this long after watching stops being useful
HOLD_FRAMES = 3  # a pose must be seen this many frames in a row
COOLDOWN_S = 3.0  # long enough that a wave that starts as a held palm doesn't toggle the music twice
METER_REFRESH_S = 5.0  # rebuild the list of audio sessions this often (apps start and stop)
_audio = threading.local()  # the speaker meter belongs to the thread that made it

# landmark indexes (MediaPipe hand): 0 wrist, thumb 1-4, index 5-8, middle 9-12, ring 13-16, pinky 17-20
FINGERS = ((5, 6, 8), (9, 10, 12), (13, 14, 16), (17, 18, 20))  # (mcp, pip, tip)


def models_ready() -> bool:
    return PALM_MODEL.exists() and HAND_MODEL.exists()


def palm_anchors() -> np.ndarray:
    """SSD anchors of the MediaPipe palm detector: 24x24 cells x 2 + 12x12 cells x 6 = 2016, (x, y) centres."""
    out = []
    for size, per_cell in ((24, 2), (12, 6)):
        for y in range(size):
            for x in range(size):
                out += [((x + 0.5) / size, (y + 0.5) / size)] * per_cell
    return np.array(out, dtype=np.float32)


# ----------------------------------------------------------- pose logic


def classify(points: np.ndarray) -> str | None:
    """Gesture from 21 hand landmarks (x, y in pixels, y down): "palm", "thumbs_up", "thumbs_down", "fist"."""
    p = points[:, :2]
    wrist = p[0]
    size = np.linalg.norm(p[9] - wrist) + 1e-6  # wrist -> middle knuckle
    extended = [np.linalg.norm(p[tip] - wrist) > np.linalg.norm(p[pip] - wrist) * 1.15
                and np.linalg.norm(p[tip] - wrist) > size * 1.3 for _, pip, tip in FINGERS]
    thumb_out = np.linalg.norm(p[4] - p[5]) > size * 0.55 and np.linalg.norm(p[4] - p[2]) > size * 0.45
    if all(extended):
        return "palm"
    if not any(extended):
        if thumb_out:
            dy = p[4][1] - p[2][1]  # thumb tip relative to its base, image y grows downwards
            if dy < -size * 0.5:
                return "thumbs_up"
            if dy > size * 0.5:
                return "thumbs_down"
        return "fist"
    return None


class Recognizer:
    """Turns a stream of per-frame poses into gestures (held poses, waves), with a cooldown."""

    def __init__(self):
        self.poses: deque = deque(maxlen=HOLD_FRAMES)
        self.track: deque = deque(maxlen=FPS * 2)  # (time, palm centre x as a fraction of the frame width)
        self.last_fire = -1e9

    def feed(self, pose: str | None, cx: float | None, now: float) -> str | None:
        self.poses.append(pose)
        if pose == "palm" and cx is not None:
            self.track.append((now, cx))
        while self.track and now - self.track[0][0] > 1.5:
            self.track.popleft()
        if now - self.last_fire < COOLDOWN_S:
            return None
        if self._waving():
            return self._fire("wave", now)
        if len(self.poses) == HOLD_FRAMES and len(set(self.poses)) == 1 and self.poses[0] in (
                "palm", "thumbs_up", "thumbs_down"):
            if self.poses[0] == "palm" and self._moving():
                return None  # a moving palm may be the start of a wave
            return self._fire(self.poses[0], now)
        return None

    def _fire(self, gesture: str, now: float) -> str:
        self.last_fire = now
        self.poses.clear()
        self.track.clear()
        return gesture

    def _waving(self) -> bool:
        xs = [x for _, x in self.track]
        if len(xs) < 4 or max(xs) - min(xs) < 0.08:
            return False
        turns, direction = 0, 0
        for a, b in zip(xs, xs[1:]):
            d = b - a
            if abs(d) < 0.015:
                continue
            s = 1 if d > 0 else -1
            if direction and s != direction:
                turns += 1
            direction = s
        return turns >= 1  # there and back again

    def _moving(self) -> bool:
        xs = [x for _, x in list(self.track)[-HOLD_FRAMES:]]
        return len(xs) >= 2 and max(xs) - min(xs) > 0.05


# ------------------------------------------------------------ the models


class HandModels:
    def __init__(self):
        import cv2

        self.cv2 = cv2
        self.palm = cv2.dnn.readNet(str(PALM_MODEL))
        self.hand = cv2.dnn.readNet(str(HAND_MODEL))
        self.anchors = palm_anchors()

    def palms(self, frame) -> list[np.ndarray]:
        """Palm boxes [x1, y1, x2, y2] in frame pixels, best first."""
        cv2 = self.cv2
        h, w = frame.shape[:2]
        side = max(h, w)
        pad_y, pad_x = (side - h) // 2, (side - w) // 2
        square = cv2.copyMakeBorder(frame, pad_y, side - h - pad_y, pad_x, side - w - pad_x, cv2.BORDER_CONSTANT)
        img = cv2.cvtColor(cv2.resize(square, (192, 192)), cv2.COLOR_BGR2RGB).astype(np.float32) / 255.0
        self.palm.setInput(img[np.newaxis])
        boxes_raw, scores = self.palm.forward(self.palm.getUnconnectedOutLayersNames())
        scores = 1 / (1 + np.exp(-np.clip(scores[0, :, 0], -100, 100)))
        keep = np.where(scores > 0.6)[0]
        if not len(keep):
            return []
        delta = boxes_raw[0, keep, :4] / 192.0
        centre = (delta[:, :2] + self.anchors[keep]) * side
        half = delta[:, 2:] / 2 * side
        boxes = np.concatenate([centre - half, centre + half], axis=1) - [pad_x, pad_y, pad_x, pad_y]
        rects = [[float(b[0]), float(b[1]), float(b[2] - b[0]), float(b[3] - b[1])] for b in boxes]
        idx = cv2.dnn.NMSBoxes(rects, scores[keep].tolist(), 0.6, 0.3)
        return [boxes[i] for i in np.array(idx).flatten()[:2]]

    def landmarks(self, frame, box) -> np.ndarray | None:
        """21 landmarks (frame pixels) for the hand around a palm box, or None if it isn't really a hand."""
        cv2 = self.cv2
        h, w = frame.shape[:2]
        cx, cy = (box[0] + box[2]) / 2, (box[1] + box[3]) / 2
        side = int(max(box[2] - box[0], box[3] - box[1]) * 2.9)  # the palm box doesn't include the fingers
        if side < 16:
            return None
        x1, y1 = int(cx - side / 2), int(cy - side / 2)
        # pad the frame so the square crop never runs off the picture (padded pixel = frame pixel + offset)
        left, top = max(0, -x1), max(0, -y1)
        padded = cv2.copyMakeBorder(frame, top, max(0, y1 + side - h), left, max(0, x1 + side - w),
                                    cv2.BORDER_CONSTANT)
        crop = padded[y1 + top:y1 + top + side, x1 + left:x1 + left + side]
        if crop.shape[0] != side or crop.shape[1] != side:
            return None
        img = cv2.cvtColor(cv2.resize(crop, (224, 224)), cv2.COLOR_BGR2RGB).astype(np.float32) / 255.0
        self.hand.setInput(img[np.newaxis])
        pts, conf, _hand, _world = self.hand.forward(self.hand.getUnconnectedOutLayersNames())
        if float(conf.flatten()[0]) < 0.7:
            return None
        pts = pts.reshape(21, 3)
        pts[:, :2] = pts[:, :2] / 224.0 * crop.shape[0] + [x1, y1]
        return pts

    def look(self, frame) -> tuple[str | None, float | None]:
        """(pose of the most visible hand, its centre x as a fraction of the frame width)."""
        for box in self.palms(frame):
            pts = self.landmarks(frame, box)
            if pts is not None:
                return classify(pts), float(pts[:, 0].mean() / frame.shape[1])
        return None, None


class GestureWatcher:
    def __init__(self, settings: Settings, active: Callable[[], bool], on_gesture: Callable[[str], None],
                 camera_busy: Callable[[bool], None] | None = None):
        """active() -> watching is useful now; on_gesture(name); camera_busy(True/False) pauses the camera guard."""
        self.settings = settings
        self.active = active
        self.on_gesture = on_gesture
        self.camera_busy = camera_busy or (lambda b: None)
        self._stop = threading.Event()
        self.watching = False

    def start(self) -> None:
        threading.Thread(target=self._loop, name="gestures", daemon=True).start()

    def stop(self) -> None:
        self._stop.set()

    def _loop(self) -> None:
        while not self._stop.wait(0.5):
            try:
                if self.settings.gestures and models_ready() and self.active():
                    self._watch()
            except Exception:
                log.exception("gesture watcher failed")
                self._stop.wait(30)

    def _watch(self) -> None:
        import cv2

        self.camera_busy(True)  # the camera guard may still be taking its picture: retry for a few seconds
        cap = None
        try:
            for _ in range(6):
                cap = cv2.VideoCapture(0, cv2.CAP_DSHOW)
                if cap.isOpened():
                    break
                cap.release()
                self._stop.wait(0.7)
            if not cap.isOpened():
                log.info("camera busy; no gestures now")
                self._stop.wait(5)
                return
            log.info("watching for gestures")
            models, rec = HandModels(), Recognizer()
            self.watching = True
            last_useful = time.monotonic()
            while not self._stop.is_set() and self.settings.gestures:
                t0 = time.monotonic()
                if self.active():
                    last_useful = t0
                elif t0 - last_useful > IDLE_RELEASE_S:
                    break
                ok, frame = cap.read()
                if not ok:
                    break
                pose, cx = models.look(frame)
                gesture = rec.feed(pose, cx, t0)
                if gesture:
                    log.info("gesture: %s", gesture)
                    self.on_gesture(gesture)
                self._stop.wait(max(0.0, 1 / FPS - (time.monotonic() - t0)))
        finally:
            self.watching = False
            if cap is not None:
                cap.release()
            self.camera_busy(False)
            log.info("stopped watching for gestures")


def _meters() -> list:
    """Loudness meters of the other apps' audio sessions, rebuilt every METER_REFRESH_S.

    The meters are kept instead of asking pycaw for every session on every check: that built a fresh pile of
    COM objects a few times a second, and Python's garbage collector may free them on a different thread from
    the one that made them. Freeing a COM object from the wrong apartment corrupts the process heap, which is
    how Nova died twice (exit 0xC0000374 and 0xC0000409 inside ntdll).
    """
    if getattr(_audio, "meters", None) is not None and time.monotonic() - _audio.at < METER_REFRESH_S:
        return _audio.meters
    import os

    import comtypes
    from pycaw.pycaw import AudioUtilities, IAudioMeterInformation

    meters = []
    try:
        if not getattr(_audio, "com", False):
            comtypes.CoInitialize()  # once: this thread keeps its COM apartment for its whole life
            _audio.com = True
        me = os.getpid()
        for session in AudioUtilities.GetAllSessions():
            try:  # Nova's own voice doesn't count as media
                if session.Process is None or session.ProcessId == me or session.State != 1:
                    continue
                meters.append(session._ctl.QueryInterface(IAudioMeterInformation))
            except Exception:
                continue
    except Exception as e:
        log.info("audio sessions unavailable: %s", e)
    _audio.meters, _audio.at = meters, time.monotonic()
    return meters


def media_playing() -> bool:
    """True when another app (Spotify, YouTube in a browser, VLC...) is playing sound right now."""
    for meter in _meters():
        try:
            if meter.GetPeakValue() > 0.01:
                return True
        except Exception:  # that app closed: look the sessions up again next time
            _audio.meters = None
            return False
    return False


def play_pause() -> None:
    """Media play/pause key (works for Spotify, YouTube, VLC, Windows media)."""
    import ctypes

    VK_MEDIA_PLAY_PAUSE = 0xB3
    ctypes.windll.user32.keybd_event(VK_MEDIA_PLAY_PAUSE, 0, 0, 0)
    ctypes.windll.user32.keybd_event(VK_MEDIA_PLAY_PAUSE, 0, 2, 0)
