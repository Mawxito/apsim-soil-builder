"""Step 11 - observed LAI from Sentinel-2, at the place and over the period of each simulation.

Same method as vercye_ops (LAI pipeline, STAC option B): Sentinel-2 L2A from Microsoft Planetary Computer, LAI
from the reflectances by the SNAP / LEAF-Toolbox neural network (Weiss & Baret, S2ToolBox ATBD 2016; the 20 m
model vercye uses by default), clouds removed with the L2A scene classification (SCL).

For every region (or soil cluster) of the study:
  * one 20 m analysis grid (UTM) over the region; the crop mask of the region (its own mask, the study mask,
    the RPG parcels or WorldCover cropland, as in step 03) is redrawn on it, inside the region polygon, and for
    a cluster only on the 250 m soil cells of that cluster: the LAI comes from the same fields as the soils;
  * every Sentinel-2 scene of the simulation period (scene cloud cover <= lai_max_cloud) is read on that grid
    (B3, B4, B5, B6, B7, B8A, B11, B12 + SCL), scenes of one day mosaicked; a date is kept only when at least
    lai_min_valid of the crop pixels are clear (SCL 4 vegetation or 5 bare soil);
  * per date: median, mean, p25, p75 of the crop pixels' LAI (optionally the vercye wheat/maize correction).
Outputs (study/lai/): lai_obs.csv (one row per region and date), lai_dates.csv (every scene, kept or not).
compare() matches the simulated LAI of the APSIM output (.db, daily report 'DailyLAI' written in step 10) with it.
"""
from __future__ import annotations

import datetime as dt
import math
import re
import threading
import time
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from pathlib import Path
from typing import Callable

import numpy as np
import pandas as pd

PC_STAC = "https://planetarycomputer.microsoft.com/api/stac/v1"
PC_SAS = "https://planetarycomputer.microsoft.com/api/sas/v1/token/{collection}"
COLLECTION = "sentinel-2-l2a"
BANDS = ["B03", "B04", "B05", "B06", "B07", "B8A", "B11", "B12"]
SCL_CLEAR = (4, 5)                       # vegetation, not vegetated (bare soil)
WHEAT_ADJ = (0.0482, 0.9161, 0.0026)     # vercye 3_analysis_LAI.compute_lai_adjusted (a LAI^2 + b LAI + c)
MAIZE_ADJ = (-0.078, 1.4, -0.18)

# ------------------------------------------------------------------ SNAP S2ToolBox LAI network (auxdata 2_1)
_NORM = np.array([[0, 0.253061520472], [0, 0.290393577911], [0, 0.305398915249],
                  [0.00663797254225, 0.608900395798], [0.0139727270189, 0.753827384323],
                  [0.0266901380821, 0.782011770669], [0.0163880741923, 0.493761397883], [0, 0.49302598446],
                  [0.918595400582, 0.999999999991], [0.342022871159, 0.936206429175],
                  [-0.999999982118, 0.99999999891]])
_DENORM = (0.000319182538301, 14.4675094548)
_W1 = np.array([
    [-0.0234068789665, 0.921655164636, 0.13557654408, -1.9383314724, -3.34249581612, 0.90227764801,
     0.205363538259, -0.0406078447217, -0.0831964097271, 0.260029270774, 0.284761567219],
    [-0.132555480857, -0.139574837334, -1.0146060169, -1.33089003865, 0.0317306245033, -1.43358354132,
     -0.959637898575, 1.13311570655, 0.216603876542, 0.410652303763, 0.0647601555435],
    [0.0860159777249, 0.616648776881, 0.678003876447, 0.141102398645, -0.0966822068835, -1.12883263886,
     0.302189102741, 0.4344949373, -0.0219036994906, -0.228492476802, -0.0394605375898],
    [-0.10936659367, -0.0710462629727, 0.0645824114783, 2.90632523682, -0.673873108979, -3.83805186828,
     1.69597934453, 0.0469502960817, -0.0497096526884, 0.021829545431, 0.0574838271041],
    [-0.08993941616, 0.175395483106, -0.0818473291726, 2.21989536749, 1.71387397514, 0.7130691861,
     0.138970813499, -0.060771761518, 0.124263341255, 0.210086140404, -0.1838781387]])
_B1 = np.array([4.96238030555, 1.41600844398, 1.07589704721, 1.53398826466, 3.02411593076])
_W2 = np.array([-1.50013548973, -0.0962832691215, -0.194935930577, -0.352305895756, 0.0751074158475])
_B2 = 1.09696310708
_EXTREME = (-0.2, 0.0, 8.0)              # tolerance, min, max


