"""Step 02 - SoilGrids 2.0 for any area of the world (or one point), on the native 250 m grid.

Two sources, same output (one int16 GeoTIFF per property x depth, ISRIC units, nodata -32768):
  vrt  Cloud-optimised GeoTIFFs behind https://files.isric.org/soilgrids/latest/data/<prop>/<prop>_<depth>_mean.vrt
       read through GDAL /vsicurl/: only the needed window is transferred; overviews give 500 m / 1 km
       for very large areas. Default.
  wcs  https://maps.isric.org/mapserv?map=/map/<prop>.map (WCS 2.0.1), the Alsace method.
Grid: Interrupted Goode Homolosine (ESRI:54052 = ISRIC's EPSG:152160), origin on 250 m multiples, so every
download of the world lands on the same pixels. Homolosine is equal-area: one pixel = res^2 everywhere.
The ISRIC REST API is paused (FAQ "SoilGrids access") and is only used as a last resort for one point.
Downloads run in parallel threads and are cached (a file that exists is not downloaded again).
"""
from __future__ import annotations

import json
import math
import os
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Callable

import numpy as np

from .settings import DEPTHS, FACTOR, TOP_CM, BOTTOM_CM, UNIT

VRT_URL = "https://files.isric.org/soilgrids/latest/data/{prop}/{prop}_{depth}_mean.vrt"
WCS_URL = "https://maps.isric.org/mapserv?map=/map/{prop}.map"
REST_URL = "https://rest.isric.org/soilgrids/v2.0/properties/query"
IGH_WKT = "ESRI:54052"
IGH_URI = "http://www.opengis.net/def/crs/EPSG/0/152160"
NATIVE = 250.0
WCS_ONLY = {"wv0010", "wv0033", "wv1500"}   # checked 9 Dec 2026: no COG/VRT for these, WCS coverage exists
NODATA = -32768
ZERO_IS_NODATA = {"clay", "sand", "silt", "bdod", "phh2o"}   # WCS sends masked pixels as 0
GDAL_ENV = dict(GDAL_DISABLE_READDIR_ON_OPEN="EMPTY_DIR", GDAL_HTTP_MULTIRANGE="YES", GDAL_HTTP_MERGE_CONSECUTIVE_RANGES="YES",
                VSI_CACHE="TRUE", GDAL_HTTP_MAX_RETRY="4", GDAL_HTTP_RETRY_DELAY="2", CPL_VSIL_CURL_ALLOWED_EXTENSIONS=".vrt,.tif")
Progress = Callable[[str, float], None]


def _crs():
    from rasterio.crs import CRS
    return CRS.from_string(IGH_WKT)


def grid_for_bbox(bbox_lonlat, margin_km=5.0, res=NATIVE):
    """Homolosine bounds of a lon/lat box + margin, snapped outward to the grid (multiples of res)."""
    from rasterio.warp import transform_bounds
    xmin, ymin, xmax, ymax = transform_bounds("EPSG:4326", _crs(), *bbox_lonlat, densify_pts=51)
    m = margin_km * 1000.0
    return (math.floor((xmin - m) / res) * res, math.floor((ymin - m) / res) * res,
            math.ceil((xmax + m) / res) * res, math.ceil((ymax + m) / res) * res)


def layer_path(folder: Path, prop: str, depth: str) -> Path:
    return Path(folder) / f"{prop}_{depth}_mean.tif"


# ------------------------------------------------------------------ readers
def _read_vrt(prop, depth, b, res):
    import rasterio
    from rasterio.windows import from_bounds
    from rasterio.enums import Resampling
    with rasterio.Env(**GDAL_ENV), rasterio.open("/vsicurl/" + VRT_URL.format(prop=prop, depth=depth)) as src:
        win = from_bounds(*b, transform=src.transform)
        w, h = int(round((b[2] - b[0]) / res)), int(round((b[3] - b[1]) / res))
        a = src.read(1, window=win, out_shape=(h, w), boundless=True, fill_value=src.nodata or NODATA,
                     resampling=Resampling.average if res > NATIVE else Resampling.nearest)
        return a, src.nodata


def _read_wcs(prop, depth, b, res, retries=4, timeout=180):
    import io
    import requests
    import rasterio
    params = [("SERVICE", "WCS"), ("VERSION", "2.0.1"), ("REQUEST", "GetCoverage"),
              ("COVERAGEID", f"{prop}_{depth}_mean"), ("FORMAT", "image/tiff"),
              ("SUBSET", f"X({b[0]:.0f},{b[2]:.0f})"), ("SUBSET", f"Y({b[1]:.0f},{b[3]:.0f})"),
              ("SUBSETTINGCRS", IGH_URI), ("OUTPUTCRS", IGH_URI)]
    if res != NATIVE:
        params += [("SCALEFACTOR", f"{NATIVE / res:g}")]
    msg = ""
    for k in range(retries):
        try:
            r = requests.get(WCS_URL.format(prop=prop), params=params, timeout=timeout)
            if r.status_code == 200 and r.content[:4] in (b"II*\x00", b"MM\x00*"):
                with rasterio.MemoryFile(io.BytesIO(r.content)) as mf, mf.open() as src:
                    return src.read(1), src.nodata
            msg = f"HTTP {r.status_code}: {r.text[:200]}"
        except Exception as e:  # noqa: BLE001
            msg = repr(e)
        time.sleep(5 * 2 ** k)
    raise RuntimeError(f"WCS failed for {prop}_{depth}_mean ({msg})")


