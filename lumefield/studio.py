"""One render, from a request to files on disk.

The browser, the command line and the HTTP API all come through here, so a
setting means the same thing whichever way you send it.
"""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import Dict, List, Optional, Sequence

from . import moves, render
from .library import Library

MAX_IMAGES = 12
MAX_ASPECTS = 3
FPS_CHOICES = (24, 25, 30, 50, 60)
MIN_HEIGHT, MAX_HEIGHT = 120, 2160


def slug(aspect: str) -> str:
    return aspect.replace(":", "x")


def clean_settings(raw: Optional[dict], image_count: int) -> Dict:
    """Validate a settings object and fill the defaults. Raises RenderError."""
    raw = raw or {}
    if not isinstance(raw, dict):
        raise render.RenderError("settings must be an object")

    if raw.get("aspects") is not None:
        aspects = raw["aspects"]
    else:
        aspects = raw.get("aspect") or "9:16"
    if isinstance(aspects, str):
        aspects = [aspects]
    if not isinstance(aspects, (list, tuple)):
        raise render.RenderError("aspects must be a list of shapes")
    aspects = list(dict.fromkeys(aspects))
    if not aspects:
        raise render.RenderError("pick at least one shape to render")
    if len(aspects) > MAX_ASPECTS:
        raise render.RenderError("render at most %d shapes at once" % MAX_ASPECTS)
    for aspect in aspects:
        if aspect not in render.ASPECTS:
            raise render.RenderError(
                "unknown aspect %r; pick from: %s" % (aspect, ", ".join(render.ASPECTS))
            )

    seconds = float(raw.get("seconds", render.DEFAULT_SHOT_SECONDS))
    if not (render.MIN_SHOT_SECONDS <= seconds <= render.MAX_SHOT_SECONDS):
        raise render.RenderError(
            "shot length must be between %s and %s seconds"
            % (render.MIN_SHOT_SECONDS, render.MAX_SHOT_SECONDS)
        )

    xfade = float(raw.get("xfade", render.DEFAULT_XFADE_SECONDS))
    if xfade < 0:
        raise render.RenderError("crossfade cannot be negative")
    # A fade longer than half a shot would eat the shot, so it is capped
    # rather than refused: a short shot should still render.
    xfade = min(xfade, 2.0, seconds / 2.0)

    fps = int(raw.get("fps", render.DEFAULT_FPS))
    if fps not in FPS_CHOICES:
        raise render.RenderError("fps must be one of: %s" % ", ".join(map(str, FPS_CHOICES)))

    height = raw.get("height")
    height = int(height) if height else None
    if height is not None:
        if height % 2 or not (MIN_HEIGHT <= height <= MAX_HEIGHT):
            raise render.RenderError(
                "height must be an even number between %d and %d" % (MIN_HEIGHT, MAX_HEIGHT)
            )

    crf = int(raw.get("crf", 20))
    if not (14 <= crf <= 30):
        raise render.RenderError("quality must be between 14 and 30")

    given_moves = raw.get("moves")
    if given_moves:
        if isinstance(given_moves, str):
            given_moves = [given_moves]
        if len(given_moves) != image_count:
            raise render.RenderError(
                "got %d moves for %d images" % (len(given_moves), image_count)
            )
        for name in given_moves:
            moves.get(name)
        chosen = list(given_moves)
    else:
        chosen = moves.auto_assign(image_count)

    return {
        "aspects": aspects,
        "moves": chosen,
        "seconds": seconds,
        "xfade": xfade,
        "fps": fps,
        "height": height,
        "crf": crf,
    }


def build_plan(images: Sequence[Path], settings: Dict, aspect: str) -> render.RenderPlan:
    shots = [
        render.Shot(Path(image), move=settings["moves"][index], seconds=settings["seconds"])
        for index, image in enumerate(images)
    ]
    return render.RenderPlan(
        shots=shots,
        aspect=aspect,
        height=settings["height"],
        fps=settings["fps"],
        xfade=settings["xfade"],
        crf=settings["crf"],
    )


def render_entry(library: Library, entry_id: str, images: Sequence[Path],
                 settings: Dict, progress=None) -> Dict:
    """Render every requested shape for one entry and return what was written."""
    if not images:
        raise render.RenderError("no images to render")
    if len(images) > MAX_IMAGES:
        raise render.RenderError("at most %d images per render" % MAX_IMAGES)

    folder = library.entry_dir(entry_id)
    folder.mkdir(parents=True, exist_ok=True)
    aspects = settings["aspects"]
    outputs: List[Dict] = []

    for index, aspect in enumerate(aspects):
        plan = build_plan(images, settings, aspect)

        def step(fraction: float, message: str, index=index, aspect=aspect) -> None:
            if progress:
                share = 1.0 / len(aspects)
                progress(index * share + fraction * share,
                         message if len(aspects) == 1 else "%s · %s" % (message, aspect))

        target = folder / ("video-%s.mp4" % slug(aspect))
        facts = render.render(plan, target, progress=step)
        poster_name = "poster-%s.jpg" % slug(aspect)
        render.poster(target, folder / poster_name, facts["duration"] / 2.0)
        facts.update({
            "aspect": aspect,
            "file": target.name,
            "url": "/media/%s/%s" % (entry_id, target.name),
            "poster": poster_name,
            "poster_url": "/media/%s/%s" % (entry_id, poster_name),
            "download": "/media/%s/%s?download=1" % (entry_id, target.name),
        })
        outputs.append(facts)

    library.add_meta(entry_id, {
        "outputs": outputs,
        "settings": settings,
        "images": len(images),
        "seconds": outputs[0]["duration"] if outputs else 0,
    })
    return {"entry_id": entry_id, "outputs": outputs}


def copy_sources(images: Sequence[Path], folder: Path) -> List[Path]:
    """Keep the stills inside the entry so a re-render needs no re-upload."""
    target = folder / "source"
    target.mkdir(parents=True, exist_ok=True)
    saved: List[Path] = []
    for index, image in enumerate(images):
        suffix = Path(image).suffix.lower() or ".jpg"
        destination = target / ("%02d%s" % (index + 1, suffix))
        shutil.copyfile(image, destination)
        saved.append(destination)
    return saved
