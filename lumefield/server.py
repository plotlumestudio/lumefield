"""The local studio: a small HTTP server around the render engine.

It binds to 127.0.0.1 by default. Nothing is uploaded anywhere; the only
network traffic this app makes is none at all.
"""

from __future__ import annotations

import json
import mimetypes
import os
import re
import shutil
import subprocess
import tempfile
import time
import urllib.parse
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from . import __version__, moves, render, studio
from .jobs import JobQueue
from .library import Library

WEB_DIR = Path(__file__).resolve().parent / "web"
EXAMPLES_DIR = Path(__file__).resolve().parent.parent / "examples" / "stills"
IMAGE_SUFFIXES = {".jpg", ".jpeg", ".png", ".webp", ".bmp", ".tif", ".tiff"}
MAX_BODY = 40 * 1024 * 1024
MAX_IMAGE_BYTES = 25 * 1024 * 1024


def parse_multipart(body: bytes, boundary: bytes) -> List[Tuple[str, Optional[str], bytes]]:
    """Return [(field name, file name or None, bytes)] for a multipart body."""
    parts: List[Tuple[str, Optional[str], bytes]] = []
    for chunk in body.split(b"--" + boundary)[1:]:
        if chunk.startswith(b"--"):
            break
        chunk = chunk.lstrip(b"\r\n")
        if b"\r\n\r\n" not in chunk:
            continue
        head, data = chunk.split(b"\r\n\r\n", 1)
        if data.endswith(b"\r\n"):
            data = data[:-2]
        name, filename = None, None
        for line in head.decode("utf-8", "replace").splitlines():
            if not line.lower().startswith("content-disposition:"):
                continue
            found = re.search(r'name="([^"]*)"', line)
            if found:
                name = found.group(1)
            found = re.search(r'filename="([^"]*)"', line)
            if found:
                filename = found.group(1)
        if name:
            parts.append((name, filename, data))
    return parts


def looks_like_image(path: Path) -> bool:
    try:
        result = subprocess.run(
            [render.ffprobe_bin(), "-v", "error", "-select_streams", "v:0",
             "-show_entries", "stream=width,height", "-of", "json", str(path)],
            capture_output=True, text=True, timeout=30,
        )
    except (subprocess.SubprocessError, OSError):
        return False
    if result.returncode != 0:
        return False
    try:
        stream = (json.loads(result.stdout or "{}").get("streams") or [{}])[0]
    except ValueError:
        return False
    return int(stream.get("width") or 0) > 0 and int(stream.get("height") or 0) > 0


class Studio:
    """Holds the library and the job queue for one server process."""

    def __init__(self, library: Optional[Library] = None):
        self.library = library or Library()
        self.queue = JobQueue()

    def render_job(self, images: List[Path], settings: Dict, entry_id: str):
        def work(job):
            return studio.render_entry(
                self.library, entry_id, images, settings,
                progress=lambda fraction, message: job.update(fraction, message),
            )

        return self.queue.submit("render", work)


