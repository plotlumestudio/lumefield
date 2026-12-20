"""Where renders live on disk.

One folder per render: the source stills, the shot list that produced it, the
MP4s and a poster frame. Keeping the sources means "render this again in
another shape" costs nothing and never needs the original photos.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import time
import uuid
from pathlib import Path
from typing import Dict, List, Optional

SAFE_ID = re.compile(r"^[a-zA-Z0-9_-]{4,64}$")
SAFE_NAME = re.compile(r"^[a-zA-Z0-9._-]{1,80}$")


def default_home() -> Path:
    return Path(os.environ.get("LUMEFIELD_HOME") or (Path.home() / "Lumefield")).expanduser()


class Library:
    def __init__(self, root: Optional[Path] = None):
        self.root = Path(root or default_home())
        self.renders = self.root / "renders"
        self.tmp = self.root / "tmp"
        self.renders.mkdir(parents=True, exist_ok=True)
        self.tmp.mkdir(parents=True, exist_ok=True)

    # --- ids and paths -----------------------------------------------------

    def new_id(self) -> str:
        return time.strftime("%Y%m%d-%H%M%S") + "-" + uuid.uuid4().hex[:6]

    def entry_dir(self, entry_id: str) -> Path:
        if not SAFE_ID.match(entry_id or ""):
            raise ValueError("bad render id")
        return self.renders / entry_id

    def media_path(self, entry_id: str, name: str) -> Path:
        if not SAFE_NAME.match(name or ""):
            raise ValueError("bad file name")
        path = (self.entry_dir(entry_id) / name).resolve()
        if not str(path).startswith(str(self.entry_dir(entry_id).resolve())):
            raise ValueError("path escapes the render folder")
        if not path.is_file():
            raise FileNotFoundError(name)
        return path

    # --- writing -----------------------------------------------------------

    def create(self, entry_id: str, shotlist: dict) -> Path:
        folder = self.entry_dir(entry_id)
        (folder / "source").mkdir(parents=True, exist_ok=True)
        self.write_shotlist(entry_id, shotlist)
        return folder

    def write_shotlist(self, entry_id: str, shotlist: dict) -> None:
        folder = self.entry_dir(entry_id)
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "shotlist.json").write_text(json.dumps(shotlist, indent=2), encoding="utf-8")

    def add_meta(self, entry_id: str, meta: Dict) -> None:
        folder = self.entry_dir(entry_id)
        current = self.meta(entry_id)
        current.update(meta)
        (folder / "meta.json").write_text(json.dumps(current, indent=2), encoding="utf-8")

    def remove(self, entry_id: str) -> bool:
        folder = self.entry_dir(entry_id)
        if not folder.is_dir():
            return False
        shutil.rmtree(folder)
        return True

    # --- reading -----------------------------------------------------------

    def meta(self, entry_id: str) -> Dict:
        path = self.entry_dir(entry_id) / "meta.json"
        if not path.exists():
            return {}
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except (ValueError, OSError):
            return {}

    def shotlist(self, entry_id: str) -> Dict:
        path = self.entry_dir(entry_id) / "shotlist.json"
        if not path.exists():
            return {}
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except (ValueError, OSError):
            return {}

    def list(self, limit: int = 40) -> List[Dict]:
        entries: List[Dict] = []
        for folder in self.renders.iterdir():
            if not folder.is_dir() or not SAFE_ID.match(folder.name):
                continue
            meta = self.meta(folder.name)
            if not meta:
                continue
            entry = dict(meta)
            entry["id"] = folder.name
            entry.setdefault("created_at", time.strftime(
                "%Y-%m-%dT%H:%M:%S", time.localtime(folder.stat().st_mtime)))
            entry["_mtime"] = folder.stat().st_mtime
            entries.append(entry)
        # Newest first. The folder's own write time breaks ties, so two renders
        # made in the same second still come back in the order they finished.
        entries.sort(key=lambda item: (item.get("created_at", ""), item["_mtime"], item["id"]),
                     reverse=True)
        for entry in entries:
            entry.pop("_mtime", None)
        return entries[:limit]

    def get(self, entry_id: str) -> Optional[Dict]:
        folder = self.entry_dir(entry_id)
        if not folder.is_dir():
            return None
        entry = dict(self.meta(entry_id))
        entry["id"] = entry_id
        entry["shotlist"] = self.shotlist(entry_id)
        return entry

    def sources(self, entry_id: str) -> List[Path]:
        folder = self.entry_dir(entry_id) / "source"
        if not folder.is_dir():
            return []
        return sorted(p for p in folder.iterdir() if p.is_file())
