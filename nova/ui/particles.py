"""Particle core: about 20,000 glowing particles drawn by the graphics card.

A ball of particles with orbit rings around it replaces the painted orb. Every particle's movement is worked
out in the vertex shader from a handful of numbers (time, voice level, state), so Python only sends those numbers
and the processor stays free. The picture is rendered off-screen and handed to QPainter, because a live OpenGL
widget would switch Nova's whole translucent window to OpenGL.

`renderer()` returns None when OpenGL doesn't work; callers then paint the simple orb instead.
"""

from __future__ import annotations

import ctypes
import logging
import math
import random
import sys
import time

import numpy as np
from PySide6.QtCore import QPoint, QPointF, QRectF, QSize, Qt, QTimer
from PySide6.QtGui import (
    QGuiApplication, QImage, QOffscreenSurface, QOpenGLContext, QPainter, QSurfaceFormat, QVector2D, QVector3D,
)
from PySide6.QtOpenGL import QOpenGLBuffer, QOpenGLFramebufferObject, QOpenGLShader, QOpenGLShaderProgram
from PySide6.QtWidgets import QWidget

log = logging.getLogger("nova.particles")

PIXEL_PACK = 0x88EB  # GL_PIXEL_PACK_BUFFER
CORE, RING, DUST = 13000, 1500, 500
ORBITS = [(1.42, 0.35, 0.0, 0.9), (1.62, -0.60, 1.1, -0.7), (1.84, 0.50, 2.3, 0.5)]  # radius, tilt, turn, speed

