"""Run the .apsimx of the last Build soils with APSIM's command-line engine (tab APSIM).

APSIM Next Generation ships its engine as a program of its own, ``Models`` (``Models.exe`` on Windows), next to
the user interface. ``Models <file>.apsimx`` runs every simulation of the file without opening the interface and
writes ``<file>.db`` (SQLite) next to it: the same .db as the Run button of the interface. This module

* finds Models: the setting ``apsim_exe`` (a path, or "docker" for the apsiminitiative/apsimng image), the
  environment variable APSIM_MODELS, then the usual install folders (Windows ``C:\\Program Files\\APSIM*\\bin``,
  macOS ``/Applications/APSIM*.app``, Linux ``/usr/local/lib/apsim/*``), newest version first;
* runs the files one after the other (APSIM already runs the simulations of one file in parallel), with a log per
  file, and stops at once when the user cancels;
* checks each .db: APSIM exit code, Report table, number of harvests, so a .db without a yield is said with its
  reason instead of giving an empty Yield tab.
"""
from __future__ import annotations

import glob
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

from . import yields

DOCKER_IMAGE = "apsiminitiative/apsimng:7927"       # APSIM 2025.11.7927, the version the app's files are written for
DOWNLOAD_URL = "https://www.apsim.info/download-apsim/"


class Cancelled(Exception):
    pass


def _version(path: str) -> tuple:
    """(2025, 11, 7927, 0) from '.../APSIM2025.11.7927.0/bin/Models.exe'; () when the folder says nothing."""
    m = re.search(r"APSIM\s*(\d{4})\.(\d+)\.(\d+)(?:\.(\d+))?", path, re.I)
    return tuple(int(x) for x in m.groups() if x is not None) if m else ()


def _candidates() -> list[str]:
    pats = []
    if sys.platform.startswith("win"):
        for root in {os.environ.get("ProgramFiles", r"C:\Program Files"), os.environ.get("ProgramW6432", ""),
                     os.environ.get("ProgramFiles(x86)", ""), os.path.join(os.environ.get("LOCALAPPDATA", ""), "Programs")}:
            if root:
                pats.append(os.path.join(root, "APSIM*", "bin", "Models.exe"))
    elif sys.platform == "darwin":
        for root in ("/Applications", os.path.expanduser("~/Applications")):
            pats.append(os.path.join(root, "APSIM*.app", "Contents", "Resources", "bin", "Models"))
            pats.append(os.path.join(root, "APSIM*.app", "Contents", "MacOS", "Models"))
    else:
        pats += ["/usr/local/lib/apsim/*/bin/Models", "/usr/lib/apsim/*/bin/Models", "/opt/apsim*/bin/Models"]
    found = [p for pat in pats for p in glob.glob(pat) if os.path.isfile(p)]
    return sorted(set(found), key=_version, reverse=True)


def find_models(setting: str = "auto") -> dict:
    """Where APSIM's engine is. dict(found, path, version, how, docker, tried, message)."""
    setting = (setting or "auto").strip().strip('"')
    tried = []
    if setting.lower() == "docker" or setting.lower().startswith("docker:"):
        image = setting[7:] if setting.lower().startswith("docker:") else DOCKER_IMAGE
        ok = shutil.which("docker") is not None
        return dict(found=ok, path=image, version=image.rsplit(":", 1)[-1], how="setting apsim_exe (Docker)",
                    docker=True, tried=["docker"],
                    message="" if ok else "apsim_exe = docker, but Docker is not installed or not on the PATH")
    for how, p in (("setting apsim_exe", setting if setting.lower() != "auto" else ""),
                   ("variable APSIM_MODELS", os.environ.get("APSIM_MODELS", ""))):
        if not p:
            continue
        p = os.path.expanduser(p)
        if os.path.isdir(p):           # the APSIM folder or its bin folder was given
            for sub in ("bin/Models.exe", "Models.exe", "bin/Models", "Models", "Contents/Resources/bin/Models"):
                if os.path.isfile(os.path.join(p, sub)):
                    p = os.path.join(p, sub)
                    break
        tried.append(p)
        if os.path.isfile(p):
            return dict(found=True, path=p, version=".".join(map(str, _version(p))) or "?", how=how, docker=False,
                        tried=tried, message="")
        if how == "setting apsim_exe":
            return dict(found=False, path=p, version="", how=how, docker=False, tried=tried,
                        message=f"apsim_exe: no Models program at {p}")
    c = _candidates()
    if c:
        return dict(found=True, path=c[0], version=".".join(map(str, _version(c[0]))) or "?", how="install folder",
                    docker=False, tried=c, others=c[1:], message="")
    w = shutil.which("Models") or shutil.which("Models.exe")
    if w:
        return dict(found=True, path=w, version=".".join(map(str, _version(w))) or "?", how="PATH", docker=False,
                    tried=[w], message="")
    where = {"win32": r"C:\Program Files\APSIM*\bin\Models.exe",
             "darwin": "/Applications/APSIM*.app/Contents/Resources/bin/Models"}.get(sys.platform,
                                                                                  "/usr/local/lib/apsim/*/bin/Models")
    return dict(found=False, path="", version="", how="", docker=False, tried=tried,
                message=f"APSIM not found ({where}). Install APSIM Next Generation, or give the path of Models"
                        f"{'.exe' if sys.platform.startswith('win') else ''} in the Defaults tab (apsim_exe).")