def _write(path: Path, a, nd, prop, depth, b, res, clay_nodata=None):
    import rasterio
    from rasterio.transform import from_origin
    w, h = int(round((b[2] - b[0]) / res)), int(round((b[3] - b[1]) / res))
    if a.shape != (h, w):
        raise RuntimeError(f"{path.name}: got {a.shape}, expected {(h, w)}")
    a = a.astype("int16")
    bad = (a < 0) | ((a == nd) if nd is not None else False)
    if prop in ZERO_IS_NODATA:
        bad |= a == 0
    a[bad] = NODATA
    prof = dict(driver="GTiff", dtype="int16", count=1, width=w, height=h, crs=_crs(),
                transform=from_origin(b[0], b[3], res, res), nodata=NODATA,
                compress="deflate", tiled=True, blockxsize=256, blockysize=256)
    tmp = path.with_suffix(".part.tif")
    with rasterio.open(tmp, "w", **prof) as dst:
        dst.write(a, 1)
        dst.update_tags(property=prop, depth=depth, statistic="mean", source="ISRIC SoilGrids 2.0",
                        divide_by=FACTOR[prop], unit_after_division=UNIT[prop])
    os.replace(tmp, path)
    return float(bad.mean())


def download(bbox_lonlat, folder, props, *, margin_km=5.0, res=NATIVE, source="vrt", force=False,
             workers=8, progress: Progress | None = None) -> dict:
    """Download every prop x depth for the box. Returns a log dict (also written to download_log.json)."""
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    b = grid_for_bbox(bbox_lonlat, margin_km, res)
    ref = layer_path(folder, "clay", DEPTHS[0])
    if ref.exists() and not force:                       # cached layers: reuse only if they cover the area
        import rasterio
        with rasterio.open(ref) as r:
            rb, rres = r.bounds, abs(r.transform.a)
        if rres == res and rb.left <= b[0] and rb.bottom <= b[1] and rb.right >= b[2] and rb.top >= b[3]:
            b = (rb.left, rb.bottom, rb.right, rb.top)  # keep the cached grid for the missing layers too
        else:
            force = True
    todo = [(p, d) for p in props for d in DEPTHS if force or not layer_path(folder, p, d).exists()]
    log = {"bounds_igh": b, "res_m": res, "width": int((b[2] - b[0]) / res), "height": int((b[3] - b[1]) / res),
           "source": source, "bbox_lonlat": list(bbox_lonlat), "layers": {}, "failed": {}}
    def job(p, d):
        # the wv* water-retention maps are not published as COGs on files.isric.org: WCS only
        reader = _read_wcs if (source == "wcs" or p in WCS_ONLY) else _read_vrt
        a, nd = reader(p, d, b, res)
        return _write(layer_path(folder, p, d), a, nd, p, d, b, res)

    done = 0
    with ThreadPoolExecutor(max_workers=workers if source == "vrt" else 3) as ex:
        futs = {ex.submit(job, p, d): (p, d) for p, d in todo}
        for f in as_completed(futs):
            p, d = futs[f]
            done += 1
            try:
                log["layers"][f"{p}_{d}"] = {"nodata_fraction": f.result()}
            except Exception as e:  # noqa: BLE001  (a missing optional layer must not stop the study)
                log["failed"][f"{p}_{d}"] = str(e)[:300]
            if progress:
                progress(f"SoilGrids {p} {d}", done / max(len(todo), 1))
    log["when"] = time.strftime("%Y-%m-%dT%H:%M:%S")
    (folder / "download_log.json").write_text(json.dumps(log, indent=2))
    return log


def read_stack(folder, props):
    """Read every downloaded layer -> dict 'prop_depth' -> float array in conventional units (NaN = no data),
    plus the grid (crs, transform, width, height)."""
    import rasterio
    out, grid = {}, None
    for p in props:
        for d in DEPTHS:
            f = layer_path(folder, p, d)
            if not f.exists():
                continue
            with rasterio.open(f) as r:
                a = r.read(1).astype("float32")
                a[a == r.nodata] = np.nan
                out[f"{p}_{d}"] = a / FACTOR[p]
                g = (r.crs, r.transform, r.width, r.height)
                if grid is None:
                    grid = g
                elif g[1:] != grid[1:]:
                    raise RuntimeError(f"{f.name} is not on the same grid as the other layers")
    return out, grid