VERTEX = """
#version 120
attribute vec4 a;   // core: direction, 0    ring: angle 0..1, jitter, orbit turn, 1    dust: x, y, z, 2
attribute vec4 b;   // random x, y, z, w     ring: radius, tilt, speed, random
uniform vec2 uSize, uCenter;
uniform float uScale, uTime, uSpin, uEnergy, uSwirl, uForm, uBlast, uAlpha, uLight, uPoint;
uniform vec3 uColA, uColB;
varying vec4 vColor;

vec3 hash(vec3 p) {
  p = vec3(dot(p, vec3(127.1, 311.7, 74.7)), dot(p, vec3(269.5, 183.3, 246.1)), dot(p, vec3(113.5, 271.9, 124.6)));
  return fract(sin(p) * 43758.5453) * 2.0 - 1.0;
}
float noise(vec3 p) {
  vec3 i = floor(p), f = fract(p), u = f * f * (3.0 - 2.0 * f);
  return mix(
    mix(mix(dot(hash(i), f), dot(hash(i + vec3(1,0,0)), f - vec3(1,0,0)), u.x),
        mix(dot(hash(i + vec3(0,1,0)), f - vec3(0,1,0)), dot(hash(i + vec3(1,1,0)), f - vec3(1,1,0)), u.x), u.y),
    mix(mix(dot(hash(i + vec3(0,0,1)), f - vec3(0,0,1)), dot(hash(i + vec3(1,0,1)), f - vec3(1,0,1)), u.x),
        mix(dot(hash(i + vec3(0,1,1)), f - vec3(0,1,1)), dot(hash(i + vec3(1,1,1)), f - vec3(1,1,1)), u.x), u.y), u.z);
}
mat2 rot(float t) { float c = cos(t), s = sin(t); return mat2(c, -s, s, c); }

void main() {
  vec3 p, color;
  float alpha, size;
  if (a.w < 0.5) {
    float big = noise(a.xyz * 1.9 + uTime * 0.35);
    float fine = noise(a.xyz * 5.0 + uTime * 1.1);
    float shell = mix(1.0, 0.35 + 0.6 * b.w, step(0.72, fract(b.w * 7.0)));  // some fill the inside
    p = a.xyz * shell * (1.0 + big * (0.16 + uEnergy * 0.55) + fine * uEnergy * 0.30);
    p.xz = rot(uSpin * (0.35 + uSwirl * (1.0 - a.y * a.y) * 1.8)) * p.xz;
    color = mix(uColA, uColB, clamp(0.5 + big * 1.6 - a.y * 0.35, 0.0, 1.0));
    color = mix(color, vec3(1.0), clamp(fine * 0.8 + uEnergy * 0.25, 0.0, 0.6) * (1.0 - uLight));
    alpha = 0.34 + 0.5 * b.w;
    size = 0.8 + b.w * 0.9;
  } else if (a.w < 1.5) {
    float angle = a.x * 6.2831853;
    float g = fract((uSpin * b.z - angle * sign(b.z)) / 6.2831853);
    float tail = exp(-g * 9.0);                                    // a comet runs along each orbit
    p = vec3(cos(angle), a.y * 0.02, sin(angle)) * b.x;
    p.yz = rot(b.y) * p.yz;
    p.xz = rot(a.z + uSpin * 0.06) * p.xz;
    color = mix(uColB, mix(uColA, vec3(1.0), 0.6 * (1.0 - uLight)), tail);
    alpha = 0.13 + tail * 0.9;
    size = 0.7 + tail * 1.5;
  } else {
    p = a.xyz * (2.3 + 0.3 * sin(uTime * 0.2 + b.x * 40.0));
    p.xz = rot(uSpin * 0.05) * p.xz;
    color = mix(uColA, uColB, step(0.5, b.w));
    alpha = 0.16 + 0.16 * sin(uTime * (0.6 + b.w) + b.x * 40.0);
    size = 0.8 + b.w;
  }
  p.yz = rot(-0.32) * p.yz;
  float depth = 4.6 / (4.6 - p.z);
  vec2 at = uCenter + p.xy * uScale * depth;
  float fog = clamp(0.66 + p.z * 0.34, 0.2, 1.2);

  if (uForm < 0.999) {   // clap: thrown out over the whole screen, then drawn back into the core
    float late = fract(b.w * 13.7);
    float k = clamp(uForm * 1.7 - late * 0.7, 0.0, 1.0);
    k = k * k * (3.0 - 2.0 * k);
    float turn = (1.0 - k) * (0.8 + late) * 1.6;
    bool ring = a.w > 0.5 && a.w < 1.5;
    vec2 far = max(uSize.x, uSize.y) * 1.25 * (ring ? vec2(a.x - 0.5, a.y) : b.xy);
    vec2 burst = uSize * 0.5 + rot(turn * 0.35) * far * (1.0 - exp(-uBlast * (2.5 + 5.0 * late)));
    at = mix(burst, at, k);
    size = mix(size * 1.7, size, k);
    alpha = mix(0.55 + 0.45 * late, alpha, k);
    fog = mix(1.0, fog, k);
  }
  gl_Position = vec4((at / uSize * 2.0 - 1.0) * vec2(1.0, -1.0), 0.0, 1.0);  // upside down = QImage row order
  gl_PointSize = max(1.5, size * uPoint * (uForm < 0.999 ? 1.0 : depth));
  vColor = vec4(color, alpha * fog * uAlpha);
}
"""

FRAGMENT = """
#version 120
varying vec4 vColor;
uniform float uLight;
void main() {
  float d = length(gl_PointCoord - 0.5) * 2.0;
  float a = smoothstep(1.0, 0.0, d);
  a = mix(a * a, a, uLight) * vColor.a;
  gl_FragColor = vec4(vColor.rgb * a, a);
}
"""

# state -> (energy, spin speed, swirl, colour A, colour B); the voice level is added to the energy
STATES = {
    "idle": (0.05, 0.35, 0.05, (0.39, 0.82, 1.00), (0.42, 0.40, 0.95)),
    "listening": (0.16, 0.60, 0.10, (0.39, 0.90, 1.00), (0.30, 0.50, 1.00)),
    "thinking": (0.22, 1.70, 0.55, (0.80, 0.45, 1.00), (0.40, 0.40, 1.00)),
    "speaking": (0.12, 0.70, 0.12, (0.25, 0.95, 0.60), (0.35, 0.75, 1.00)),
}
_LIGHT = {  # deeper colours, because light on white can't glow
    "idle": ((0.00, 0.52, 0.85), (0.33, 0.30, 0.86)),
    "listening": ((0.00, 0.55, 0.90), (0.12, 0.30, 0.90)),
    "thinking": ((0.62, 0.20, 0.85), (0.30, 0.28, 0.90)),
    "speaking": ((0.00, 0.62, 0.35), (0.00, 0.45, 0.85)),
}


