"""Web interface: FastAPI JSON API + one static page (no build step). Runs locally:
    python -m soilbuilder serve            -> http://127.0.0.1:8765
Studies live in folders under --studies (default ./studies); a run happens in a background thread and
reports its progress through /api/studies/{id}/status.
"""
from __future__ import annotations

import io
import json
import math
import re
import shutil
import tempfile
import threading
import traceback
import zipfile
from pathlib import Path

import numpy as np

try:  # module level: with "from __future__ import annotations" FastAPI resolves UploadFile in the module globals
    from fastapi import File, Request, UploadFile
except ImportError:  # pragma: no cover  (CLI without the web extras)
    File = Request = UploadFile = None

from . import __version__, apsim, lai, methods, parcels, presets, ptf_regions, ptfs, soilgrids
from .library import Library
from .pipeline import STEPS, Study, finite, memo_read

STATIC = Path(__file__).resolve().parent / "static"
DOCS = {"worldcereal": Path(__file__).resolve().parent / "data" / "worldcereal_annex.md"}


def md_to_html(md: str) -> str:
    """Tiny Markdown subset (headings, paragraphs, lists, pipe tables, **bold**, *italic*, `code`) for the annexes."""
    import html as h

    def inline(s):
        s = h.escape(s)
        s = re.sub(r"`([^`]+)`", r"<code>\1</code>", s)
        s = re.sub(r"\*\*([^*]+)\*\*", r"<b>\1</b>", s)
        return re.sub(r"\*([^*]+)\*", r"<i>\1</i>", s)
    out, para, lst, tbl = [], [], [], []

    def flush():
        if para:
            out.append(f"<p>{inline(' '.join(para))}</p>"); para.clear()
        if lst:
            out.append("<ul>" + "".join(f"<li>{inline(x)}</li>" for x in lst) + "</ul>"); lst.clear()
        if tbl:
            rows = [[c.strip() for c in r.strip().strip("|").split("|")] for r in tbl if not re.match(r"^\|[-| :]+\|$", r.strip())]
            out.append("<table><thead><tr>" + "".join(f"<th>{inline(c)}</th>" for c in rows[0]) + "</tr></thead><tbody>" +
                       "".join("<tr>" + "".join(f"<td>{inline(c)}</td>" for c in r) + "</tr>" for r in rows[1:]) + "</tbody></table>")
            tbl.clear()
    for line in md.splitlines():
        if line.startswith("#"):
            flush(); n = len(line) - len(line.lstrip("#")); out.append(f"<h{n}>{inline(line[n:].strip())}</h{n}>")
        elif line.startswith("|"):
            if para or lst:
                flush()
            tbl.append(line)
        elif line.startswith("- "):
            if para or tbl:
                flush()
            lst.append(line[2:])
        elif line.startswith("  ") and lst:
            lst[-1] += " " + line.strip()
        elif not line.strip():
            flush()
        else:
            if tbl:
                flush()
            para.append(line.strip())
    flush()
    return "\n".join(out)
_jobs: dict[str, dict] = {}
_threads: dict[str, threading.Thread] = {}
_lock = threading.Lock()


_clean = finite      # NaN/inf -> None, recursively (JSON has no NaN)


def _regions_geojson(path):
    import geopandas as gpd
    return json.loads(gpd.read_file(path, layer="regions").to_json())


def _fast_json(obj, status_code=200):
    """JSON response serialised in one json.dumps call (FastAPI's jsonable_encoder walks every value in Python
    first, slow on the large study payloads). Same output as FastAPI's JSONResponse."""
    from fastapi.encoders import jsonable_encoder
    from fastapi.responses import Response
    body = json.dumps(obj, ensure_ascii=False, allow_nan=False, separators=(",", ":"), default=jsonable_encoder)
    return Response(body.encode("utf-8"), status_code=status_code, media_type="application/json")


class _Compress:
    """gzip for the page, the JSON API and the text files. Large JSON (study, cluster cells, tables) shrinks 5-8
    times. Left out: the crop cells (stored already compressed), zips and PNG figures (compressed already)."""

    def __init__(self, app):
        from starlette.middleware.gzip import GZipMiddleware
        self.app, self.gz = app, GZipMiddleware(app, minimum_size=1024, compresslevel=5)

    async def __call__(self, scope, receive, send):
        path = scope.get("path", "") if scope["type"] == "http" else ""
        if path.endswith(("/cropcells", "/zip")) or "/figure/" in path:
            return await self.app(scope, receive, send)
        return await self.gz(scope, receive, send)


