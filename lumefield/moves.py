"""Camera moves for a still frame.

Every move is a function of normalised progress p (0 at the first frame, 1 at
the last) that returns a zoom factor and the top-left corner of the sampled
region, in source pixels. render.py turns these into ffmpeg `zoompan`
expressions, so a move is real arithmetic rather than a preset nobody can
inspect.

The source frame handed to zoompan is already 3x the output size, which keeps
the integer pixel steps of the sampler under a third of an output pixel and
stops the slow drift from looking like it is stuttering.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Callable, Dict, List


@dataclass(frozen=True)
class Move:
    """One camera move.

    name: the identifier used in settings files and the API.
    label: what a person reads in the interface.
    description: one plain sentence, shown in the interface and the README.
    zoom_at: returns the zoom factor at progress p (1.0 = whole frame).
    corner_at: returns (x, y) of the sampled region's top-left corner.
    """

    name: str
    label: str
    description: str
    zoom_at: Callable[[float], float]
    corner_at: Callable[[float, float, float, float], tuple]


def _centre(zoom: float, w: float, h: float) -> tuple:
    # max() guards the last bit of floating point noise: a corner is never
    # allowed to sit a fraction of a pixel outside the frame.
    return (max(0.0, (w - w / zoom) / 2.0), max(0.0, (h - h / zoom) / 2.0))


def _clamp(value: float, low: float, high: float) -> float:
    if high < low:
        return low
    return max(low, min(high, value))


# --- the moves -------------------------------------------------------------

def _dolly_in_zoom(p: float) -> float:
    return 1.0 + 0.16 * p


def _dolly_out_zoom(p: float) -> float:
    return 1.16 - 0.16 * p


def _pan_zoom(p: float) -> float:
    return 1.14


def _orbit_zoom(p: float) -> float:
    return 1.08 + 0.06 * math.sin(math.pi * p)


def _handheld_zoom(p: float) -> float:
    return 1.07 + 0.01 * math.sin(2.0 * math.pi * 0.7 * p)


MOVES: Dict[str, Move] = {}


def _add(move: Move) -> None:
    MOVES[move.name] = move


_add(Move(
    "dolly-in",
    "Dolly in",
    "The frame pushes slowly towards the subject.",
    _dolly_in_zoom,
    lambda p, z, w, h: _centre(z, w, h),
))

_add(Move(
    "dolly-out",
    "Dolly out",
    "The frame pulls back and the room opens up.",
    _dolly_out_zoom,
    lambda p, z, w, h: _centre(z, w, h),
))

_add(Move(
    "pan-right",
    "Pan right",
    "The camera slides right, keeping the height.",
    _pan_zoom,
    lambda p, z, w, h: ((w - w / z) * p, (h - h / z) / 2.0),
))

_add(Move(
    "pan-left",
    "Pan left",
    "The camera slides left, keeping the height.",
    _pan_zoom,
    lambda p, z, w, h: ((w - w / z) * (1.0 - p), (h - h / z) / 2.0),
))

_add(Move(
    "tilt-up",
    "Tilt up",
    "The camera rises from the floor towards the ceiling.",
    _pan_zoom,
    lambda p, z, w, h: ((w - w / z) / 2.0, (h - h / z) * (1.0 - p)),
))

_add(Move(
    "tilt-down",
    "Tilt down",
    "The camera settles downwards.",
    _pan_zoom,
    lambda p, z, w, h: ((w - w / z) / 2.0, (h - h / z) * p),
))

_add(Move(
    "orbit",
    "Orbit",
    "A slow curve, as if walking around the subject.",
    _orbit_zoom,
    lambda p, z, w, h: ((w - w / z) * (0.12 + 0.76 * p), (h - h / z) * (0.5 + 0.18 * math.sin(math.pi * p))),
))

_add(Move(
    "handheld",
    "Handheld",
    "A small, human wobble. Useful when a locked frame feels too stiff.",
    _handheld_zoom,
    lambda p, z, w, h: (
        _clamp((w - w / z) / 2.0 + w * 0.004 * math.sin(2.0 * math.pi * 0.9 * p), 0.0, w - w / z),
        _clamp((h - h / z) / 2.0 + h * 0.004 * math.sin(2.0 * math.pi * 0.6 * p + 1.3), 0.0, h - h / z),
    ),
))

_add(Move(
    "hold",
    "Hold",
    "No movement at all. The frame sits still.",
    lambda p: 1.0,
    lambda p, z, w, h: (0.0, 0.0),
))

MOVE_NAMES: List[str] = list(MOVES)


def get(name: str) -> Move:
    try:
        return MOVES[name]
    except KeyError:
        raise KeyError(
            "unknown move %r; pick one of: %s" % (name, ", ".join(MOVE_NAMES))
        ) from None


def auto_assign(count: int, names: List[str] | None = None) -> List[str]:
    """Pick a move per shot so a sequence never repeats a move back to back."""
    pool = list(names) if names else ["dolly-in", "pan-right", "dolly-out", "pan-left", "orbit"]
    for name in pool:
        get(name)
    if not pool:
        pool = ["dolly-in"]
    out: List[str] = []
    for index in range(count):
        candidate = pool[index % len(pool)]
        if out and candidate == out[-1] and len(pool) > 1:
            candidate = pool[(index + 1) % len(pool)]
        out.append(candidate)
    return out


def describe() -> List[dict]:
    return [
        {"name": m.name, "label": m.label, "description": m.description}
        for m in MOVES.values()
    ]
