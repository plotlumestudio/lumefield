"""Shared test helpers: images made by ffmpeg, so tests need no fixtures."""

from __future__ import annotations

import subprocess
from pathlib import Path


def make_test_image(path: Path, width: int = 320, height: int = 240) -> Path:
    """A picture with structure, so a camera move has something to move over."""
    path.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        [
            "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
            "-f", "lavfi", "-i", "testsrc=size=%dx%d:rate=1:duration=1" % (width, height),
            "-frames:v", "1", str(path),
        ],
        check=True, capture_output=True,
    )
    return path


def make_flat_image(path: Path, width: int = 320, height: int = 240, colour: str = "0x336699") -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        [
            "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
            "-f", "lavfi", "-i", "color=c=%s:s=%dx%d:d=1" % (colour, width, height),
            "-frames:v", "1", str(path),
        ],
        check=True, capture_output=True,
    )
    return path


def multipart(fields=None, files=None):
    """Build a multipart/form-data body: fields {name: value}, files {name: (filename, bytes)}."""
    import uuid

    boundary = "----lumefieldtest" + uuid.uuid4().hex
    body = b""
    for name, value in (fields or {}).items():
        body += ("--%s\r\nContent-Disposition: form-data; name=\"%s\"\r\n\r\n%s\r\n"
                 % (boundary, name, value)).encode()
    for name, (filename, data) in (files or {}).items():
        body += ("--%s\r\nContent-Disposition: form-data; name=\"%s\"; filename=\"%s\"\r\n"
                 "Content-Type: image/jpeg\r\n\r\n" % (boundary, name, filename)).encode()
        body += data + b"\r\n"
    body += ("--%s--\r\n" % boundary).encode()
    return body, "multipart/form-data; boundary=" + boundary