# ------------------------------------------------------------------ one point
def point_profiles(points, props, search_m=2000.0, workers=16) -> dict:
    """Profiles at several points without downloading rasters. Each COG is opened once for all points
    (the costly part of /vsicurl/), layers in parallel. A point on SoilGrids no-data (town, water) moves to the
    nearest valid 250 m pixel within search_m; the shift is reported. Returns name -> dict(df, shift_m, lat, lon)
    (df None if nothing valid within search_m)."""
    import pandas as pd
    import rasterio
    from rasterio.warp import transform
    from rasterio.windows import Window
    xs, ys = transform("EPSG:4326", _crs(), [p["lon"] for p in points], [p["lat"] for p in points])
    chosen = []
    with rasterio.Env(**GDAL_ENV), rasterio.open("/vsicurl/" + VRT_URL.format(prop="clay", depth=DEPTHS[0])) as src:
        r = int(math.ceil(search_m / abs(src.transform.a)))
        for x, y in zip(xs, ys):
            row, col = src.index(x, y)
            a = src.read(1, window=Window(col - r, row - r, 2 * r + 1, 2 * r + 1), boundless=True,
                         fill_value=src.nodata if src.nodata is not None else NODATA)
            ok = (a > 0) & (a != (src.nodata if src.nodata is not None else NODATA))
            if ok[r, r]:                           # the point itself has soil data: sample it as is
                chosen.append((x, y, 0.0))
                continue
            if not ok.any():
                chosen.append(None)
                continue
            ii, jj = np.nonzero(ok)
            k = int(np.argmin((ii - r) ** 2 + (jj - r) ** 2))
            cx, cy = src.xy(row - r + ii[k], col - r + jj[k])
            chosen.append((cx, cy, float(np.hypot(cx - x, cy - y))))
    valid = [c for c in chosen if c]

    errors = {}

    def one(p, d):
        try:
            if p in WCS_ONLY:                      # one 250 m pixel per point through the WCS
                v, nd = [], NODATA
                for c in valid:
                    bb = (math.floor(c[0] / NATIVE) * NATIVE, math.floor(c[1] / NATIVE) * NATIVE)
                    a, nd = _read_wcs(p, d, (bb[0], bb[1], bb[0] + NATIVE, bb[1] + NATIVE), NATIVE, retries=2, timeout=60)
                    v.append(float(a.ravel()[0]))
            else:
                with rasterio.Env(**GDAL_ENV), rasterio.open("/vsicurl/" + VRT_URL.format(prop=p, depth=d)) as src:
                    v = [float(z[0]) for z in src.sample([(c[0], c[1]) for c in valid])]
                    nd = src.nodata
        except Exception as e:  # noqa: BLE001  one missing layer must not sink the others
            errors[f"{p}_{d}"] = str(e)[:200]
            return p, d, [np.nan] * len(valid)
        return p, d, [np.nan if (z == nd or (z <= 0 and p in ZERO_IS_NODATA)) else z / FACTOR[p] for z in v]

    vals = {}
    with ThreadPoolExecutor(workers) as ex:
        for p, d, v in ex.map(lambda pd_: one(*pd_), [(p, d) for p in props for d in DEPTHS]):
            vals[(p, d)] = v
    out, k = {}, 0
    for pt, c in zip(points, chosen):
        if c is None:
            out[pt["name"]] = dict(df=None, shift_m=None, lat=pt["lat"], lon=pt["lon"])
            continue
        rows = [dict(depth=d, top_cm=TOP_CM[i], bottom_cm=BOTTOM_CM[i], property=p, value=vals[(p, d)][k])
                for p in props for i, d in enumerate(DEPTHS)]
        lon, lat = transform(_crs(), "EPSG:4326", [c[0]], [c[1]])
        out[pt["name"]] = dict(df=pd.DataFrame(rows), shift_m=round(c[2]), lat=lat[0], lon=lon[0])
        k += 1
    out["_errors"] = errors
    return out


def point_profile(lat, lon, props):
    r = point_profiles([dict(name="p", lat=lat, lon=lon)], props)["p"]
    return r["df"]


def point_profile_rest(lat, lon, props) -> "pd.DataFrame":
    """Fallback through the ISRIC REST API (paused by ISRIC at times)."""
    import pandas as pd
    import requests
    q = [("lat", lat), ("lon", lon), ("value", "mean")] + [("property", p) for p in props] + \
        [("depth", d) for d in DEPTHS]
    r = requests.get(REST_URL, params=q, timeout=60)
    r.raise_for_status()
    rows = []
    for layer in r.json()["properties"]["layers"]:
        p = layer["name"]
        f = float(layer.get("unit_measure", {}).get("d_factor") or FACTOR.get(p, 1))
        for dd in layer["depths"]:
            v = dd["values"].get("mean")
            lab = dd["label"]
            i = DEPTHS.index(lab)
            rows.append(dict(depth=lab, top_cm=TOP_CM[i], bottom_cm=BOTTOM_CM[i], property=p,
                             value=np.nan if v is None else v / f))
    return pd.DataFrame(rows)