def _command(models: dict, apsimx: Path) -> list[str]:
    if models["docker"]:
        d = str(apsimx.parent.resolve())
        return ["docker", "run", "--rm", "-v", f"{d}:/w", "-w", "/w", models["path"], f"/w/{apsimx.name}"]
    return [models["path"], apsimx.name]


def check_db(db: Path) -> dict:
    """Harvests in one .db: dict(harvests, simulations, years, message)."""
    if not db.exists():
        return dict(harvests=0, simulations=0, years=[], message="APSIM wrote no .db")
    try:
        rep = yields.read_db(db)
    except Exception as e:  # noqa: BLE001
        return dict(harvests=0, simulations=0, years=[], message=str(e))
    if rep.empty:
        return dict(harvests=0, simulations=0, years=[],
                    message="no harvest in the Report table: the period (step 5, Start / End) holds no full season, "
                            "or the crop was never sown (sowing window, soil water)")
    return dict(harvests=int(len(rep)), simulations=int(rep.simulation.nunique()),
                years=sorted({int(d.year) for d in rep.date}), message="")


def clock_period(apsimx: Path) -> str:
    """'2023-01-01 → 2024-01-01' from the first Clock of the file ('' if unreadable)."""
    import json
    try:
        todo = [json.loads(apsimx.read_text(encoding="utf-8-sig"))]
    except Exception:  # noqa: BLE001
        return ""
    while todo:
        n = todo.pop(0)
        if str(n.get("$type", "")).startswith("Models.Clock"):
            return f"{str(n.get('Start', ''))[:10]} → {str(n.get('End', ''))[:10]}"
        todo += n.get("Children") or []
    return ""


def _tail(text: str, n: int = 12) -> str:
    lines = [x for x in text.replace("\r", "").split("\n") if x.strip()]
    err = [x for x in lines if re.search(r"error|exception|fail", x, re.I)]
    return "\n".join((err or lines)[-n:])


def run_files(files: list[Path], models: dict, log_dir: Path, say=None, stop=None) -> list[dict]:
    """Run each .apsimx with Models, one after the other. One dict per file: file, db, status (ok | no_harvest |
    error | cancelled), harvests, simulations, years, seconds, message, log."""
    say = say or (lambda m, f: None)
    stop = stop or (lambda: False)
    log_dir.mkdir(parents=True, exist_ok=True)
    out = []
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)           # no black console window on Windows
    for i, f in enumerate(files):
        say(f"APSIM · {f.name} ({i + 1}/{len(files)})", i / len(files))
        db = f.with_suffix(".db")
        for x in (db, Path(str(db) + "-shm"), Path(str(db) + "-wal")):
            x.unlink(missing_ok=True)                            # never read a .db of an earlier run
        log = log_dir / f"{f.stem}.log"
        t0 = time.time()
        with open(log, "w", encoding="utf-8", errors="replace") as lf:
            p = subprocess.Popen(_command(models, f), cwd=str(f.parent), stdout=lf, stderr=subprocess.STDOUT,
                                 creationflags=flags)
            while p.poll() is None:
                if stop():
                    p.kill()
                    p.wait()
                    out.append(dict(file=f.name, db=db.name, status="cancelled", harvests=0, simulations=0, years=[],
                                    seconds=round(time.time() - t0, 1), message="cancelled", log=log.name))
                    raise Cancelled()
                time.sleep(0.3)
        text = log.read_text(encoding="utf-8", errors="replace")
        r = dict(file=f.name, db=db.name, seconds=round(time.time() - t0, 1), log=log.name, exit_code=p.returncode)
        r.update(check_db(db))
        if p.returncode != 0:
            r.update(status="error", message=f"APSIM stopped with code {p.returncode}: " + (_tail(text) or "no output"))
        elif r["harvests"] == 0:
            per = clock_period(f)
            r.update(status="no_harvest", message=r["message"] + (f" (simulated period {per})" if per else "") + ((" · APSIM said: " + _tail(text, 4)) if
                                                                 re.search(r"error|exception", text, re.I) else ""))
        else:
            r["status"] = "ok"
        out.append(r)
        say(f"APSIM · {f.name} done ({i + 1}/{len(files)})", (i + 1) / len(files))
    return out