def snap_lai(refl: np.ndarray, cos_vz: float, cos_sz: float, cos_raz: float) -> np.ndarray:
    """refl: (8, n) surface reflectances B3 B4 B5 B6 B7 B8A B11 B12 (0-1). Returns LAI (n,), NaN out of range."""
    n = refl.shape[1]
    x = np.vstack([refl, np.full(n, cos_vz), np.full(n, cos_sz), np.full(n, cos_raz)])
    lo, hi = _NORM[:, :1], _NORM[:, 1:]
    xn = 2 * (x - lo) / (hi - lo) - 1
    h = np.tanh(_W1 @ xn + _B1[:, None])
    y = _W2 @ h + _B2
    lai = 0.5 * (y + 1) * (_DENORM[1] - _DENORM[0]) + _DENORM[0]
    tol, mn, mx = _EXTREME
    lai = np.where(lai < mn + tol, np.nan, np.where(lai < mn, mn, lai))
    lai = np.where(lai > mx - tol, np.nan, np.where(lai > mx, mx, lai))
    return lai


def crop_adjust(lai, crop: str):
    a, b, c = WHEAT_ADJ if crop.lower().startswith("wheat") else MAIZE_ADJ
    return a * lai ** 2 + b * lai + c


# ------------------------------------------------------------------ Planetary Computer access
_tok = {"t": None, "exp": 0.0}
_tok_lock = threading.Lock()


def _token() -> str:
    """Anonymous Planetary Computer SAS token, renewed 2 min before its msft:expiry (about 15 min after issue)."""
    import requests
    with _tok_lock:
        if _tok["t"] is None or time.time() > _tok["exp"] - 120:
            r = requests.get(PC_SAS.format(collection=COLLECTION), timeout=60)
            r.raise_for_status()
            js = r.json()
            try:
                exp = dt.datetime.fromisoformat(js["msft:expiry"].replace("Z", "+00:00")).timestamp()
            except (KeyError, ValueError):
                exp = time.time() + 600
            _tok.update(t=js["token"], exp=exp)
        return _tok["t"]


def sign(href: str) -> str:
    return href + ("&" if "?" in href else "?") + _token()


def search(bbox, start: str, end: str, max_cloud: float = 60.0) -> list[dict]:
    """All Sentinel-2 L2A items over bbox (lon/lat) between start and end with scene cloud cover <= max_cloud."""
    import requests
    body = {"collections": [COLLECTION], "bbox": list(bbox), "datetime": f"{start}T00:00:00Z/{end}T23:59:59Z",
            "query": {"eo:cloud_cover": {"lte": max_cloud}}, "limit": 250}
    url, items = f"{PC_STAC}/search", []
    for _ in range(200):
        r = requests.post(url, json=body, timeout=120)
        r.raise_for_status()
        js = r.json()
        items += js.get("features", [])
        nxt = next((l for l in js.get("links", []) if l.get("rel") == "next"), None)
        if not nxt:
            break
        url, body = nxt["href"], nxt.get("body", body)
    return items


def view_angles(item: dict) -> tuple[float, float]:
    """Mean viewing zenith and azimuth (deg) over the bands, from the granule metadata (MTD_TL.xml)."""
    import requests
    try:
        href = item["assets"]["granule-metadata"]["href"]
        xml = requests.get(sign(href), timeout=60).text
        blocks = re.findall(r"<Mean_Viewing_Incidence_Angle[^>]*>(.*?)</Mean_Viewing_Incidence_Angle>", xml, re.S)
        z = [float(re.search(r"<ZENITH_ANGLE[^>]*>([-\d.]+)<", b).group(1)) for b in blocks]
        a = [float(re.search(r"<AZIMUTH_ANGLE[^>]*>([-\d.]+)<", b).group(1)) for b in blocks]
        if z:
            ar = np.deg2rad(a)
            return float(np.mean(z)), float(np.rad2deg(np.arctan2(np.sin(ar).mean(), np.cos(ar).mean())))
    except Exception:  # noqa: BLE001  near-nadir default
        pass
    return 5.0, float(item["properties"].get("s2:mean_solar_azimuth", 0.0))


