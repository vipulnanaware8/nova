"""Double-clap detector: two claps wake Nova, like saying "Hey Nova".

Loudness alone would also fire on doors, coughs and typing, so a sound only counts as a clap when it
- jumps far above the room within 5 ms,
- is mostly high-frequency (a door or a thump on the desk is low),
- has died away again 60-110 ms later (speech, coughs and music carry on).
Two of them, equally loud, 0.14-0.65 s apart, with silence before and no third one after (applause), wake Nova.
Everything runs on 5 ms frames of the 16 kHz microphone stream Nova already has open.
"""

from __future__ import annotations

import numpy as np

RATE = 16000
FRAME = 80  # 5 ms
FRAME_S = FRAME / RATE
MIN_PEAK = 0.14     # loudest sample of the clap (1.0 = full scale)
WEAK_PEAK = 0.02    # quieter knocks (typing, mouse) aren't claps, but show that this isn't a lone double clap
JUMP = 5.0          # times louder than the 50 ms before
MIN_HF = 0.35       # energy left after a first difference; claps ~0.5-1.5, thumps < 0.1, vowels < 0.2
MAX_TAIL = 0.30     # level 60-110 ms later, relative to the clap
MIN_GAP, MAX_GAP = 0.14, 0.65
MAX_LOUDNESS_RATIO = 4.0
QUIET_BEFORE = 0.9  # no other bang this long before the first clap
COOLDOWN = 2.5

_ATTACK = 4                 # frames that make up the clap itself (20 ms)
_TAIL = (12, 22)            # frames checked for the decay
_HISTORY = 10               # frames of background before the onset


class ClapDetector:
    def __init__(self):
        self.reset()

    def reset(self) -> None:
        """Forget everything heard so far (the stream had a gap)."""
        self._rest = np.zeros(0, dtype=np.float32)
        self._last = 0.0                      # previous sample, for the first difference
        self._rms: list[float] = []           # per frame
        self._hf: list[float] = []
        self._peak: list[float] = []
        self._base = 0                        # frame number of _rms[0]
        self._next = _HISTORY                 # next frame to judge as an onset
        self._bangs: list[tuple[int, float, bool]] = []  # (frame, peak, is_clap)
        self._quiet_until = 0

    def feed(self, block: bytes) -> bool:
        """Add microphone audio (16-bit mono). True once, shortly after a double clap."""
        x = np.concatenate([self._rest, np.frombuffer(block, dtype=np.int16).astype(np.float32) / 32768.0])
        n = len(x) // FRAME
        self._rest = x[n * FRAME:].copy()
        if n == 0:
            return False
        x = x[:n * FRAME]
        diff = np.diff(x, prepend=self._last)
        self._last = float(x[-1])
        frames = x.reshape(n, FRAME)
        power = np.mean(frames * frames, axis=1)
        self._rms += np.sqrt(power).tolist()
        self._hf += np.mean(diff.reshape(n, FRAME) ** 2, axis=1).tolist()
        self._peak += np.max(np.abs(frames), axis=1).tolist()

        end = self._base + len(self._rms)
        while self._next + _TAIL[1] <= end:
            self._next += self._judge(self._next - self._base)
        hit = self._double(end - _TAIL[1])
        drop = max(0, self._next - _HISTORY - self._base)
        del self._rms[:drop], self._hf[:drop], self._peak[:drop]
        self._base += drop
        return hit

    def _judge(self, i: int) -> int:
        """Is there a bang at local frame i? Returns how many frames to move on."""
        before = float(np.mean(self._rms[i - _HISTORY:i - 1]))
        if self._peak[i] < WEAK_PEAK or self._rms[i] < JUMP * max(before, 0.002):
            return 1
        attack = slice(i, i + _ATTACK)
        level = max(self._rms[attack])
        energy = sum(r * r for r in self._rms[attack])
        bright = sum(self._hf[attack]) / max(energy, 1e-9)
        tail = float(np.mean(self._rms[i + _TAIL[0]:i + _TAIL[1]])) / level
        peak = max(self._peak[attack])
        self._bangs.append((self._base + i, peak, peak >= MIN_PEAK and bright >= MIN_HF and tail <= MAX_TAIL))
        return _TAIL[0]  # the same clap (and its echo) isn't counted twice

    def _double(self, now: int) -> bool:
        """`now` = the last frame that has been fully judged."""
        self._bangs = [b for b in self._bangs if (now - b[0]) * FRAME_S < 3.0]
        if len(self._bangs) < 2:
            return False
        first, second = self._bangs[-2:]
        gap = (second[0] - first[0]) * FRAME_S
        if (now - second[0]) * FRAME_S < max(0.3, gap * 1.15):
            return False  # wait: a third clap would make it applause
        if second[0] < self._quiet_until or not (first[2] and second[2]) or not MIN_GAP <= gap <= MAX_GAP:
            return False
        if max(first[1], second[1]) > MAX_LOUDNESS_RATIO * min(first[1], second[1]):
            return False
        if len(self._bangs) > 2 and (first[0] - self._bangs[-3][0]) * FRAME_S < QUIET_BEFORE:
            return False
        self._bangs.clear()
        self._quiet_until = now + int(COOLDOWN / FRAME_S)
        return True