class Motion:
    """Eases one core between states, so changes glide instead of jumping."""

    def __init__(self):
        self.energy = self.swirl = 0.0
        self.speed = 0.35
        self.spin = random.random() * 6
        self.a, self.b = np.array(STATES["idle"][3]), np.array(STATES["idle"][4])
        self.time = random.random() * 50
        self._last = time.monotonic()

    def step(self, state: str, level: float, light: bool) -> None:
        now = time.monotonic()
        dt = min(0.1, now - self._last)  # hidden for a while: carry on, don't jump
        self._last = now
        energy, speed, swirl, a, b = STATES.get(state, STATES["idle"])
        if light:
            a, b = _LIGHT.get(state, _LIGHT["idle"])
        energy += 0.75 * max(0.0, min(1.0, level))
        fast, slow = 1 - math.exp(-dt * 14), 1 - math.exp(-dt * 4)
        self.energy += (energy - self.energy) * (fast if energy > self.energy else slow)
        self.speed += (speed - self.speed) * slow
        self.swirl += (swirl - self.swirl) * slow
        self.a = self.a + (np.array(a) - self.a) * slow
        self.b = self.b + (np.array(b) - self.b) * slow
        self.spin += self.speed * dt
        self.time += dt


def _geometry() -> np.ndarray:
    rng = np.random.default_rng(7)
    i = np.arange(CORE)
    y = 1 - 2 * (i + 0.5) / CORE
    r, t = np.sqrt(1 - y * y), i * 2.39996323  # golden angle: evenly spread over a ball
    noise = rng.random((CORE, 4)) - [0.5, 0.5, 0.5, 0]
    parts = [np.column_stack([r * np.cos(t), y, r * np.sin(t), np.zeros(CORE), noise])]
    one = np.ones(RING)
    for radius, tilt, turn, speed in ORBITS:
        parts.append(np.column_stack([rng.random(RING), rng.random(RING) - 0.5, turn * one, one,
                                      radius * one, tilt * one, speed * one, rng.random(RING)]))
    d = rng.random((DUST, 3)) * 2 - 1
    parts.append(np.column_stack([d, 2 * np.ones(DUST), rng.random((DUST, 4)) - [0.5, 0.5, 0.5, 0]]))
    return np.concatenate(parts).astype(np.float32)


class _Stream:
    """Framebuffer and read-back buffers of one core."""

    def __init__(self, size: tuple[int, int], fbo: QOpenGLFramebufferObject):
        self.size, self.fbo = size, fbo
        self.buffers = (ctypes.c_uint * 2)()
        self.turn, self.last = 0, 0.0