def _mask_info(path, column=None):
    """Describe a crop mask (raster or parcels); raises HTTPException if unreadable."""
    from fastapi import HTTPException
    from . import cropmask
    try:
        if cropmask.is_vector(path):
            import pyogrio
            i = pyogrio.read_info(path)
            cols = list(i["fields"])
            if column and column not in cols:
                raise ValueError(f"column '{column}' not found ({', '.join(cols[:15])})")
            return dict(kind="parcels", crs=str(i["crs"]), features=int(i["features"]), columns=cols[:30])
        import rasterio
        with rasterio.open(path) as r:
            return dict(kind="raster", crs=str(r.crs), res=abs(r.transform.a), size=[r.width, r.height])
    except Exception as e:  # noqa: BLE001
        raise HTTPException(400, f"cannot open mask: {e}")


def _slug(s: str) -> str:
    return re.sub(r"[^a-z0-9_-]+", "-", s.lower()).strip("-")[:60] or "study"


def create_app(studies_dir="studies"):
    from fastapi import Body, FastAPI, File, HTTPException, Request, UploadFile
    from fastapi.responses import FileResponse, HTMLResponse, Response
    from fastapi.staticfiles import StaticFiles

    root = Path(studies_dir).resolve()
    root.mkdir(parents=True, exist_ok=True)
    presets.USER_PATH = root / "presets.json"      # user presets, shared by the studies of this folder
    app = FastAPI(title="APSIM soil builder", version=__version__)
    app.add_middleware(_Compress)
    app.mount("/static", StaticFiles(directory=STATIC), name="static")

    def study(sid) -> Study:
        f = root / sid
        if not (f / "study.json").exists():
            raise HTTPException(404, f"study '{sid}' not found")
        return Study.open(f)

    @app.get("/", response_class=HTMLResponse)
    def index():
        # ?v=<newest mtime of the app files>: after an update the browser fetches the new JS/CSS instead of
        # mixing a fresh index.html with cached scripts (blank page)
        stamp = str(int(max(f.stat().st_mtime for f in STATIC.glob("*.*"))))
        html = (STATIC / "index.html").read_text(encoding="utf-8").replace("{{VERSION}}", __version__)
        html = re.sub(r'(/static/[\w./-]+\.(?:js|css))"', rf'\1?v={stamp}"', html)
        return HTMLResponse(html, headers={"Cache-Control": "no-cache"})

    @app.get("/annex/{name}", response_class=HTMLResponse)
    def doc(name: str):
        """Annexes shown from the app (e.g. /annex/worldcereal: what the WorldCereal crop masks can tell)."""
        f = DOCS.get(name)
        if not f:
            raise HTTPException(404, "no such document")
        body = md_to_html(f.read_text(encoding="utf-8"))
        return ("<!DOCTYPE html><html lang='en'><head><meta charset='utf-8'><meta name='viewport' "
                "content='width=device-width, initial-scale=1'><title>APSIM soil builder · annex</title>"
                "<link rel='stylesheet' href='/static/style.css'><script>document.documentElement.dataset.theme="
                "localStorage.getItem('theme')||(matchMedia('(prefers-color-scheme: dark)').matches?'dark':'light')"
                "</script></head><body class='doc'><article>" + body + "</article></body></html>")

    @app.get("/api/meta")
    def meta():
        return dict(version=__version__, steps=STEPS, regions=ptf_regions.REGIONS,
                    ptfs=[dict(id=k, name=p.label or p.name, executable=p.executable, note=p.note, origin=p.origin, reference=p.reference)
                          for k, p in ptfs.CATALOGUE.items()],
                    ranking=ptf_regions.ranking_table(), euptf=ptfs.euptf_status(),
                    crops={k: dict(label=v[0], apsim=v[1], codes=v[2]) for k, v in parcels.CROPS.items()},
                    countries=parcels.country_table()[0], continents=parcels.country_table()[1],
                    presets=presets.table())

    @app.get("/api/sggrid")
    def sg_grid(w: float, s: float, e: float, n: float, max_cells: int = 40000):
        """The SoilGrids 250 m pixel grid (Homolosine) inside a lon/lat box, as lon/lat lines for the map."""
        from pyproj import Transformer
        from rasterio.warp import transform_bounds
        res = soilgrids.NATIVE
        x0, y0, x1, y1 = transform_bounds("EPSG:4326", soilgrids._crs(), w, s, e, n, densify_pts=21)
        i0, i1 = math.floor(x0 / res), math.ceil(x1 / res)
        j0, j1 = math.floor(y0 / res), math.ceil(y1 / res)
        if (i1 - i0) * (j1 - j0) > max_cells:
            return dict(type="FeatureCollection", features=[], too_many=True)
        back = Transformer.from_crs(soilgrids._crs(), "EPSG:4326", always_xy=True)
        feats = []
        ys = np.linspace(j0 * res, j1 * res, 8)
        for i in range(i0, i1 + 1):
            lo, la = back.transform(np.full(ys.size, i * res), ys)
            feats.append([[round(a, 6), round(b, 6)] for a, b in zip(lo, la)])
        xs = np.linspace(i0 * res, i1 * res, 8)
        for j in range(j0, j1 + 1):
            lo, la = back.transform(xs, np.full(xs.size, j * res))
            feats.append([[round(a, 6), round(b, 6)] for a, b in zip(lo, la)])
        return dict(type="FeatureCollection", too_many=False, features=[dict(
            type="Feature", properties={}, geometry=dict(type="MultiLineString", coordinates=feats))])

    @app.get("/api/locate")
    def locate(lat: float, lon: float):
        pl = ptf_regions.locate(lat, lon)
        plan = ptf_regions.plan(pl.ptf_region, pl.iso3).to_dict() if pl.ptf_region else None
        return _clean(dict(place=pl.__dict__, plan=plan))

    lib = Library(root)

    def _summary(d: dict, f: Path) -> dict:
        """One study as the home screen lists it (read from study.json only: fast for hundreds of studies)."""
        sd = f.parent
        try:
            j = json.loads(f.read_text(encoding="utf-8"))
        except ValueError:
            j = {"settings": {}}
        s = j.get("settings", {})
        nm = s.get("name") or sd.name
        soils = sd / "apsim" / "soils.json"
        st = f.stat()
        modified = max(st.st_mtime, soils.stat().st_mtime if soils.exists() else 0)
        area = ("points", len(j["points"])) if j.get("points") else ("regions", None) if j.get("regions_file") else (None, None)
        job = _jobs.get(sd.name) or {}
        return dict(id=sd.name, name=sd.name if nm == "study" else nm, done=soils.exists(),
                    running=job.get("state") == "running", modified=modified, country=s.get("country", ""),
                    crop_type=s.get("crop_type", ""), area=area[0], n_points=area[1],
                    simulations=(sd / "simulations").exists(), lai=(sd / "lai" / "lai_obs.csv").exists(),
                    **lib.entry(d, sd.name, st.st_ctime))

    def _studies(d: dict) -> list[dict]:
        out = [_summary(d, f) for f in root.glob("*/study.json")]
        return sorted(out, key=lambda x: x["modified"], reverse=True)

    @app.get("/api/studies")
    def list_studies():
        return _studies(lib.read())

    @app.get("/api/library")
    def library():
        """Home screen: folders + every study with its folder, pin, dates and status."""
        d = lib.read()
        folders = [dict(id=k, name=v["name"], parent=v.get("parent") if v.get("parent") in d["folders"] else None,
                        created=v.get("created")) for k, v in d["folders"].items()]
        return dict(folders=sorted(folders, key=lambda x: x["name"].lower()), studies=_studies(d))

    @app.post("/api/library/folders")
    def add_folder(body: dict = Body(...)):
        try:
            return dict(id=lib.add_folder(body.get("name", ""), body.get("parent")))
        except KeyError as e:
            raise HTTPException(404, str(e))

    @app.patch("/api/library/folders/{fid}")
    def update_folder(fid: str, body: dict = Body(...)):
        try:
            lib.update_folder(fid, name=body.get("name"), **({"parent": body["parent"]} if "parent" in body else {}))
        except KeyError as e:
            raise HTTPException(404, str(e))
        except ValueError as e:
            raise HTTPException(400, str(e))
        return dict(ok=True)

    @app.delete("/api/library/folders/{fid}")
    def delete_folder(fid: str):
        """The folder goes; what it held moves up one level (studies are never deleted with a folder)."""
        try:
            lib.delete_folder(fid)
        except KeyError as e:
            raise HTTPException(404, str(e))
        return dict(ok=True)

    def _new_id(name: str) -> str:
        sid, k = _slug(name), 1
        while (root / sid).exists():
            k += 1
            sid = f"{_slug(name)}-{k}"
        return sid

    @app.post("/api/studies")
    def new_study(body: dict = Body(...)):
        name = (body.get("name") or "study").strip() or "study"
        sid = _new_id(name)
        st = Study.open(root / sid)
        st.settings.name = name
        st.save()
        try:
            lib.update_study(sid, folder=body.get("folder"), description=body.get("description", ""))
        except KeyError:
            lib.update_study(sid, folder=None)
        return dict(id=sid)

    @app.patch("/api/studies/{sid}")
    def update_study(sid: str, body: dict = Body(...)):
        """Rename, move to a folder, pin / unpin, describe."""
        st = study(sid)
        if "name" in body:
            name = str(body["name"] or "").strip()
            if not name:
                raise HTTPException(400, "a study needs a name")
            st.settings.name = name
            st.save()
        meta = {k: body[k] for k in ("folder", "pinned", "description") if k in body}
        try:
            lib.update_study(sid, **meta)
        except KeyError as e:
            raise HTTPException(404, str(e))
        return dict(ok=True)

    @app.post("/api/studies/{sid}/duplicate")
    def duplicate_study(sid: str, body: dict = Body(default={})):
        """A full copy (settings, inputs and results), in the same folder unless another is given."""
        src = study(sid)
        if _jobs.get(sid, {}).get("state") == "running":
            raise HTTPException(409, "the study is running; duplicate it when the run ends")
        name = (body.get("name") or f"{src.settings.name} (copy)").strip()
        nid = _new_id(name)
        shutil.copytree(root / sid, root / nid)
        st = Study.open(root / nid)
        st.settings.name = name
        st.save()
        d = lib.read()
        old = d["studies"].get(sid, {})
        folder = body["folder"] if "folder" in body else old.get("folder")
        try:
            lib.update_study(nid, folder=folder, description=old.get("description", ""))
        except KeyError:
            lib.update_study(nid, folder=None)
        return dict(id=nid)

    @app.delete("/api/studies/{sid}")
    def delete_study(sid: str):
        study(sid)
        if _jobs.get(sid, {}).get("state") == "running":
            raise HTTPException(409, "the study is running; delete it when the run ends")
        shutil.rmtree(root / sid)
        lib.forget(sid)
        return dict(ok=True)

    @app.get("/api/methods")
    def get_methods(sid: str | None = None):
        """Methods & choices (what, why, source, reliability), with the study's values when sid is given."""
        return methods.entries(study(sid).settings if sid else None)

    @app.get("/api/studies/{sid}")
    def get_study(sid: str):
        st = study(sid)
        regions = memo_read(st.p(st.regions_file), "geojson", _regions_geojson) if st.regions_file else None
        out = _clean(dict(id=sid, settings=st.settings.to_dict(), mask_file=st.mask_file,
                          template_file=st.template_file, points=st.points, region_masks=st.region_masks,
                          job=_jobs.get(sid), crop_key=st.crop_key()))
        out.update(regions=_clean(regions), results=st.results())     # results: cleaned once, when read
        return _fast_json(out)

    @app.post("/api/studies/{sid}/settings")
    def set_settings(sid: str, body: dict = Body(...)):
        st = study(sid)
        try:
            st.settings.update(body)
        except (KeyError, ValueError) as e:
            raise HTTPException(400, str(e))
        st.save()
        return st.settings.to_dict()

    @app.post("/api/studies/{sid}/regions/geojson")
    def set_regions_geojson(sid: str, body: dict = Body(...)):
        st = study(sid)
        g = st.set_regions(body, body.get("column"))
        return json.loads(g.to_json())

    @app.post("/api/studies/{sid}/regions/file")
    async def set_regions_file(sid: str, file: UploadFile = File(...), column: str | None = None):
        st = study(sid)
        d = st.p("inputs", "upload")
        shutil.rmtree(d, ignore_errors=True)
        d.mkdir(parents=True)
        data = await file.read()
        name = Path(file.filename or "regions").name
        if name.lower().endswith(".zip"):
            zipfile.ZipFile(io.BytesIO(data)).extractall(d)
            cands = [p for ext in ("*.shp", "*.gpkg", "*.geojson", "*.json") for p in d.rglob(ext)]
            if not cands:
                raise HTTPException(400, "no .shp / .gpkg / .geojson in the zip")
            path = cands[0]
        else:
            path = d / name
            path.write_bytes(data)
        try:
            g = st.set_regions(str(path), column)
        except Exception as e:  # noqa: BLE001
            raise HTTPException(400, f"cannot read regions: {e}")
        return json.loads(g.to_json())

    @app.post("/api/studies/{sid}/points")
    def set_points(sid: str, body: list = Body(...)):
        st = study(sid)
        pts = [dict(name=str(p.get("name") or f"P{i + 1}"), lat=float(p["lat"]), lon=float(p["lon"]))
               for i, p in enumerate(body)]
        st.set_points(pts)
        return pts

    @app.post("/api/studies/{sid}/mask")
    def set_mask(sid: str, body: dict = Body(...)):
        """Crop mask = a path on this computer (masks are often GB-sized: never uploaded)."""
        st = study(sid)
        path = (body.get("path") or "").strip()
        info = _mask_info(path, st.settings.mask_column) if path else None
        st.mask_file = path or None
        st.save()
        return dict(mask_file=st.mask_file, info=info)

    @app.post("/api/studies/{sid}/region_mask")
    def set_region_mask(sid: str, body: dict = Body(...)):
        """Own crop mask for one region: {"region": name, "path": "/path/mask.tif" or "", "value": 1}."""
        st = study(sid)
        region, path = body.get("region"), (body.get("path") or "").strip()
        if not st.regions_file or region not in set(st.regions().region):
            raise HTTPException(400, f"unknown region '{region}'")
        rm = dict(st.region_masks or {})
        info = None
        if path:
            info = _mask_info(path, body.get("column"))
            codes = body.get("codes") or []
            if isinstance(codes, str):
                codes = [c.strip() for c in codes.split(",") if c.strip()]
            rm[region] = dict(path=path, value=int(body.get("value") or st.settings.crop_mask_value),
                              column=body.get("column") or None, codes=codes)
        else:
            rm.pop(region, None)
        st.region_masks = rm or None
        st.save()
        return dict(region_masks=st.region_masks, info=info)

    @app.post("/api/studies/{sid}/template")
    async def set_template(sid: str, file: UploadFile = File(...)):
        st = study(sid)
        data = await file.read()
        try:
            doc = json.loads(data.decode("utf-8-sig"))
            assert "Soil" in json.dumps(doc)[:10 ** 8]
        except Exception:  # noqa: BLE001
            raise HTTPException(400, "not an .apsimx file with a Soil node")
        st.p("inputs").mkdir(exist_ok=True)
        st.p("inputs", "template.apsimx").write_bytes(data)
        st.template_file = "inputs/template.apsimx"
        st.save()
        return dict(template_file=st.template_file, name=file.filename)

    @app.post("/api/studies/{sid}/run")
    def run(sid: str, body: dict = Body(default={})):
        st = study(sid)
        job = _new_job(sid, dict(state="running", message="starting", fraction=0.0, error=None, kind="run"))
        prog = _prog(job)

        def work():
            try:
                log = st.run(int(body.get("upto", 10)), prog, bool(body.get("force_download")))
                _end(job, state="done", message="done", fraction=1.0, warnings=log.get("warnings", []))
            except lai.Cancelled:
                _end(job, state="cancelled", message="cancelled")
            except Exception as e:  # noqa: BLE001
                _end(job, state="error", error=str(e), trace=traceback.format_exc()[-2000:])

        _start(sid, work)
        return job

    def _new_job(sid, job):
        """A new job, unless one is running or a cancelled one is still winding down (its thread alive)."""
        with _lock:
            if _jobs.get(sid, {}).get("state") == "running":
                raise HTTPException(409, "already running")
            th = _threads.get(sid)
            if th is not None and th.is_alive():
                raise HTTPException(409, "the cancelled job is still stopping, try again in a few seconds")
            _jobs[sid] = job
        return job

    def _start(sid, work):
        th = threading.Thread(target=work, daemon=True)
        _threads[sid] = th
        th.start()

    def _end(job, **kw):
        """Final state of a job; a job already cancelled by × stays 'cancelled'."""
        if job.get("cancel"):
            kw = dict(state="cancelled", message=job.get("message") or "cancelled", eta=None)
        job.update(**kw)

    def _prog(job):
        """Progress callback of a job; raises lai.Cancelled once the user pressed × (cancel)."""
        def prog(m, f):
            if job.get("cancel"):
                raise lai.Cancelled()
            job.update(message=m, fraction=float(f))
        return prog

    def _job(sid, kind, first, fn, done_msg):
        job = _new_job(sid, dict(state="running", message=first, fraction=0.0, error=None, kind=kind))
        prog = _prog(job)

        def work():
            try:
                info = fn(prog)
                _end(job, state="done", message=done_msg, fraction=1.0, kind=kind,
                     warnings=info.get("warnings", []), info=_clean(info))
            except lai.Cancelled:
                _end(job, state="cancelled", message="cancelled", kind=kind)
            except Exception as e:  # noqa: BLE001
                _end(job, state="error", error=str(e), trace=traceback.format_exc()[-2000:], kind=kind)

        _start(sid, work)
        return job

    @app.get("/api/admin")
    def admin(country: str, level: int = 1):
        """Names and boxes of a country's administrative units (geoBoundaries)."""
        try:
            a = parcels.admin_units(country, level)
        except Exception as e:  # noqa: BLE001
            raise HTTPException(400, str(e))
        return [dict(name=r.name, bbox=[round(float(v), 3) for v in r.geometry.bounds]) for r in a.itertuples()]

    @app.post("/api/studies/{sid}/regions/admin")
    def set_regions_admin(sid: str, body: dict = Body(...)):
        """Area = chosen administrative units: {"country": "FR", "level": 2, "names": ["Jura", "Doubs"]}."""
        st = study(sid)
        a = parcels.admin_units(body["country"], int(body.get("level", 1)))
        sel = a[a.name.isin(body.get("names") or [])]
        if sel.empty:
            raise HTTPException(400, "choose at least one unit")
        gj = json.loads(sel.rename(columns={"name": "region"}).to_json(drop_id=True))
        st.set_regions(gj, "region")
        st.settings.country = body["country"].upper()
        st.save()
        return dict(regions=list(sel.name))

    def _png(data, name, st):
        st.p("figures").mkdir(exist_ok=True)
        st.p("figures", name).write_bytes(data)
        return Response(data, media_type="image/png", headers={"Content-Disposition": f'inline; filename="{name}"'})

    @app.get("/api/studies/{sid}/figure/{what}")
    def figure(sid: str, what: str, region: str | None = None, start: str | None = None, end: str | None = None,
               mode: str = "overlay", zoom_km: float = 5.0):
        """mask.png, clusters.png, lai.png (mode overlay | side | obs | sim) or lai.zip (both curves apart)."""
        from . import figures
        st = study(sid)
        try:
            if what == "mask.png":
                if not st.p("crop_by_region.tif").exists():
                    raise ValueError("generate the crop mask first")
                return _png(figures.mask_figure(st, zoom_km), f"{st.folder.name}_mask.png", st)
            if what == "clusters.png":
                if not st.p("subregions.csv").exists():
                    raise ValueError("generate the clusters first")
                return _png(figures.clusters_figure(st, zoom_km), f"{st.folder.name}_clusters.png", st)
            if what == "lai.png":
                return _png(st.lai_figure(region, start, end, mode), f"{st.folder.name}_lai_{mode}.png", st)
            if what == "lai.csv":
                name = f"{st.folder.name}_lai{'_' + region if region else ''}.csv"
                return Response(st.lai_csv(region, start, end), media_type="text/csv",
                                headers={"Content-Disposition": f'attachment; filename="{name}"'})
            if what == "lai.zip":
                buf = io.BytesIO()
                with zipfile.ZipFile(buf, "w") as z:
                    for m in ("obs", "sim"):
                        z.writestr(f"{st.folder.name}_lai_{'sentinel2' if m == 'obs' else 'apsim'}.png",
                                   st.lai_figure(region, start, end, m))
                return Response(buf.getvalue(), media_type="application/zip",
                                headers={"Content-Disposition": f'attachment; filename="{st.folder.name}_lai.zip"'})
        except (ValueError, FileNotFoundError) as e:
            raise HTTPException(400, str(e))
        raise HTTPException(404)

    @app.get("/api/studies/{sid}/inputs")
    def inputs(sid: str, simulation: str | None = None):
        try:
            return _clean(study(sid).apsim_inputs(simulation))
        except ValueError as e:
            raise HTTPException(400, str(e))

    @app.get("/api/studies/{sid}/defaults")
    def get_defaults(sid: str):
        return study(sid).defaults()

    @app.post("/api/studies/{sid}/defaults")
    def post_defaults(sid: str, body: dict = Body(...)):
        try:
            return study(sid).set_defaults(body.get("values"), bool(body.get("reset")))
        except (KeyError, ValueError) as e:
            raise HTTPException(400, str(e))

    @app.post("/api/studies/{sid}/preset")
    def post_preset(sid: str, body: dict = Body(...)):
        st = study(sid)
        try:
            return st.preset_action(body.get("action", ""), body.get("name"), body.get("id"))
        except (KeyError, ValueError) as e:
            raise HTTPException(400, e.args[0] if isinstance(e, KeyError) and e.args else str(e))

    @app.get("/api/presets")
    def get_presets():
        return presets.table()

    @app.get("/api/studies/{sid}/masksource")
    def mask_source(sid: str):
        return study(sid).mask_source()

    @app.post("/api/studies/{sid}/cropmask")
    def crop_mask(sid: str):
        st = study(sid)
        return _job(sid, "mask", "03 crop mask · starting", st.generate_mask, "Crop mask ready")

    @app.post("/api/studies/{sid}/clusters")
    def clusters(sid: str, body: dict = Body(default={})):
        st = study(sid)
        return _job(sid, "clusters", "04 clusters · starting", lambda p: st.generate_clusters(body.get("k"), p),
                    "Clusters ready")

    @app.get("/api/studies/{sid}/cropcells")
    def crop_cells(sid: str, request: Request):
        """Crop mask cells (GeoJSON), served from a gzipped cache; ETag = the mask raster's date and size."""
        import gzip
        st = study(sid)
        etag = f'"{st.crop_key() or "none"}"'
        hdr = {"ETag": etag, "Cache-Control": "no-cache"}
        if request.headers.get("if-none-match") == etag:
            return Response(status_code=304, headers=hdr)
        body = st.crop_cells_gz()
        if "gzip" in request.headers.get("accept-encoding", ""):
            return Response(body, media_type="application/json", headers={**hdr, "Content-Encoding": "gzip",
                                                                            "Vary": "Accept-Encoding"})
        return Response(gzip.decompress(body), media_type="application/json", headers=hdr)

    @app.post("/api/studies/{sid}/lai")
    def run_lai(sid: str):
        st = study(sid)
        job = _new_job(sid, dict(state="running", message="11 Sentinel-2 LAI · searching scenes", fraction=0.0,
                                 error=None, kind="lai", eta=None))
        prog = _prog(job)
        st.stop = lambda: bool(job.get("cancel"))
        st.eta = lambda sec: job.update(eta=round(float(sec)))      # estimated seconds left, whole fetch

        def work():
            try:
                info = st.fetch_lai(prog)
                _end(job, state="done", message="Sentinel-2 LAI done", fraction=1.0, eta=0,
                     warnings=info.get("warnings", []), kind="lai")
            except lai.Cancelled:
                _end(job, state="cancelled", message="Sentinel-2 LAI cancelled", kind="lai")
            except Exception as e:  # noqa: BLE001
                _end(job, state="error", error=str(e), trace=traceback.format_exc()[-2000:], kind="lai")

        _start(sid, work)
        return job

    @app.get("/api/studies/{sid}/apsim")
    def apsim_status(sid: str):
        """Tab APSIM: is APSIM installed (where, which version), the .apsimx to run, the .db already written."""
        return _clean(study(sid).apsim_status())

    @app.post("/api/studies/{sid}/apsim/run")
    def apsim_run_all(sid: str):
        """Run every .apsimx of the last Build soils with APSIM (Models), check the .db, load them in Yield."""
        st = study(sid)
        job = _new_job(sid, dict(state="running", message="APSIM · starting", fraction=0.0, error=None, kind="apsim"))
        prog = _prog(job)

        def work():
            try:
                info = st.run_apsim(prog, stop=lambda: bool(job.get("cancel")))
                _end(job, state="done", message="APSIM run done", fraction=1.0, kind="apsim",
                     warnings=info.get("warnings", []), info=_clean(info))
            except lai.Cancelled:
                _end(job, state="cancelled", message="APSIM run cancelled", kind="apsim")
            except Exception as e:  # noqa: BLE001
                _end(job, state="error", error=str(e), trace=traceback.format_exc()[-2000:], kind="apsim")

        _start(sid, work)
        return job

    @app.post("/api/studies/{sid}/apsim_db")
    async def apsim_db(sid: str, files: list[UploadFile] = File(...)):
        st = study(sid)
        d = st.p("apsimx", "simulations", "outputs")
        d.mkdir(parents=True, exist_ok=True)
        paths = []
        for f in files:
            name = Path(f.filename or "out.db").name
            if not name.lower().endswith(".db"):
                raise HTTPException(400, f"{name}: expected the APSIM output .db")
            (d / name).write_bytes(await f.read())
            paths.append(d / name)
        try:
            return st.compare_lai(paths)
        except Exception as e:  # noqa: BLE001
            raise HTTPException(400, str(e))

    @app.post("/api/studies/{sid}/yield")
    async def yield_files(sid: str, files: list[UploadFile] = File(...)):
        """Tab Yield: the APSIM .db files (or a .zip of them), and optionally observed yields (.csv)."""
        st = study(sid)
        try:
            return _clean(st.add_yield_files([(f.filename or "", await f.read()) for f in files]))
        except (ValueError, zipfile.BadZipFile) as e:
            raise HTTPException(400, str(e))

    @app.post("/api/studies/{sid}/yield/compute")
    def yield_compute(sid: str):
        try:
            return _clean(study(sid).compute_yield())
        except ValueError as e:
            raise HTTPException(400, str(e))

    @app.post("/api/studies/{sid}/yield/observed")
    def yield_observed(sid: str, body: dict = Body(default={})):
        """Fetch the observed yields of the study's regions (Agreste, Eurostat, CY-Bench, FAOSTAT) and compare."""
        st = study(sid)
        return _job(sid, "observed", "observed yields · starting",
                    lambda p: st.fetch_observed(body.get("source"), p), "Observed yields fetched")

    @app.delete("/api/studies/{sid}/yield")
    def yield_clear(sid: str, what: str = "all"):
        try:
            return _clean(study(sid).clear_yield(what))
        except ValueError as e:
            raise HTTPException(400, str(e))

    @app.post("/api/studies/{sid}/cancel")
    def cancel(sid: str):
        """× next to the progress bar: the running job stops at its next step (a date, a region, a download)."""
        j = _jobs.get(sid)
        if not j or j.get("state") != "running":
            return j or dict(state="idle")
        # shown as cancelled at once; the thread stops at its next check (a date, a band, a download) in the background
        j.update(cancel=True, state="cancelled", message="cancelled", eta=None)
        return j

    @app.get("/api/studies/{sid}/sowing")
    def sowing(sid: str):
        """Hover on Build soils: cultivar, sowing windows and period that the build will write."""
        return _clean(apsim.sowing_summary(study(sid).settings))

    @app.get("/api/studies/{sid}/status")
    def status(sid: str):
        return _jobs.get(sid, dict(state="idle"))

    @app.get("/api/studies/{sid}/file")
    def get_file(sid: str, path: str):
        st = study(sid)
        f = (st.folder / path).resolve()
        if st.folder.resolve() not in f.parents or not f.is_file():
            raise HTTPException(404)
        return FileResponse(f, filename=f.name)

    @app.get("/api/studies/{sid}/zip")
    def get_zip(sid: str, what: str = "all"):
        st = study(sid)
        buf = io.BytesIO()
        if what == "db":                                # the APSIM outputs (.db) of the last run, flat
            d = st.folder / "apsimx" / "simulations"
            dbs = sorted(d.glob("*.db")) if d.is_dir() else []
            if not dbs:
                raise HTTPException(404, "no .db yet: run APSIM first (tab APSIM)")
            with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
                for f in dbs + [x for x in (d / "apsim_run.json", d / "legend.csv") if x.exists()]:
                    z.write(f, f"{sid}_apsim_db/{f.name}")
            return Response(buf.getvalue(), media_type="application/zip",
                            headers={"Content-Disposition": f'attachment; filename="{sid}_apsim_db.zip"'})
        if what == "simulations":                       # just the ready-to-run APSIM files, flat
            d = st.folder / "apsimx" / "simulations"
            if not d.is_dir():
                raise HTTPException(404, "no simulations yet: run Build soils")
            with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
                for f in sorted(d.iterdir()):
                    if f.is_file():
                        z.write(f, f"{sid}_apsim/{f.name}")
            return Response(buf.getvalue(), media_type="application/zip",
                            headers={"Content-Disposition": f'attachment; filename="{sid}_apsim_simulations.zip"'})
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
            for f in st.folder.rglob("*"):
                rel = f.relative_to(st.folder)
                if f.is_file() and rel.parts[0] not in ("soilgrids", "inputs") and "old_builds" not in rel.parts \
                        and not f.name.endswith(".gz"):
                    z.write(f, rel)
        return Response(buf.getvalue(), media_type="application/zip",
                        headers={"Content-Disposition": f'attachment; filename="{sid}_apsim_soils.zip"'})

    return app


def serve(host="127.0.0.1", port=8765, studies="studies"):
    import uvicorn
    print(f"APSIM soil builder {__version__}: http://{host}:{port}")
    uvicorn.run(create_app(studies), host=host, port=port, log_level="warning")
