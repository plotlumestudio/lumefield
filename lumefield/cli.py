#!/usr/bin/env python3
"""Command line for Lumefield.

  lumefield serve                     start the studio in your browser
  lumefield render photos/ --out a.mp4 render a shot list from the shell
  lumefield moves                     list the camera moves
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import List

from . import __version__, moves, render, studio
from .library import Library, default_home

IMAGE_SUFFIXES = {".jpg", ".jpeg", ".png", ".webp", ".bmp", ".tif", ".tiff"}


def gather_images(paths: List[str]) -> List[Path]:
    found: List[Path] = []
    for raw in paths:
        path = Path(raw).expanduser()
        if path.is_dir():
            found.extend(sorted(p for p in path.iterdir() if p.suffix.lower() in IMAGE_SUFFIXES))
        elif path.is_file() and path.suffix.lower() in IMAGE_SUFFIXES:
            found.append(path)
        else:
            raise SystemExit("not a photo or a folder of photos: %s" % raw)
    if not found:
        raise SystemExit("no photos found")
    return found


def cmd_render(args: argparse.Namespace) -> int:
    images = gather_images(args.photos)
    settings = studio.clean_settings({
        "aspects": args.aspect,
        "moves": args.moves.split(",") if args.moves else None,
        "seconds": args.seconds,
        "xfade": args.xfade,
        "fps": args.fps,
        "height": args.height,
        "crf": args.quality,
    }, len(images))

    out = Path(args.out).expanduser()
    last = {"text": ""}

    def progress(fraction: float, message: str) -> None:
        line = "%3d%%  %s" % (round(fraction * 100), message)
        if line != last["text"]:
            print("\r" + line.ljust(60), end="", file=sys.stderr, flush=True)
            last["text"] = line

    written = []
    for aspect in settings["aspects"]:
        plan = studio.build_plan(images, settings, aspect)
        target = out if len(settings["aspects"]) == 1 else out.with_name(
            "%s-%s%s" % (out.stem, aspect.replace(":", "x"), out.suffix or ".mp4"))
        facts = render.render(plan, target, progress=progress)
        written.append(facts)
    print(file=sys.stderr)

    if args.json:
        print(json.dumps(written, indent=2))
    else:
        for facts in written:
            print("%s  %dx%d  %.1fs  %d shots  %.1f MB" % (
                facts["path"], facts["width"], facts["height"], facts["duration"],
                facts["shots"], facts["bytes"] / (1024 * 1024)))
    return 0


def cmd_moves(args: argparse.Namespace) -> int:
    if args.json:
        print(json.dumps(moves.describe(), indent=2))
        return 0
    for move in moves.describe():
        print("%-12s %s" % (move["name"], move["description"]))
    return 0


def cmd_serve(args: argparse.Namespace) -> int:
    from .server import serve
    serve(host=args.host, port=args.port, library=Library(args.home))
    return 0


def cmd_library(args: argparse.Namespace) -> int:
    entries = Library(args.home).list(limit=args.limit)
    if args.json:
        print(json.dumps(entries, indent=2))
        return 0
    if not entries:
        print("No renders yet in %s" % default_home())
        return 0
    for entry in entries:
        outputs = entry.get("outputs") or []
        summary = ", ".join("%s %.1fs" % (o["aspect"], o["duration"]) for o in outputs)
        print("%s  %s  %s" % (entry["id"], entry.get("created_at", "?"), summary))
    return 0


def main(argv: List[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="lumefield", description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--version", action="version", version="lumefield " + __version__)
    sub = parser.add_subparsers(dest="command", required=True)

    serve = sub.add_parser("serve", help="start the studio in your browser")
    serve.add_argument("--host", default="127.0.0.1")
    serve.add_argument("--port", type=int, default=8787)
    serve.add_argument("--home", default=None, help="where renders are kept")
    serve.set_defaults(func=cmd_serve)

    render_cmd = sub.add_parser("render", help="render a shot list from the shell")
    render_cmd.add_argument("photos", nargs="+", help="photos, or folders of photos")
    render_cmd.add_argument("--out", default="lumefield.mp4")
    render_cmd.add_argument("--aspect", action="append", default=None,
                            help="16:9, 9:16, 4:5 or 1:1; repeat for more than one")
    render_cmd.add_argument("--moves", default=None,
                            help="comma separated moves, one per photo")
    render_cmd.add_argument("--seconds", type=float, default=render.DEFAULT_SHOT_SECONDS)
    render_cmd.add_argument("--xfade", type=float, default=render.DEFAULT_XFADE_SECONDS)
    render_cmd.add_argument("--fps", type=int, default=render.DEFAULT_FPS)
    render_cmd.add_argument("--height", type=int, default=None)
    render_cmd.add_argument("--quality", type=int, default=20, help="CRF, lower is better")
    render_cmd.add_argument("--json", action="store_true")
    render_cmd.set_defaults(func=cmd_render)

    moves_cmd = sub.add_parser("moves", help="list the camera moves")
    moves_cmd.add_argument("--json", action="store_true")
    moves_cmd.set_defaults(func=cmd_moves)

    library_cmd = sub.add_parser("library", help="list what the studio has rendered")
    library_cmd.add_argument("--home", default=None)
    library_cmd.add_argument("--limit", type=int, default=20)
    library_cmd.add_argument("--json", action="store_true")
    library_cmd.set_defaults(func=cmd_library)

    args = parser.parse_args(argv)
    try:
        return args.func(args)
    except render.RenderError as error:
        print("error: %s" % error, file=sys.stderr)
        return 2
    except KeyError as error:
        print("error: %s" % error.args[0], file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
