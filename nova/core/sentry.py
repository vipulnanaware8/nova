"""Camera guard: Nova notices who is at the PC (webcam, everything stays on this PC).

- Presence: greets the owner when they come back, locks Windows when nobody has been at the PC (no face AND
  no keyboard/mouse) for settings.camera_away_s. Never locks while a full-screen app (film, game) is in front.
- Intruder: when someone who isn't the owner is using the PC (or sitting at the lock screen) and the owner
  isn't in view, it saves their photo and sends it to the owner's WhatsApp / Telegram.

Faces: OpenCV YuNet (detector) + SFace (recognizer) models in %APPDATA%\\Nova\\models. The owner's face is a
few SFace feature vectors, DPAPI-encrypted with secure_store (never the photos). The camera is opened for a
moment every few seconds, not kept on, and skipped when another app is using it.
"""

from __future__ import annotations

import ctypes
import datetime as dt
import logging
import re
import threading
import time
import winreg
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from nova import secure_store
from nova.config import APP_DIR, MODELS_DIR, Settings

log = logging.getLogger("nova.sentry")

ACTIVE: "Sentry | None" = None

DETECTOR = MODELS_DIR / "face_detection_yunet_2023mar.onnx"
RECOGNIZER = MODELS_DIR / "face_recognition_sface_2021dec.onnx"
PROFILE = "face_owner"
MATCH = 0.40  # SFace cosine similarity: same person usually 0.5-0.8, others below 0.3 (OpenCV says 0.363)
BIG_FACE = 0.12  # face width / frame width: someone sitting at the PC, not walking past
ACTIVE_S = 20  # keyboard or mouse used this recently = somebody is at the PC
EVERY_S, EVERY_LOCKED_S = 4.0, 8.0
WELCOME_AFTER_S = 5 * 60  # greet only after a real absence
INTRUDER_HITS = 2  # stranger seen this many checks in a row
INTRUDER_COOLDOWN_S = 10 * 60
BLIND_LIFT_S = 30.0  # camera unreadable this long while curtained -> lift it rather than trap the user
INTRUDER_DIR = APP_DIR / "intruders"


def models_ready() -> bool:
    return DETECTOR.exists() and RECOGNIZER.exists()


# Face-login programs (Rohos Face Logon and friends) sign the user in at the Windows lock screen with the same
# webcam. Only one program can hold the camera, so Nova keeps away from it while the PC is locked.
FACE_LOGIN_APPS = re.compile(r"rohos|luxand|blink!|keylemon|face\s*logon|facial\s*login", re.I)
_login_app: tuple[float, str] = (0.0, "")


