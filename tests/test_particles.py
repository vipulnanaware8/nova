"""Particle core and double clap: what counts as a clap, when it wakes Nova, and the fallback without a graphics card."""

import numpy as np
import pytest

from nova.config import Settings
from nova.voice import engine
from nova.voice.claps import RATE, ClapDetector

RNG = np.random.default_rng(3)


def bang(peak=0.6, tau=0.008, low=800, high=6000, n=4800):
    """A burst of noise between two frequencies that dies away with time constant tau."""
    f = np.fft.rfft(RNG.normal(size=n))
    hz = np.fft.rfftfreq(n, 1 / RATE)
    f[(hz < low) | (hz > high)] = 0
    x = np.fft.irfft(f, n) * np.exp(-np.arange(n) / RATE / tau)
    return x / np.abs(x).max() * peak


def sound(*events, seconds=3.0, noise=0.003):
    x = RNG.normal(size=int(seconds * RATE)) * noise
    for at, b in events:
        i = int(at * RATE)
        x[i:i + len(b)] += b[:len(x) - i]
    pcm = (np.clip(x, -1, 1) * 32767).astype("<i2")
    return [pcm[i:i + engine.BLOCK].tobytes() for i in range(0, len(pcm), engine.BLOCK)]


def hits(blocks):
    d = ClapDetector()
    return sum(d.feed(b) for b in blocks)


@pytest.mark.parametrize("gap", [0.18, 0.3, 0.45, 0.6])
def test_double_clap_is_heard_once(gap):
    assert hits(sound((1, bang()), (1 + gap, bang(0.45)))) == 1


@pytest.mark.parametrize("events", [
    [(1, bang())],                                                               # one clap
    [(1 + i * 0.25, bang()) for i in range(6)],                                  # applause
    [(1, bang()), (1.9, bang())],                                                # too far apart
    [(1, bang(low=60, high=400, tau=0.02)), (1.3, bang(low=60, high=400, tau=0.02))],  # knocking on the desk
    [(1, bang(tau=0.1)), (1.5, bang(tau=0.1))],                                  # coughs
    [(0.5 + i * 0.17, bang(0.05 + 0.02 * (i % 6), 0.003, 1000, 7500)) for i in range(12)],  # typing
], ids=["single", "applause", "slow", "knock", "cough", "typing"])
def test_other_sounds_are_not_a_double_clap(events):
    assert hits(sound(*events, seconds=4)) == 0


def make_engine(busy=False, **settings):
    s = Settings()
    for k, v in settings.items():
        setattr(s, k, v)
    calls = []
    v = engine.VoiceEngine(s, lambda *a: None, lambda: None, lambda st: None, lambda l: None, lambda: busy,
                           on_clap=lambda: calls.append("clap"))
    v._record = lambda mode, first=None: calls.append(mode)
    return v, calls


def run_loop(v, blocks):
    for b in blocks:
        v._q.put(b)
    get = v._q.get

    def feed(timeout=None):
        if v._q.empty():
            v._running = False
            raise engine.queue.Empty
        return get(timeout=timeout)

    v._q.get = feed
    v._running = True
    v._loop()


CLAPS = [(1, bang()), (1.3, bang())]


def test_double_clap_starts_listening_even_without_the_wake_word():
    v, calls = make_engine()
    assert v._recognizer is None
    run_loop(v, sound(*CLAPS))
    assert calls == ["clap", engine.RECORD]


@pytest.mark.parametrize("options", [{"clap_wake": False}, {"busy": True}])
def test_claps_are_ignored_when_off_or_busy(options):
    v, calls = make_engine(**options)
    run_loop(v, sound(*CLAPS))
    assert calls == []


@pytest.fixture(scope="module")
def app():
    from PySide6.QtWidgets import QApplication

    return QApplication.instance() or QApplication([])


@pytest.fixture
def particles(monkeypatch):
    from nova.ui import particles

    monkeypatch.setattr(particles, "_failed", False)
    monkeypatch.setattr(particles, "_renderer", None)
    return particles


def painted(orb):
    image = orb.grab().toImage()
    return len({image.pixel(x, image.height() // 2) for x in range(image.width())}) > 10


def test_orb_is_still_drawn_without_opengl(app, particles, monkeypatch):
    from nova.ui.widgets import VoiceOrb

    class Broken:
        def __init__(self):
            raise RuntimeError("no OpenGL context")

    monkeypatch.setattr(particles, "Renderer", Broken)
    assert painted(VoiceOrb(150))
    assert particles._failed and not particles.ClapBurst().play(app.primaryScreen().geometry().center(), 40)


def test_graphics_driver_failing_later_falls_back_to_the_simple_orb(app, particles, monkeypatch):
    from nova.ui.widgets import VoiceOrb

    class Dying:
        name = "test"

        def render(self, *a, **k):
            raise RuntimeError("OpenGL context lost")

    monkeypatch.setattr(particles, "Renderer", Dying)
    assert painted(VoiceOrb(150))
    assert particles.renderer() is None


def test_particles_can_be_switched_off(app, particles, monkeypatch):
    monkeypatch.setattr(particles, "enabled", False)
    monkeypatch.setattr(particles, "Renderer", None)  # would raise if used
    assert particles.renderer() is None and not particles._failed


def test_orb_animation_runs_only_while_visible(app, particles, monkeypatch):
    from nova.ui.widgets import VoiceOrb

    monkeypatch.setattr(particles, "enabled", False)
    orb = VoiceOrb(100)
    assert not orb._timer.isActive()
    orb.show()
    assert orb._timer.isActive()
    orb.hide()
    assert not orb._timer.isActive()


def test_core_is_rendered_and_two_cores_do_not_mix(app, particles):
    from PySide6.QtCore import QPointF, QSize

    r = particles.renderer()
    if r is None:
        pytest.skip("no OpenGL here")
    a, b = particles.Motion(), particles.Motion()
    size = QSize(120, 120)

    def ink(motion, y):
        image = r.render(size, QPointF(60, y), 15, motion)
        rows = np.frombuffer(image.constBits(), np.uint8).reshape(120, 120, 4)[..., 3].sum(axis=1)
        return rows[:60].sum() > rows[60:].sum()  # True = drawn in the top half

    for _ in range(3):
        assert ink(a, 30) and not ink(b, 90)
    r.forget(a)
    r.forget(b)
    assert not r._streams


@pytest.mark.parametrize("wake, clap, text", [
    (True, True, "Say “Hey Zara”, clap twice or tap the core to talk"),
    (False, True, "Clap twice or tap the core to talk"),
    (False, False, "Tap the core to talk"),
])
def test_home_hint_names_only_what_is_switched_on(wake, clap, text):
    from types import SimpleNamespace

    from nova.ui.mainwindow import MainWindow

    s = SimpleNamespace(assistant_name="Zara", wake_word_enabled=wake, clap_wake=clap)
    assert MainWindow._wake_hint(SimpleNamespace(settings=s)) == text


def test_clap_burst_gathers_where_the_orb_appears(app):
    from types import SimpleNamespace

    from PySide6.QtCore import QPoint

    from nova.app import Controller
    from nova.ui.orb import SIZE, OrbOverlay

    played = []
    orb = OrbOverlay()
    me = SimpleNamespace(orb=orb, clap_burst=SimpleNamespace(play=lambda at, radius: played.append((at, radius))))
    Controller._clap(me)
    at, radius = played[0]
    assert (at - orb.geometry().topLeft() - QPoint(SIZE // 2, SIZE // 2)).manhattanLength() <= 2
    assert 0 < radius < SIZE / 2
