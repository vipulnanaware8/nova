"""Helper process that owns the webcam and the "is something playing?" check.

Webcam drivers (DirectShow) and Windows audio COM calls can corrupt memory and kill the process they run in.
They run here so that only this helper dies; nova/core/camera.py starts a new one.

Protocol: one-byte commands on stdin, answers on stdout.
  o  open the camera    -> 1 byte (1 = open)
  r  read a frame       -> ok, height, width (3 x uint32), then height*width*3 bytes (BGR) when ok
  c  close the camera   -> 1 byte
  m  is media playing?  -> 1 byte
"""

from __future__ import annotations

import os
import struct
import sys
import time

HEADER = struct.Struct("<III")


METER_REFRESH_S = 5.0  # rebuild the list of audio sessions this often (apps start and stop)
_meters: list | None = None  # kept, not rebuilt per check: a pile of new COM objects several times a second is costly
_built = 0.0


def _build_meters(nova_pid: int) -> list:
    import comtypes
    from pycaw.pycaw import AudioUtilities, IAudioMeterInformation

    comtypes.CoInitialize()
    meters = []
    for s in AudioUtilities.GetAllSessions():
        try:  # Nova's own voice doesn't count as media
            if s.Process is not None and s.ProcessId != nova_pid and s.State == 1:
                meters.append(s._ctl.QueryInterface(IAudioMeterInformation))
        except Exception:
            continue
    return meters


def media_playing(nova_pid: int) -> bool:
    """True when an app other than Nova is playing sound right now."""
    global _meters, _built
    if _meters is None or time.monotonic() - _built > METER_REFRESH_S:
        _meters, _built = _build_meters(nova_pid), time.monotonic()
    try:
        return any(m.GetPeakValue() > 0.01 for m in _meters)
    except Exception:  # that app closed: look the sessions up again next time
        _meters = None
        return False


def main() -> None:
    nova_pid = int(sys.argv[1])
    out = os.fdopen(os.dup(1), "wb")  # private copy: libraries that print can't corrupt the answers
    null = os.open(os.devnull, os.O_WRONLY)
    os.dup2(null, 1)
    cap = None
    while cmd := sys.stdin.buffer.read(1):  # empty = Nova is gone
        if cmd == b"o":
            import cv2

            if cap is not None:
                cap.release()
            cap = cv2.VideoCapture(0, cv2.CAP_DSHOW)
            out.write(bytes([cap.isOpened()]))
        elif cmd == b"r":
            ok, frame = cap.read() if cap is not None else (False, None)
            if ok:
                out.write(HEADER.pack(1, *frame.shape[:2]))
                out.write(frame.tobytes())
            else:
                out.write(HEADER.pack(0, 0, 0))
        elif cmd == b"c":
            if cap is not None:
                cap.release()
                cap = None
            out.write(b"\1")
        elif cmd == b"m":
            try:
                playing = media_playing(nova_pid)
            except Exception:
                playing = False
            out.write(bytes([playing]))
        out.flush()


if __name__ == "__main__":
    main()