def face_login_app() -> str:
    """Name of an installed face-login program, or "" (looked up at most once a minute)."""
    global _login_app

    if time.monotonic() - _login_app[0] < 60:
        return _login_app[1]
    found = ""
    keys = [(winreg.HKEY_LOCAL_MACHINE, r"Software\Microsoft\Windows\CurrentVersion\Uninstall"),
            (winreg.HKEY_LOCAL_MACHINE, r"Software\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall"),
            (winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Uninstall")]
    for root, path in keys:
        try:
            with winreg.OpenKey(root, path) as k:
                for i in range(winreg.QueryInfoKey(k)[0]):
                    try:
                        with winreg.OpenKey(k, winreg.EnumKey(k, i)) as sub:
                            name = str(winreg.QueryValueEx(sub, "DisplayName")[0])
                    except OSError:
                        continue
                    if FACE_LOGIN_APPS.search(name):
                        found = name
                        break
        except OSError:
            continue
        if found:
            break
    _login_app = (time.monotonic(), found)
    return found


class Faces:
    """Detect faces in a frame and tell whether one is the owner."""

    def __init__(self):
        import cv2

        self.cv2 = cv2
        self.detector = cv2.FaceDetectorYN.create(str(DETECTOR), "", (640, 480), 0.8)
        self.recognizer = cv2.FaceRecognizerSF.create(str(RECOGNIZER), "")
        data = secure_store.load(PROFILE) or {}
        import numpy as np

        self.np = np
        self.owner = [np.array(f, dtype=np.float32) for f in data.get("features", [])]

    def detect(self, frame):
        h, w = frame.shape[:2]
        self.detector.setInputSize((w, h))
        _, faces = self.detector.detect(frame)
        return [] if faces is None else list(faces)

    def feature(self, frame, face):
        return self.recognizer.feature(self.recognizer.alignCrop(frame, face)).flatten()

    def score(self, feat) -> float:
        if not self.owner:
            return 0.0
        sims = [float(self.np.dot(feat, o) / (self.np.linalg.norm(feat) * self.np.linalg.norm(o) + 1e-9))
                for o in self.owner]
        return max(sims)

    def look(self, frame) -> list[dict]:
        """[{"owner": bool, "big": bool, "score": float}] for each face in the frame."""
        w = frame.shape[1]
        out = []
        for face in self.detect(frame):
            s = self.score(self.feature(frame, face)) if self.owner else 0.0
            out.append({"owner": s >= MATCH, "big": face[2] / w >= BIG_FACE, "score": round(s, 2)})
        return out


def grab_frame(warmup: int = 4):
    """One webcam picture, or None when there's no camera or another app is using it."""
    from nova.core.camera import Camera

    cap = Camera()
    try:
        if not cap.isOpened():
            return None
        frame = None
        for _ in range(warmup + 1):  # the first frames are dark while exposure settles
            ok, f = cap.read()
            if ok:
                frame = f
        return frame
    finally:
        cap.release()


def enroll(progress: Callable[[str], None] | None = None, seconds: float = 8.0) -> int:
    """Learn the owner's face: look at the camera for a few seconds. Returns how many samples were kept."""
    from nova.core.camera import Camera

    faces = Faces()
    cap = Camera()
    if not cap.isOpened():
        cap.release()
        raise RuntimeError("The camera isn't available (is another app using it?)")
    feats, end = [], time.monotonic() + seconds
    try:
        for _ in range(5):
            cap.read()
        while time.monotonic() < end and len(feats) < 15:
            ok, frame = cap.read()
            if not ok:
                time.sleep(0.05)
                continue
            found = faces.detect(frame)
            if len(found) == 1 and found[0][-1] >= 0.9:
                feats.append(faces.feature(frame, found[0]))
                if progress:
                    progress(f"Got {len(feats)} of 15… keep looking at the camera, move your head a little.")
                time.sleep(0.25)
    finally:
        cap.release()
    if len(feats) < 5:
        raise RuntimeError("I couldn't see your face clearly. Sit in good light, facing the camera, and try again.")
    secure_store.save(PROFILE, {"features": [f.tolist() for f in feats], "at": time.time()})
    return len(feats)


def forget() -> None:
    secure_store.delete(PROFILE)


def enrolled() -> bool:
    return bool((secure_store.load(PROFILE) or {}).get("features"))


def fullscreen_app() -> bool:
    """True when the window in front covers the whole screen (film, game, presentation)."""
    user32 = ctypes.windll.user32

    class RECT(ctypes.Structure):
        _fields_ = [("l", ctypes.c_long), ("t", ctypes.c_long), ("r", ctypes.c_long), ("b", ctypes.c_long)]

    hwnd = user32.GetForegroundWindow()
    if not hwnd or hwnd in (user32.GetDesktopWindow(), user32.GetShellWindow()):
        return False
    r = RECT()
    user32.GetWindowRect(hwnd, ctypes.byref(r))
    return (r.r - r.l) >= user32.GetSystemMetrics(0) and (r.b - r.t) >= user32.GetSystemMetrics(1)


@dataclass
class Presence:
    """What the camera guard believes, updated by observe(). Pure logic, so it can be tested."""
    present: bool = False
    last_seen: float = 0.0  # monotonic time the owner (or, without a face profile, anyone) was last seen
    away_since: float = 0.0
    stranger_hits: int = 0
    last_intruder: float = -1e9
    curtained: bool = False  # the privacy curtain is covering the screen
    blind_since: float = 0.0  # since when the camera couldn't be read while curtained (0 = it can)
    status: str = "starting"
    events: list = field(default_factory=list)


def observe(p: Presence, faces: list[dict] | None, *, idle: float, locked: bool, fullscreen: bool,
            has_profile: bool, away_s: float, lock_when_away: bool, intruder_on: bool, now: float,
            curtain: bool = False, curtain_lock_s: float = 600.0) -> list[str]:
    """One camera check. faces=None means no picture this time.
    Returns actions: "welcome", "curtain", "uncurtain", "lock", "intruder"."""
    actions: list[str] = []
    if faces is None:
        p.status = "camera busy"
        if p.curtained:  # never leave the user stuck behind a curtain a broken camera can't lift
            p.blind_since = p.blind_since or now
            if now - p.blind_since >= BLIND_LIFT_S:
                p.curtained, p.blind_since = False, 0.0
                actions.append("uncurtain")
        return actions
    p.blind_since = 0.0
    owner_here = any(f["owner"] for f in faces) if has_profile else bool(faces)
    stranger = has_profile and not owner_here and any(f["big"] for f in faces)
    if owner_here:
        if p.curtained:
            p.curtained = False
            actions.append("uncurtain")
        if not p.present and p.away_since and now - p.away_since >= WELCOME_AFTER_S and not locked:
            actions.append("welcome")
        p.present, p.last_seen, p.away_since, p.stranger_hits = True, now, 0.0, 0
        p.status = "you're here"
        return actions
    # someone else using the PC (keyboard/mouse in use) or sitting at the lock screen
    using = locked or idle < 15
    if stranger and using and intruder_on:
        p.stranger_hits += 1
        if p.stranger_hits >= INTRUDER_HITS and now - p.last_intruder >= INTRUDER_COOLDOWN_S:
            p.last_intruder = now
            actions.append("intruder")
        p.status = "stranger at the PC"
    else:
        p.stranger_hits = 0
    if locked:
        if p.present:
            p.present, p.away_since = False, now
        p.curtained = False  # Windows' own lock screen replaces the curtain
        p.status = p.status if stranger else "PC locked"
        return actions
    gone = now - p.last_seen
    if p.present and gone >= away_s and idle >= away_s and not fullscreen:
        p.present, p.away_since = False, now
        if curtain:
            p.curtained = True
            actions.append("curtain")
            p.status = "screen hidden"
        else:
            if lock_when_away:
                actions.append("lock")
            p.status = "away"
    elif not stranger:
        p.status = ("screen hidden" if p.curtained else "away") if not p.present else "you're here"
    if not p.present and not p.away_since:
        p.away_since = now
    # gone for a long time: hand over to Windows' real lock screen, which needs a fingerprint
    if p.curtained and p.away_since and now - p.away_since >= curtain_lock_s:
        p.curtained = False
        p.status = "locked (long absence)"
        actions.append("lock")
    return actions


def needs_camera(p: Presence, *, idle: float, locked: bool, has_profile: bool) -> bool:
    """Opening the webcam every few seconds is hard on the PC. While the keyboard or mouse is in use the owner is
    plainly here, unless a face profile lets the guard check who it is."""
    return has_profile or locked or p.curtained or not p.present or idle >= ACTIVE_S


class Sentry:
    def __init__(self, settings: Settings, announce: Callable[[str, bool], None],
                 send_photo: Callable[[str, str], bool] | None = None, greet: Callable[[], str] | None = None,
                 curtain: Callable[[bool], None] | None = None):
        """announce(text, speak); send_photo(caption, path) -> sent to WhatsApp/Telegram; greet() -> welcome text;
        curtain(True/False) raises or lifts the privacy curtain over the screen."""
        self.settings = settings
        self.announce = announce
        self.send_photo = send_photo
        self.greet = greet
        self.curtain = curtain
        self.state = Presence()
        self._stop = threading.Event()
        self._faces: Faces | None = None
        self.paused = False  # e.g. while the face is being set up

    @property
    def on(self) -> bool:
        return self.settings.camera_presence or self.settings.camera_intruder

    def start(self) -> None:
        threading.Thread(target=self._loop, name="sentry", daemon=True).start()

    def stop(self) -> None:
        self._stop.set()

    def reload(self) -> None:
        """The face profile changed."""
        self._faces = None

    def status_text(self) -> str:
        if not models_ready():
            return "camera guard: face models missing"
        if not self.on:
            return "camera guard off"
        if not enrolled():
            return "camera: " + self.state.status + " (set up your face for intruder alerts)"
        return "camera: " + self.state.status

    def _loop(self) -> None:
        from nova.core.guardian import idle_seconds, pc_locked

        while not self._stop.wait(EVERY_S):
            if not self.on or self.paused or not models_ready():
                continue
            try:
                locked = pc_locked()
                if locked and face_login_app():
                    # a face-login program is signing the user in at the lock screen: leave it the camera
                    self.state.status = "camera left to " + face_login_app()
                    if self._stop.wait(EVERY_LOCKED_S - EVERY_S):
                        return
                    continue
                if locked and self._stop.wait(EVERY_LOCKED_S - EVERY_S):
                    return
                if self._faces is None:
                    self._faces = Faces()
                idle = idle_seconds()
                if not needs_camera(self.state, idle=idle, locked=locked, has_profile=bool(self._faces.owner)):
                    self.state.last_seen = time.monotonic()
                    continue
                frame = grab_frame()
                faces = self._faces.look(frame) if frame is not None else None
                curtain_on = self.settings.camera_presence and self.settings.camera_curtain and self.curtain is not None
                actions = observe(self.state, faces, idle=idle, locked=locked,
                                  # the curtain is itself a full-screen window; don't mistake it for a film
                                  fullscreen=fullscreen_app() and not self.state.curtained,
                                  has_profile=bool(self._faces.owner),
                                  away_s=self.settings.camera_away_s,
                                  lock_when_away=self.settings.camera_presence and self.settings.camera_lock_when_away,
                                  intruder_on=self.settings.camera_intruder, now=time.monotonic(),
                                  curtain=curtain_on,
                                  curtain_lock_s=self.settings.curtain_lock_after_min * 60)
                for action in actions:
                    self._act(action, frame)
            except Exception:
                log.exception("camera check failed")
                self._stop.wait(30)

    def dismiss_curtain(self) -> None:
        """The user pressed Esc behind the curtain: they are obviously here, so don't raise it again at once."""
        p = self.state
        p.curtained, p.blind_since = False, 0.0
        p.present, p.last_seen, p.away_since = True, time.monotonic(), 0.0
        p.status = "you're here"

    def _act(self, action: str, frame) -> None:
        if action == "curtain":
            log.info("nobody at the PC: hiding the screen")
            self.curtain(True)
        elif action == "uncurtain":
            log.info("you're back: lifting the curtain")
            self.curtain(False)
        elif action == "lock":
            log.info("nobody at the PC: locking")
            if self.curtain:
                self.curtain(False)  # Windows' lock screen takes over
            ctypes.windll.user32.LockWorkStation()
        elif action == "welcome" and self.settings.camera_presence:
            text = self.greet() if self.greet else "Welcome back."
            self.announce(text, True)
        elif action == "intruder":
            path = save_photo(frame)
            when = dt.datetime.now().strftime("%H:%M")
            text = f"Someone I don't recognise is using your PC ({when}). Photo saved: {path}"
            log.warning("intruder: %s", path)
            self.announce("🛡️ " + text, False)  # silent: don't tip them off
            if self.send_photo:
                try:
                    self.send_photo(f"🛡️ Nova: someone I don't recognise is at your PC ({when}).", str(path))
                except Exception:
                    log.exception("intruder photo not sent")


def save_photo(frame) -> Path:
    import cv2

    INTRUDER_DIR.mkdir(parents=True, exist_ok=True)
    path = INTRUDER_DIR / f"intruder {dt.datetime.now():%Y-%m-%d %H-%M-%S}.jpg"
    ok, buf = cv2.imencode(".jpg", frame)
    if ok:
        path.write_bytes(buf.tobytes())  # cv2.imwrite can't handle every Windows path
    return path
