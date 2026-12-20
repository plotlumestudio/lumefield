"""Render still frames into a moving shot, and shots into a sequence.

Everything here shells out to ffmpeg. There is no model, no key and no network
call: the motion is a camera move applied to pixels you already have.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, List, Optional, Sequence

from . import moves

ASPECTS = {
    "16:9": (1920, 1080),
    "9:16": (1080, 1920),
    "4:5": (1080, 1350),
    "1:1": (1080, 1080),
}

# Source frames are prepared at this multiple of the output size so zoompan's
# integer sampler moves in fractions of an output pixel.
SUPERSAMPLE = 3

DEFAULT_FPS = 30
DEFAULT_SHOT_SECONDS = 4.0
DEFAULT_XFADE_SECONDS = 0.6
MIN_SHOT_SECONDS = 1.0
MAX_SHOT_SECONDS = 15.0


class RenderError(RuntimeError):
    pass


def output_size(aspect: str, height: Optional[int] = None) -> tuple:
    """Return (width, height) for an aspect preset, optionally scaled to a height."""
    if aspect not in ASPECTS:
        raise RenderError(
            "unknown aspect %r; pick one of: %s" % (aspect, ", ".join(ASPECTS))
        )
    width, tall = ASPECTS[aspect]
    if height:
        # "1080p" means the short side is 1080, whichever way the frame is
        # turned: 1080x1920 for 9:16, 1920x1080 for 16:9.
        short = min(width, tall)
        if height != short:
            scale = height / short
            width = int(round(width * scale / 2.0)) * 2
            tall = int(round(tall * scale / 2.0)) * 2
    return width, tall


def even(value: int) -> int:
    return int(value) - (int(value) % 2)


@dataclass
class Shot:
    image: Path
    move: str = "dolly-in"
    seconds: float = DEFAULT_SHOT_SECONDS

    def frames(self, fps: int) -> int:
        return max(2, int(round(self.seconds * fps)))


@dataclass
class RenderPlan:
    shots: List[Shot]
    aspect: str = "9:16"
    height: Optional[int] = None
    fps: int = DEFAULT_FPS
    xfade: float = DEFAULT_XFADE_SECONDS
    crf: int = 20

    def size(self) -> tuple:
        return output_size(self.aspect, self.height)

    def total_seconds(self) -> float:
        if not self.shots:
            return 0.0
        raw = sum(s.seconds for s in self.shots)
        overlap = self.xfade * (len(self.shots) - 1)
        return round(max(self.shots[0].seconds, raw - overlap), 3)


# --- ffmpeg plumbing -------------------------------------------------------

def ffmpeg_bin() -> str:
    found = shutil.which("ffmpeg")
    if not found:
        raise RenderError("ffmpeg is not on PATH; install it and try again")
    return found


def ffprobe_bin() -> str:
    found = shutil.which("ffprobe")
    if not found:
        raise RenderError("ffprobe is not on PATH; install ffmpeg and try again")
    return found


def zoompan_expressions(shot: Shot, size: tuple, fps: int) -> dict:
    """Turn a move into zoompan z/x/y expressions for this shot."""
    move = moves.get(shot.move)
    width, height = size
    source_w = width * SUPERSAMPLE
    source_h = height * SUPERSAMPLE
    count = shot.frames(fps)
    span = max(1, count - 1)

    # p, the progress through the shot, as an ffmpeg expression.
    progress = "min(max((on-1)/%d,0),1)" % span

    # The move functions are pure Python, so sample them here and let the
    # expressions interpolate between the samples we took. That keeps one
    # source of truth for the arithmetic and still gives smooth motion.
    samples = 24
    zs, xs, ys = [], [], []
    for index in range(samples):
        p = index / (samples - 1)
        z = move.zoom_at(p)
        x, y = move.corner_at(p, z, source_w, source_h)
        max_x = max(0.0, source_w - source_w / z)
        max_y = max(0.0, source_h - source_h / z)
        zs.append(z)
        xs.append(max(0.0, min(max_x, x)))
        ys.append(max(0.0, min(max_y, y)))

    def piecewise(values: Sequence[float]) -> str:
        """Linear interpolation between the sampled points.

        Built as a sum of clamped ramps so it needs no lookups at render time
        and behaves the same in every ffmpeg version.
        """
        node = "(%s*%d)" % (progress, samples - 1)
        expr = str(round(values[0], 6))
        for index in range(samples - 1):
            low, high = values[index], values[index + 1]
            weight = "min(max(%s-%d,0),1)" % (node, index)
            expr = "(%s+%s*%s)" % (expr, weight, str(round(high - low, 6)))
        return expr

    return {
        "z": piecewise(zs),
        "x": piecewise(xs),
        "y": piecewise(ys),
        "frames": count,
    }


def shot_command(shot: Shot, size: tuple, fps: int, destination: Path, crf: int = 20) -> List[str]:
    width, height = size
    expr = zoompan_expressions(shot, size, fps)
    source_w, source_h = width * SUPERSAMPLE, height * SUPERSAMPLE
    graph = (
        "scale={sw}:{sh}:force_original_aspect_ratio=increase,"
        "crop={sw}:{sh},setsar=1,"
        "zoompan=z='{z}':x='{x}':y='{y}':d={frames}:s={w}x{h}:fps={fps},"
        "format=yuv420p"
    ).format(
        sw=source_w, sh=source_h, w=width, h=height,
        z=expr["z"], x=expr["x"], y=expr["y"], frames=expr["frames"], fps=fps,
    )
    return [
        ffmpeg_bin(), "-hide_banner", "-loglevel", "error", "-y",
        "-loop", "1", "-i", str(shot.image),
        "-vf", graph,
        "-frames:v", str(expr["frames"]),
        "-r", str(fps),
        "-c:v", "libx264", "-preset", "veryfast", "-crf", str(crf),
        "-pix_fmt", "yuv420p",
        str(destination),
    ]


def sequence_command(shots: List[Path], durations: List[float], xfade: float,
                     destination: Path, crf: int = 20) -> List[str]:
    args = [ffmpeg_bin(), "-hide_banner", "-loglevel", "error", "-y"]
    for path in shots:
        args += ["-i", str(path)]

    if len(shots) == 1:
        args += ["-c", "copy", str(destination)]
        return args

    chain = []
    previous = "[0:v]"
    offset = 0.0
    for index in range(1, len(shots)):
        offset += durations[index - 1] - xfade
        label = "[x%d]" % index if index < len(shots) - 1 else "[v]"
        chain.append(
            "%s[%d:v]xfade=transition=fade:duration=%s:offset=%s%s"
            % (previous, index, round(xfade, 3), round(max(0.0, offset), 3), label)
        )
        previous = label
    args += ["-filter_complex", ";".join(chain), "-map", "[v]"]
    args += [
        "-c:v", "libx264", "-preset", "veryfast", "-crf", str(crf),
        "-pix_fmt", "yuv420p", "-movflags", "+faststart",
        str(destination),
    ]
    return args


def probe(path: Path) -> dict:
    result = subprocess.run(
        [
            ffprobe_bin(), "-v", "error", "-select_streams", "v:0",
            "-show_entries", "stream=width,height,nb_frames,r_frame_rate:format=duration,size",
            "-of", "json", str(path),
        ],
        capture_output=True, text=True,
    )
    if result.returncode != 0:
        raise RenderError("ffprobe failed on %s: %s" % (path, result.stderr.strip()))
    data = json.loads(result.stdout or "{}")
    stream = (data.get("streams") or [{}])[0]
    fmt = data.get("format") or {}
    return {
        "width": int(stream.get("width") or 0),
        "height": int(stream.get("height") or 0),
        "frames": int(stream.get("nb_frames") or 0),
        "fps": stream.get("r_frame_rate"),
        "duration": round(float(fmt.get("duration") or 0.0), 3),
        "bytes": int(fmt.get("size") or 0),
    }


def _run_with_progress(args: List[str], seconds: float,
                       on_fraction: Optional[Callable[[float], None]] = None) -> str:
    """Run ffmpeg and report how far through it is, from ffmpeg itself."""
    process = subprocess.Popen(
        args + ["-progress", "pipe:1", "-nostats"],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
    )
    assert process.stdout is not None and process.stderr is not None
    try:
        for line in process.stdout:
            line = line.strip()
            if not on_fraction or not line.startswith("out_time_ms="):
                continue
            try:
                done = int(line.split("=", 1)[1]) / 1_000_000.0
            except ValueError:
                continue
            if seconds > 0:
                on_fraction(max(0.0, min(1.0, done / seconds)))
        stderr = process.stderr.read()
        process.wait()
    finally:
        process.stdout.close()
        process.stderr.close()
    if process.returncode != 0:
        raise RenderError(stderr.strip()[:400] or "ffmpeg failed")
    return stderr


def poster(source: Path, destination: Path, at_seconds: float) -> Path:
    subprocess.run(
        [
            ffmpeg_bin(), "-hide_banner", "-loglevel", "error", "-y",
            "-ss", "%.3f" % max(0.0, at_seconds), "-i", str(source),
            "-frames:v", "1", "-q:v", "3", str(destination),
        ],
        check=True, capture_output=True,
    )
    return destination


def render(plan: RenderPlan, destination: Path,
           progress: Optional[Callable[[float, str], None]] = None,
           workdir: Optional[Path] = None) -> dict:
    """Render a plan to an MP4 and return its facts.

    progress is called with (fraction, message) as the work moves.
    """
    if not plan.shots:
        raise RenderError("no images to render")
    for shot in plan.shots:
        if not Path(shot.image).exists():
            raise RenderError("image not found: %s" % shot.image)
        moves.get(shot.move)
        if not (MIN_SHOT_SECONDS <= shot.seconds <= MAX_SHOT_SECONDS):
            raise RenderError(
                "shot length must be between %s and %s seconds"
                % (MIN_SHOT_SECONDS, MAX_SHOT_SECONDS)
            )

    size = plan.size()
    fps = plan.fps
    destination = Path(destination)
    destination.parent.mkdir(parents=True, exist_ok=True)

    temporary = Path(workdir or tempfile.mkdtemp(prefix="lumefield-"))
    temporary.mkdir(parents=True, exist_ok=True)
    parts: List[Path] = []
    durations: List[float] = []

    def note(fraction: float, message: str) -> None:
        if progress:
            progress(max(0.0, min(1.0, fraction)), message)

    try:
        for index, shot in enumerate(plan.shots):
            part = temporary / ("shot-%02d.mp4" % index)
            note(0.05 + 0.7 * (index / max(1, len(plan.shots))),
                 "Rendering shot %d of %d" % (index + 1, len(plan.shots)))
            base = 0.05 + 0.7 * (index / max(1, len(plan.shots)))
            span = 0.7 / max(1, len(plan.shots))
            _run_with_progress(
                shot_command(shot, size, fps, part, plan.crf),
                shot.seconds,
                lambda fraction, base=base, span=span, index=index: note(
                    base + span * fraction,
                    "Rendering shot %d of %d" % (index + 1, len(plan.shots)),
                ),
            )
            if not part.exists():
                raise RenderError("ffmpeg wrote no file for shot %d" % (index + 1))
            parts.append(part)
            durations.append(probe(part)["duration"] or shot.seconds)

        note(0.8, "Joining the shots")
        if len(parts) == 1:
            shutil.copyfile(parts[0], destination)
        else:
            fade = min(plan.xfade, min(durations) / 2.0)
            _run_with_progress(
                sequence_command(parts, durations, fade, destination, plan.crf),
                sum(durations) - fade * (len(durations) - 1),
                lambda fraction: note(0.75 + 0.2 * fraction, "Joining the shots"),
            )
            if not destination.exists():
                raise RenderError("ffmpeg wrote no joined file")

        note(0.95, "Reading the result")
        facts = probe(destination)
        facts["aspect"] = plan.aspect
        facts["shots"] = len(parts)
        facts["moves"] = [shot.move for shot in plan.shots]
        facts["path"] = str(destination)
        note(1.0, "Done")
        return facts
    finally:
        if workdir is None:
            shutil.rmtree(temporary, ignore_errors=True)