class Renderer:
    """Draws cores into transparent images. One per app, GUI thread only."""

    def __init__(self):
        fmt = QSurfaceFormat()
        fmt.setRenderableType(QSurfaceFormat.RenderableType.OpenGL)
        self.context = QOpenGLContext()
        self.context.setFormat(fmt)
        if not self.context.create():
            raise RuntimeError("no OpenGL context")
        self.surface = QOffscreenSurface()
        self.surface.setFormat(self.context.format())
        self.surface.create()
        self._current()
        self.gl = self.context.functions()
        c_int, uint, ptr = ctypes.c_int, ctypes.c_uint, ctypes.c_void_p
        self._read = self._function(b"glReadPixels", None, c_int, c_int, c_int, c_int, uint, uint, ptr)
        self._gen = self._function(b"glGenBuffers", None, c_int, ptr)
        self._delete = self._function(b"glDeleteBuffers", None, c_int, ptr)
        self._bind = self._function(b"glBindBuffer", None, uint, uint)
        self._data = self._function(b"glBufferData", None, uint, ctypes.c_ssize_t, ptr, uint)
        self._map = self._function(b"glMapBuffer", ptr, uint, uint)
        self._unmap = self._function(b"glUnmapBuffer", ctypes.c_ubyte, uint)
        self.name = str(self.gl.glGetString(0x1F01))  # GL_RENDERER
        self.program = QOpenGLShaderProgram()
        for kind, source in ((QOpenGLShader.ShaderTypeBit.Vertex, VERTEX),
                             (QOpenGLShader.ShaderTypeBit.Fragment, FRAGMENT)):
            if not self.program.addShaderFromSourceCode(kind, source.strip()):
                raise RuntimeError("shader: " + self.program.log())
        self.program.bindAttributeLocation("a", 0)
        self.program.bindAttributeLocation("b", 1)
        if not self.program.link():
            raise RuntimeError("shader link: " + self.program.log())
        data = _geometry()
        self.count = len(data)
        self.buffer = QOpenGLBuffer()
        self.buffer.create()
        self.buffer.bind()
        self.buffer.allocate(data.tobytes(), data.nbytes)
        self.buffer.release()
        self._streams: dict[int, _Stream] = {}  # one per core on screen
        self.context.doneCurrent()

    def _function(self, name: bytes, result, *args):
        address = self.context.getProcAddress(name)
        if not address:
            raise RuntimeError(f"OpenGL has no {name.decode()}")
        return getattr(ctypes, "WINFUNCTYPE", ctypes.CFUNCTYPE)(result, *args)(int(address))

    def _stream(self, motion: Motion, w: int, h: int) -> _Stream:
        s = self._streams.get(id(motion))
        if s is not None and s.size != (w, h):
            self._drop(id(motion))
            s = None
        if s is None:
            s = _Stream((w, h), QOpenGLFramebufferObject(QSize(w, h)))
            self._gen(2, s.buffers)
            for b in s.buffers:
                self._bind(PIXEL_PACK, b)
                self._data(PIXEL_PACK, w * h * 4, None, 0x88E1)  # GL_STREAM_READ
            self._bind(PIXEL_PACK, 0)
            self._streams[id(motion)] = s
        return s

    def _drop(self, key: int) -> None:
        s = self._streams.pop(key, None)
        if s is not None:
            self._delete(2, s.buffers)
            s.fbo = None

    def forget(self, motion: Motion) -> None:
        """This core isn't on the screen any more: free its graphics memory."""
        if id(motion) in self._streams:
            self._current()
            self._drop(id(motion))
            self.context.doneCurrent()

    def _fetch(self, s: _Stream) -> QImage:
        """Copy the picture out through two buffers in turn. Waiting for this frame takes 7 ms at the size of the
        Home page; taking the previous one, which is ready by now, takes 1.5 ms."""
        w, h = s.size
        now = time.monotonic()
        fresh = now - s.last > 0.25  # nothing recent to show
        s.last, s.turn = now, 1 - s.turn
        self._bind(PIXEL_PACK, s.buffers[s.turn])
        self._read(0, 0, w, h, 0x80E1, 0x8367, None)  # BGRA, the byte order of ARGB32
        self._bind(PIXEL_PACK, s.buffers[s.turn if fresh else 1 - s.turn])
        image = QImage(w, h, QImage.Format.Format_ARGB32_Premultiplied)
        source = self._map(PIXEL_PACK, 0x88B8)  # GL_READ_ONLY
        if not source:
            self._bind(PIXEL_PACK, 0)
            raise RuntimeError("OpenGL can't read the picture back")
        ctypes.memmove(ctypes.addressof(ctypes.c_char.from_buffer(image.bits())), source, w * h * 4)
        self._unmap(PIXEL_PACK)
        self._bind(PIXEL_PACK, 0)
        return image

    def _current(self) -> None:
        if not self.context.makeCurrent(self.surface):
            raise RuntimeError("OpenGL context lost")

    def render(self, size: QSize, center: QPointF, scale: float, motion: Motion, light: bool = False,
               form: float = 1.0, blast: float = 0.0, alpha: float = 1.0, point: float = 0.0) -> QImage:
        """`center` and `scale` (the core's radius) are in pixels of the image, origin top left."""
        self._current()
        try:
            w, h = size.width(), size.height()
            stream = self._stream(motion, w, h)
            if not stream.fbo.bind():
                raise RuntimeError("OpenGL framebuffer unavailable")
            gl, p = self.gl, self.program
            gl.glViewport(0, 0, w, h)
            gl.glClearColor(0, 0, 0, 0)
            gl.glClear(0x4000)
            gl.glEnable(0x8642)  # GL_PROGRAM_POINT_SIZE
            gl.glEnable(0x8861)  # GL_POINT_SPRITE
            gl.glDisable(0x0B71)
            gl.glEnable(0x0BE2)
            gl.glBlendFunc(1, 0x0303 if light else 1)  # dark: light adds up; light theme: paint over
            p.bind()
            p.setUniformValue("uSize", QVector2D(w, h))
            p.setUniformValue("uCenter", QVector2D(center.x(), h - center.y()))
            for name, value in (("uScale", scale), ("uTime", motion.time % 3600), ("uSpin", motion.spin),
                                ("uEnergy", motion.energy), ("uSwirl", motion.swirl), ("uForm", form),
                                ("uBlast", blast), ("uAlpha", alpha), ("uLight", 1.0 if light else 0.0),
                                ("uPoint", max(1.4, point or scale * 0.021))):
                p.setUniformValue1f(name, float(value))
            p.setUniformValue("uColA", QVector3D(*map(float, motion.a)))
            p.setUniformValue("uColB", QVector3D(*map(float, motion.b)))
            self.buffer.bind()
            for loc in (0, 1):
                p.enableAttributeArray(loc)
                p.setAttributeBuffer(loc, 0x1406, loc * 16, 4, 32)
            gl.glDrawArrays(0, 0, self.count)
            self.buffer.release()
            p.release()
            image = self._fetch(stream)
            stream.fbo.release()
            return image
        finally:
            self.context.doneCurrent()