class Handler(BaseHTTPRequestHandler):
    server_version = "Lumefield/" + __version__
    studio: Studio

    # --- helpers -----------------------------------------------------------

    def log_message(self, fmt: str, *args) -> None:  # quieter console
        if os.environ.get("LUMEFIELD_VERBOSE"):
            super().log_message(fmt, *args)

    def send_json(self, payload, status: int = HTTPStatus.OK) -> None:
        body = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def fail(self, message: str, status: int = HTTPStatus.BAD_REQUEST) -> None:
        self.send_json({"error": message}, status)

    def read_body(self) -> bytes:
        length = int(self.headers.get("Content-Length") or 0)
        if length > MAX_BODY:
            raise ValueError("that upload is larger than %d MB" % (MAX_BODY // (1024 * 1024)))
        return self.rfile.read(length) if length else b""

    def send_file(self, path: Path, download: bool = False) -> None:
        size = path.stat().st_size
        content_type = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
        start, end = 0, size - 1
        status = HTTPStatus.OK
        header = self.headers.get("Range")
        if header and header.startswith("bytes="):
            found = re.match(r"bytes=(\d*)-(\d*)", header)
            if found:
                if found.group(1):
                    start = int(found.group(1))
                if found.group(2):
                    end = min(size - 1, int(found.group(2)))
                if start >= size:
                    self.send_error(HTTPStatus.REQUESTED_RANGE_NOT_SATISFIABLE)
                    return
                status = HTTPStatus.PARTIAL_CONTENT

        length = end - start + 1
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(length))
        self.send_header("Accept-Ranges", "bytes")
        if status == HTTPStatus.PARTIAL_CONTENT:
            self.send_header("Content-Range", "bytes %d-%d/%d" % (start, end, size))
        if download:
            self.send_header("Content-Disposition",
                             'attachment; filename="%s"' % path.name)
        self.end_headers()
        with path.open("rb") as handle:
            handle.seek(start)
            remaining = length
            while remaining > 0:
                block = handle.read(min(262144, remaining))
                if not block:
                    break
                self.wfile.write(block)
                remaining -= len(block)

    # --- routing -----------------------------------------------------------

    def do_GET(self) -> None:  # noqa: N802 - http.server naming
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path
        query = urllib.parse.parse_qs(parsed.query)
        studio_ = self.studio

        try:
            if path in ("/", "/index.html"):
                return self.send_file(WEB_DIR / "index.html")
            if path.startswith("/static/"):
                name = path[len("/static/"):]
                if not re.match(r"^[a-zA-Z0-9._-]+$", name):
                    return self.fail("bad file name", HTTPStatus.NOT_FOUND)
                target = WEB_DIR / name
                if not target.is_file():
                    return self.fail("not found", HTTPStatus.NOT_FOUND)
                return self.send_file(target)
            if path == "/api/health":
                return self.send_json({
                    "ok": True,
                    "version": __version__,
                    "ffmpeg": render.ffmpeg_bin(),
                    "home": str(studio_.library.root),
                })
            if path == "/api/moves":
                return self.send_json({
                    "moves": moves.describe(),
                    "aspects": {k: list(v) for k, v in render.ASPECTS.items()},
                    "defaults": {
                        "aspects": ["9:16"],
                        "seconds": render.DEFAULT_SHOT_SECONDS,
                        "xfade": render.DEFAULT_XFADE_SECONDS,
                        "fps": render.DEFAULT_FPS,
                    },
                    "limits": {
                        "images": studio.MAX_IMAGES,
                        "min_seconds": render.MIN_SHOT_SECONDS,
                        "max_seconds": render.MAX_SHOT_SECONDS,
                    },
                    "version": __version__,
                })
            if path == "/api/examples":
                names = sorted(p.name for p in EXAMPLES_DIR.glob("*.jpg")) if EXAMPLES_DIR.is_dir() else []
                return self.send_json({"examples": [{"name": n, "url": "/examples/" + n} for n in names]})
            if path.startswith("/examples/"):
                name = path[len("/examples/"):]
                if not re.match(r"^[a-zA-Z0-9._-]+\.(jpg|jpeg|png)$", name):
                    return self.fail("not found", HTTPStatus.NOT_FOUND)
                target = EXAMPLES_DIR / name
                if not target.is_file():
                    return self.fail("not found", HTTPStatus.NOT_FOUND)
                return self.send_file(target)
            if path == "/api/library":
                return self.send_json({"entries": studio_.library.list()})
            if path.startswith("/api/library/"):
                entry_id = path[len("/api/library/"):]
                entry = studio_.library.get(entry_id)
                if not entry:
                    return self.fail("no such render", HTTPStatus.NOT_FOUND)
                return self.send_json({"entry": entry})
            if path.startswith("/api/job/"):
                job = studio_.queue.get(path[len("/api/job/"):])
                if not job:
                    return self.fail("no such job", HTTPStatus.NOT_FOUND)
                return self.send_json({"job": job.snapshot()})
            if path == "/api/jobs":
                return self.send_json({"jobs": studio_.queue.recent()})
            if path.startswith("/media/"):
                pieces = path[len("/media/"):].split("/")
                if len(pieces) != 2:
                    return self.fail("bad media path", HTTPStatus.NOT_FOUND)
                target = studio_.library.media_path(pieces[0], pieces[1])
                return self.send_file(target, download=bool(query.get("download")))
        except FileNotFoundError:
            return self.fail("not found", HTTPStatus.NOT_FOUND)
        except ValueError as error:
            return self.fail(str(error), HTTPStatus.BAD_REQUEST)
        except Exception as error:  # noqa: BLE001
            return self.fail("server error: %s" % error, HTTPStatus.INTERNAL_SERVER_ERROR)

        return self.fail("not found", HTTPStatus.NOT_FOUND)

    def do_POST(self) -> None:  # noqa: N802
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path
        studio_ = self.studio

        try:
            if path == "/api/render":
                return self.handle_render()
            if path.startswith("/api/library/") and path.endswith("/render"):
                entry_id = path[len("/api/library/"):-len("/render")]
                entry = studio_.library.get(entry_id)
                if not entry:
                    return self.fail("no such render", HTTPStatus.NOT_FOUND)
                sources = studio_.library.sources(entry_id)
                if not sources:
                    return self.fail("this render kept no source images", HTTPStatus.CONFLICT)
                settings = studio.clean_settings(
                    json.loads(self.read_body() or b"{}"), len(sources))
                job = studio_.render_job(sources, settings, entry_id)
                return self.send_json({"job": job.snapshot()}, HTTPStatus.ACCEPTED)
        except ValueError as error:
            return self.fail(str(error), HTTPStatus.BAD_REQUEST)
        except render.RenderError as error:
            return self.fail(str(error), HTTPStatus.BAD_REQUEST)
        except Exception as error:  # noqa: BLE001
            return self.fail("server error: %s" % error, HTTPStatus.INTERNAL_SERVER_ERROR)

        return self.fail("not found", HTTPStatus.NOT_FOUND)

    def do_DELETE(self) -> None:  # noqa: N802
        path = urllib.parse.urlparse(self.path).path
        if path.startswith("/api/library/"):
            entry_id = path[len("/api/library/"):]
            try:
                removed = self.studio.library.remove(entry_id)
            except ValueError as error:
                return self.fail(str(error), HTTPStatus.BAD_REQUEST)
            if not removed:
                return self.fail("no such render", HTTPStatus.NOT_FOUND)
            return self.send_json({"removed": entry_id})
        return self.fail("not found", HTTPStatus.NOT_FOUND)

    # --- the render endpoint ----------------------------------------------

    def handle_render(self) -> None:
        content_type = self.headers.get("Content-Type") or ""
        if "multipart/form-data" not in content_type:
            return self.fail("send the photos as multipart/form-data")
        boundary = None
        for piece in content_type.split(";"):
            piece = piece.strip()
            if piece.startswith("boundary="):
                boundary = piece[len("boundary="):].strip('"').encode()
        if not boundary:
            return self.fail("missing multipart boundary")

        try:
            body = self.read_body()
        except ValueError as error:
            return self.fail(str(error), HTTPStatus.REQUEST_ENTITY_TOO_LARGE)

        uploads: List[Path] = []
        settings_raw: Dict = {}
        scratch = Path(tempfile.mkdtemp(prefix="lumefield-upload-", dir=self.studio.library.tmp))
        try:
            for name, filename, data in parse_multipart(body, boundary):
                if name == "settings":
                    settings_raw = json.loads(data.decode("utf-8") or "{}")
                    continue
                if name not in ("images", "image") or not filename:
                    continue
                if len(data) > MAX_IMAGE_BYTES:
                    return self.fail("each photo must be under %d MB" % (MAX_IMAGE_BYTES // (1024 * 1024)))
                suffix = Path(filename).suffix.lower()
                if suffix not in IMAGE_SUFFIXES:
                    return self.fail("unsupported photo type: %s" % (suffix or "unknown"))
                target = scratch / ("%02d%s" % (len(uploads) + 1, suffix))
                target.write_bytes(data)
                if not looks_like_image(target):
                    return self.fail("%s is not an image this build can read" % filename)
                uploads.append(target)

            if not uploads:
                return self.fail("add at least one photo")
            if len(uploads) > studio.MAX_IMAGES:
                return self.fail("at most %d photos per render" % studio.MAX_IMAGES)

            settings = studio.clean_settings(settings_raw, len(uploads))
            entry_id = self.studio.library.new_id()
            folder = self.studio.library.create(entry_id, {
                "images": [path.name for path in uploads],
                "settings": settings,
            })
            saved = studio.copy_sources(uploads, folder)
            self.studio.library.add_meta(entry_id, {
                "created_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
                "aspects": settings["aspects"],
                "moves": settings["moves"],
                "source_count": len(saved),
                "state": "rendering",
            })
            job = self.studio.render_job(saved, settings, entry_id)
            return self.send_json({"job": job.snapshot(), "entry_id": entry_id},
                                  HTTPStatus.ACCEPTED)
        except json.JSONDecodeError:
            return self.fail("settings were not valid JSON")
        except render.RenderError as error:
            return self.fail(str(error))
        finally:
            shutil.rmtree(scratch, ignore_errors=True)


def build_server(host: str = "127.0.0.1", port: int = 8787,
                 library: Optional[Library] = None) -> ThreadingHTTPServer:
    studio_instance = Studio(library)
    handler = type("BoundHandler", (Handler,), {"studio": studio_instance})
    server = ThreadingHTTPServer((host, port), handler)
    server.daemon_threads = True
    return server


def serve(host: str = "127.0.0.1", port: int = 8787,
          library: Optional[Library] = None, quiet: bool = False) -> None:
    server = build_server(host, port, library)
    url = "http://%s:%d" % (host, server.server_address[1])
    if not quiet:
        print("Lumefield %s on %s" % (__version__, url))
        print("Renders are kept in %s" % server.RequestHandlerClass.studio.library.root)
        print("Press Ctrl+C to stop.")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        if not quiet:
            print("\nStopped.")
    finally:
        server.server_close()