# ------------------------------------------------------------------ grids and masks
def utm_crs(lon: float, lat: float) -> str:
    zone = int((lon + 180) // 6) + 1
    return f"EPSG:{(32600 if lat >= 0 else 32700) + zone}"


def analysis_grid(geom4326, res: float = 20.0):
    """(crs, transform, width, height) of a res-m UTM grid covering the geometry (lon/lat shapely)."""
    from pyproj import Transformer
    from rasterio.transform import from_origin
    c = geom4326.centroid
    crs = utm_crs(c.x, c.y)
    t = Transformer.from_crs("EPSG:4326", crs, always_xy=True)
    x0, y0, x1, y1 = geom4326.bounds
    xs, ys = t.transform([x0, x1, x0, x1], [y0, y0, y1, y1])
    left, right = math.floor(min(xs) / res) * res, math.ceil(max(xs) / res) * res
    bottom, top = math.floor(min(ys) / res) * res, math.ceil(max(ys) / res) * res
    return crs, from_origin(left, top, res, res), int((right - left) / res), int((top - bottom) / res)


def _warp_read(path, grid, resampling="nearest", band=1):
    import rasterio
    from rasterio.enums import Resampling
    from rasterio.vrt import WarpedVRT
    crs, tr, w, h = grid
    with rasterio.Env(GDAL_DISABLE_READDIR_ON_OPEN="EMPTY_DIR", GDAL_HTTP_MAX_RETRY="4", GDAL_HTTP_RETRY_DELAY="2",
                      GDAL_HTTP_TIMEOUT="60", GDAL_HTTP_CONNECTTIMEOUT="20"):   # a stalled read fails, never hangs
        with rasterio.open(path) as src, WarpedVRT(src, crs=crs, transform=tr, width=w, height=h,
                                                   resampling=getattr(Resampling, resampling)) as v:
            return v.read(band)


def region_mask(geom4326, grid, mask_spec, cells=None, soil_grid=None) -> np.ndarray:
    """Crop pixels of a region on the analysis grid. mask_spec = (path, value, column, codes, origin) as
    Study.mask_for. cells: set of (row, col) 250 m soil cells (clusters) on soil_grid=(crs, transform)."""
    import geopandas as gpd
    from rasterio.features import rasterize
    crs, tr, w, h = grid
    g = gpd.GeoSeries([geom4326], crs=4326).to_crs(crs).iloc[0]
    inside = rasterize([(g, 1)], out_shape=(h, w), transform=tr, fill=0, dtype="uint8").astype(bool)
    path, value, column, codes, origin = mask_spec
    from . import cropmask
    if path and cropmask.is_vector(path):
        b = gpd.GeoSeries([geom4326], crs=4326)
        par = gpd.read_file(path, bbox=tuple(b.to_crs(gpd.read_file(path, rows=1).crs).total_bounds))
        if column and codes:
            par = par[par[column].astype(str).isin([str(c) for c in codes])]
        crop = rasterize([(p, 1) for p in par.to_crs(crs).geometry if p is not None and not p.is_empty],
                         out_shape=(h, w), transform=tr, fill=0, dtype="uint8").astype(bool) if len(par) else \
            np.zeros((h, w), bool)
    elif path:
        crop = _warp_read(path, grid) == int(value)
    elif origin.startswith("worldcereal:"):
        from . import worldcereal
        crop = worldcereal.mask_on_grid(origin.split(":", 1)[1], geom4326.bounds, grid)
    elif origin == "worldcover":
        crop = np.zeros((h, w), bool)
        for u in cropmask._pc_items(geom4326.bounds):
            crop |= _warp_read(u, grid) == cropmask.WORLDCOVER_CROPLAND
    else:
        crop = np.ones((h, w), bool)
    m = inside & crop
    if cells is not None and soil_grid is not None:
        from pyproj import Transformer
        scrs, str_ = soil_grid
        r, c = np.nonzero(m)
        x = tr.c + (c + 0.5) * tr.a
        y = tr.f + (r + 0.5) * tr.e
        X, Y = Transformer.from_crs(crs, scrs, always_xy=True).transform(x, y)
        sr = np.floor((Y - str_.f) / str_.e).astype(int)
        sc = np.floor((X - str_.c) / str_.a).astype(int)
        keep = np.array([(a, b) in cells for a, b in zip(sr, sc)], bool) if len(sr) else np.zeros(0, bool)
        m[:] = False
        m[r[keep], c[keep]] = True
    return m


# ------------------------------------------------------------------ one date
def _reflectance(dn, baseline):
    off = -1000.0 if baseline >= 4.0 else 0.0           # processing baseline >= 04.00: BOA_ADD_OFFSET
    return (dn.astype("float32") + off) / 10000.0


class Cancelled(Exception):
    """The user pressed × (cancel) while a job was running."""


# seconds per Sentinel-2 date, all workers together, measured on the last fetch: first estimate of the next one
SECONDS_PER_DATE = 30.0


def read_date(items: list[dict], grid, mask: np.ndarray, min_valid: float, reader=None,
              adjust: str | None = None, stop=None) -> dict:
    """LAI statistics over the crop pixels for the scenes of one day (mosaicked, first clear pixel wins).
    stop(): True = cancelled, checked between scenes and bands."""
    reader = reader or (lambda href, res: _warp_read(sign(href), grid, res))
    n = int(mask.sum())
    lai = np.full(mask.shape, np.nan, "float32")
    clear_all = np.zeros(mask.shape, bool)
    halt = stop or (lambda: False)
    for it in items:
        if halt():
            raise Cancelled()
        scl = reader(it["assets"]["SCL"]["href"], "nearest")
        clear = np.isin(scl, SCL_CLEAR) & mask & ~clear_all
        if not clear.any():
            continue
        p = it["properties"]
        base = float(p.get("s2:processing_baseline", "0") or 0)
        bands = []
        for b in BANDS:
            if halt():
                raise Cancelled()
            bands.append(_reflectance(reader(it["assets"][b]["href"], "average")[clear], base)[None])
        refl = np.vstack(bands)
        vz, vaz = view_angles(it) if "granule-metadata" in it.get("assets", {}) else (5.0, 0.0)
        sz = float(p.get("s2:mean_solar_zenith", 40.0))
        saz = float(p.get("s2:mean_solar_azimuth", vaz))
        v = snap_lai(refl, math.cos(math.radians(vz)), math.cos(math.radians(sz)), math.cos(math.radians(saz - vaz)))
        lai[clear] = v
        clear_all |= clear
    vals = lai[mask & np.isfinite(lai)]
    if adjust and len(vals):
        vals = crop_adjust(vals, adjust)
    frac = len(vals) / n if n else 0.0
    out = dict(n_crop_px=n, n_clear_px=int(len(vals)), clear_frac=round(frac, 3), kept=bool(frac >= min_valid),
               scenes=len(items), tiles=",".join(sorted({it["properties"].get("s2:mgrs_tile", "") for it in items})),
               scene_cloud_pct=round(float(np.mean([it["properties"].get("eo:cloud_cover", np.nan) for it in items])), 1))
    if len(vals):
        out.update(lai_median=round(float(np.median(vals)), 3), lai_mean=round(float(vals.mean()), 3),
                   lai_p25=round(float(np.percentile(vals, 25)), 3), lai_p75=round(float(np.percentile(vals, 75)), 3))
    return out


def observed_lai(geom4326, mask_spec, start, end, s, cells=None, soil_grid=None, progress=None,
                 search_fn=None, reader_factory=None, stop=None) -> pd.DataFrame:
    """One row per Sentinel-2 date over the region's crop pixels (kept or not). stop(): True = cancel."""
    grid = analysis_grid(geom4326, float(s.lai_resolution))
    mask = region_mask(geom4326, grid, mask_spec, cells, soil_grid)
    note = None
    if not mask.any():                       # no crop pixel (e.g. WorldCover misses the fields): whole region
        mask = region_mask(geom4326, grid, (None, 1, None, (), "none"))
        note = "no crop pixel under the mask: the whole region is used"
    if not mask.any():
        raise ValueError("region smaller than one 20 m pixel")
    if progress:
        progress(0.0, f"searching Sentinel-2 scenes {start} to {end}")
    items = (search_fn or search)(geom4326.bounds, start, end, float(s.lai_max_cloud))
    if stop and stop():
        raise Cancelled()
    by_day: dict[str, list] = {}
    for it in items:
        by_day.setdefault(it["properties"]["datetime"][:10], []).append(it)
    days = sorted(by_day)
    global SECONDS_PER_DATE
    halt = stop or (lambda: False)
    adjust = s.crop if s.lai_crop_adjust else None
    n = max(len(days), 1)
    if progress:
        progress(0.0, f"{len(items)} scenes on {len(days)} dates found, reading them", eta=n * SECONDS_PER_DATE,
                 rate=SECONDS_PER_DATE, dates=len(days))

    def one(d):
        if halt():                           # cancelled: the dates not started yet are skipped at once
            raise Cancelled()
        rd = reader_factory(grid) if reader_factory else None
        try:
            r = read_date(by_day[d], grid, mask, float(s.lai_min_valid), rd, adjust, halt)
        except Cancelled:
            raise
        except Exception as e:  # noqa: BLE001  one bad scene must not stop the season
            r = dict(kept=False, error=str(e)[:200], scenes=len(by_day[d]))
        r["date"] = d
        return r

    t0, rows = time.time(), {}
    ex = ThreadPoolExecutor(max(1, int(s.lai_workers)))
    futs = {ex.submit(one, d): d for d in days}
    pending = set(futs)
    try:
        while pending:
            fin, pending = wait(pending, timeout=0.5, return_when=FIRST_COMPLETED)
            if halt():                       # × pressed: stop now, without waiting for the reads in flight
                raise Cancelled()
            for f in fin:
                rows[futs[f]] = f.result()
            if fin and progress:
                k = len(rows)
                rate = (time.time() - t0) / k            # seconds per date, all workers together
                if k >= 3:
                    SECONDS_PER_DATE = rate
                progress(k / n, f"date {k}/{len(days)} read ({max(futs[f] for f in fin)})",
                         eta=(len(days) - k) * (rate if k >= 3 else SECONDS_PER_DATE), rate=rate, dates=len(days))
    finally:
        ex.shutdown(wait=False, cancel_futures=True)
    rows = [rows[d] for d in days]
    d = pd.DataFrame(rows)
    d.attrs["note"] = note
    if int(mask.sum()) < 25:
        d.attrs["note"] = (note + "; " if note else "") + f"only {int(mask.sum())} crop pixels: curve not representative"
    return d


# ------------------------------------------------------------------ simulated vs observed
def simulated_lai(db_paths, legend: pd.DataFrame) -> pd.DataFrame:
    """Daily simulated LAI per region from APSIM output databases (report 'DailyLAI', or any report with a LAI
    column), soils weighted by legend.weight_used. Returns region, date, lai_sim."""
    import sqlite3
    rows = []
    for p in db_paths:
        con = sqlite3.connect(p)
        try:
            sims = pd.read_sql("SELECT ID, Name FROM _Simulations", con)
            tabs = pd.read_sql("SELECT name FROM sqlite_master WHERE type='table'", con).name.tolist()
            tab = "DailyLAI" if "DailyLAI" in tabs else next(
                (t for t in tabs if not t.startswith("_") and
                 any("lai" in c.lower() for c in pd.read_sql(f'SELECT * FROM "{t}" LIMIT 1', con).columns)), None)
            if tab is None:
                continue
            rep = pd.read_sql(f'SELECT * FROM "{tab}"', con)
        finally:
            con.close()
        dc = next(c for c in rep.columns if c.lower().endswith("today"))
        lc = next(c for c in rep.columns if c.lower().endswith("lai"))
        rep = rep.merge(sims, left_on="SimulationID", right_on="ID")
        rows.append(pd.DataFrame(dict(simulation=rep.Name, date=pd.to_datetime(rep[dc]).dt.strftime("%Y-%m-%d"),
                                      lai=rep[lc].astype(float))))
    if not rows:
        raise ValueError("no LAI found in the APSIM output (run the .apsimx written by Build soils)")
    d = pd.concat(rows).merge(legend[["simulation", "region", "weight_used"]], on="simulation")
    d["wl"] = d.lai * d.weight_used
    g = d.groupby(["region", "date"])
    return (g.wl.sum() / g.weight_used.sum()).rename("lai_sim").reset_index()


def compare(obs: pd.DataFrame, sim: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Observed (kept dates) vs simulated LAI on the same days. Returns (pairs, metrics per region)."""
    o = obs[obs.kept & obs.lai_median.notna()][["region", "date", "lai_median", "lai_p25", "lai_p75"]]
    pairs = o.merge(sim, on=["region", "date"], how="inner")
    met = []
    for reg, g in pairs.groupby("region"):
        e = g.lai_sim - g.lai_median
        met.append(dict(region=reg, n_dates=len(g), rmse=round(float(np.sqrt((e ** 2).mean())), 3),
                        bias=round(float(e.mean()), 3),
                        r=round(float(np.corrcoef(g.lai_sim, g.lai_median)[0, 1]), 3) if len(g) > 2 else None,
                        obs_peak=round(float(g.lai_median.max()), 2), sim_peak=round(float(g.lai_sim.max()), 2)))
    return pairs, pd.DataFrame(met)