_renderer: Renderer | None = None
_failed = False
enabled = True  # setting "particles"


def renderer() -> Renderer | None:
    global _renderer, _failed
    if not enabled or _failed:
        return None
    if _renderer is None:
        try:
            _renderer = Renderer()
            log.info("particles on %s", _renderer.name)
        except Exception as e:
            fail(e)
    return _renderer


def release(motion: Motion) -> None:
    if _renderer is not None:
        _renderer.forget(motion)


def fail(error: Exception) -> None:
    """Something is wrong with the graphics driver: use the simple orb until Nova restarts."""
    global _renderer, _failed
    _renderer, _failed = None, True
    log.warning("particles off, using the simple orb: %s", error)


def reduced_motion() -> bool:
    """Windows › Accessibility › Visual effects › Animation effects is off."""
    if sys.platform != "win32":
        return False
    on = ctypes.c_int(1)
    ctypes.windll.user32.SystemParametersInfoW(0x1042, 0, ctypes.byref(on), 0)
    return not on.value


class ClapBurst(QWidget):
    """Full-screen, click-through: particles fly out over the screen and gather into the orb."""

    SECONDS = 1.5

    def __init__(self):
        super().__init__(None, Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint
                         | Qt.WindowType.Tool | Qt.WindowType.WindowTransparentForInput
                         | Qt.WindowType.WindowDoesNotAcceptFocus)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.motion = Motion()
        self.target, self.radius = QPointF(), 50.0
        self._t0 = 0.0
        self._timer = QTimer(self, interval=16, timeout=self._tick)
        self._timer.setTimerType(Qt.TimerType.PreciseTimer)

    def play(self, target: QPoint, radius: float) -> bool:
        """`target` = centre of the orb on the screen, `radius` = its size. False if it can't be shown."""
        if reduced_motion() or renderer() is None:
            return False
        geo = QGuiApplication.primaryScreen().geometry()
        self.setGeometry(geo)
        self.target, self.radius = QPointF(target - geo.topLeft()), radius
        self._t0 = time.monotonic()
        self.show()
        self.raise_()
        self._timer.start()
        return True

    def _tick(self) -> None:
        if time.monotonic() - self._t0 >= self.SECONDS:
            self._timer.stop()
            self.hide()
            release(self.motion)
        else:
            self.update()

    def paintEvent(self, _e) -> None:
        r = renderer()
        if r is None:
            return
        t = min(1.0, (time.monotonic() - self._t0) / self.SECONDS)
        self.motion.step("listening", 0.3, False)
        form = max(0.0, (t - 0.28) / 0.60)
        alpha = min(1.0, t / 0.04) * min(1.0, (1 - t) / 0.12)
        try:
            image = r.render(self.size(), self.target, self.radius, self.motion, form=min(0.998, form),
                             blast=t * self.SECONDS, alpha=alpha,
                             point=self.height() * (0.0042 - 0.0030 * form))
        except Exception as e:
            fail(e)
            return
        p = QPainter(self)
        p.drawImage(QRectF(self.rect()), image)
        p.end()
