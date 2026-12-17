"""Study library for the home screen: folders, pins, descriptions and dates.

Kept in <studies>/library.json. The study folders themselves stay flat on disk (<studies>/<id>/), so moving a
study between folders never touches its files, and a study copied by hand into <studies>/ simply shows up at
the top level.

library.json = {"folders": {fid: {"name", "parent", "created"}},
                "studies": {sid: {"folder", "pinned", "description", "created"}}}
"""
from __future__ import annotations

import json
import os
import threading
import time
import uuid
from pathlib import Path

_lock = threading.Lock()


class Library:
    def __init__(self, root: str | Path):
        self.root = Path(root)
        self.file = self.root / "library.json"

    # ------------------------------------------------------------ storage
    def read(self) -> dict:
        try:
            d = json.loads(self.file.read_text(encoding="utf-8"))
        except (FileNotFoundError, ValueError):
            d = {}
        d.setdefault("folders", {})
        d.setdefault("studies", {})
        return d

    def write(self, d: dict) -> None:
        tmp = self.file.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(d, indent=2, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, self.file)

    def edit(self, fn):
        """Read, change with fn(d), write: one change at a time."""
        with _lock:
            d = self.read()
            out = fn(d)
            self.write(d)
            return out

    # ------------------------------------------------------------ folders
    def _check_folder(self, d: dict, fid: str | None) -> str | None:
        if fid in (None, "", "root"):
            return None
        if fid not in d["folders"]:
            raise KeyError(f"folder '{fid}' not found")
        return fid

    def add_folder(self, name: str, parent: str | None = None) -> str:
        name = (name or "").strip() or "New folder"

        def fn(d):
            p = self._check_folder(d, parent)
            fid = uuid.uuid4().hex[:10]
            d["folders"][fid] = dict(name=name, parent=p, created=time.time())
            return fid
        return self.edit(fn)

    def update_folder(self, fid: str, name: str | None = None, parent: str | None | object = ...) -> None:
        def fn(d):
            f = d["folders"].get(fid)
            if f is None:
                raise KeyError(f"folder '{fid}' not found")
            if name is not None:
                f["name"] = name.strip() or f["name"]
            if parent is not ...:
                p = self._check_folder(d, parent)
                q = p                                   # no folder inside itself or inside its own sub-folder
                while q:
                    if q == fid:
                        raise ValueError("a folder cannot go inside itself")
                    q = d["folders"][q].get("parent")
                f["parent"] = p
        self.edit(fn)

    def delete_folder(self, fid: str) -> None:
        """Removes the folder only: its studies and sub-folders move up to its parent (no study is deleted)."""
        def fn(d):
            f = d["folders"].pop(fid, None)
            if f is None:
                raise KeyError(f"folder '{fid}' not found")
            up = f.get("parent")
            for g in d["folders"].values():
                if g.get("parent") == fid:
                    g["parent"] = up
            for s in d["studies"].values():
                if s.get("folder") == fid:
                    s["folder"] = up
        self.edit(fn)

    # ------------------------------------------------------------ studies
    def update_study(self, sid: str, **kw) -> dict:
        def fn(d):
            s = d["studies"].setdefault(sid, dict(folder=None, pinned=False, description="", created=time.time()))
            if "folder" in kw:
                s["folder"] = self._check_folder(d, kw["folder"])
            if "pinned" in kw:
                s["pinned"] = bool(kw["pinned"])
            if "description" in kw:
                s["description"] = str(kw["description"] or "")[:500]
            return dict(s)
        return self.edit(fn)

    def forget(self, sid: str) -> None:
        self.edit(lambda d: d["studies"].pop(sid, None))

    def entry(self, d: dict, sid: str, created: float) -> dict:
        s = d["studies"].get(sid) or {}
        folder = s.get("folder")
        return dict(folder=folder if folder in d["folders"] else None, pinned=bool(s.get("pinned")),
                    description=s.get("description", ""), created=s.get("created") or created)
