"""Lumefield: camera moves for still photographs, rendered locally with ffmpeg.

No model, no API key, no account, no upload. A still goes in, a moving shot
comes out.
"""

__version__ = "0.1.0"

from . import moves, render, studio  # noqa: F401

__all__ = ["moves", "render", "studio", "__version__"]
