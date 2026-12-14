"""ESA WorldCereal 2021 crop masks (10 m, whole world), the step 03 source outside France.

WorldCereal 2021 v100 (Van Tricht et al. 2023, ESSD 15:5491, CC BY 4.0) maps, per agro-ecological zone (AEZ)
and per growing season: all temporary crops (tc-annual), winter cereals (tc-wintercereals: wheat, barley and
rye together), spring cereals (tc-springcereals, only in 21 of the 106 AEZs) and maize (tc-maize-main, plus a
second maize season in some tropical AEZs, not used here). See docs/WorldCereal_annex.md for what the maps can
and cannot tell.

Access (no account needed), probed 2026-12-14:
  * STAC search on Terrascope (stac.terrascope.be): one item per AEZ and product, e.g.
    46172_tc-wintercereals_wintercereals_2021 in collection esa-worldcereal-wintercereals-10m-2021-v1;
  * the items' GeoTIFFs need a Terrascope login, but Terrascope's public TiTiler cuts any bbox of an item at
    full resolution: titiler.terrascope.be/collections/{c}/items/{i}/bbox/{x0},{y0},{x1},{y1}.tif
    ?assets=classification -> EPSG:4326, 1/12000 degree (~10 m), uint8: 100 = the product's crop,
    0 = another crop, 254 = not cropland, 255 = no data (outside the AEZ).
    Tiles are uncompressed (~15 MB per 0.1 x 0.1 degree), so the region is read in 0.1 degree tiles.
  The Zenodo zips (doi:10.5281/zenodo.7875105, 7-25 GB each, deflated) cannot be read remotely.
"""
from __future__ import annotations

import io
import math
import time
from concurrent.futures import ThreadPoolExecutor
from typing import Callable

import numpy as np
import pandas as pd

STAC = "https://stac.terrascope.be"
TITILER = "https://titiler.terrascope.be"
COLLECTION = "esa-worldcereal-{product}-10m-2021-v1"
CROP_VALUE = 100
NODATA = 255
TILE_DEG = 0.1
WORKERS = 4
PRODUCTS = ("temporarycrops", "wintercereals", "springcereals", "maize")

_zone_cache: dict = {}


def _get(url, params=None, tries=4, timeout=180, raw=False):
    import requests
    err = None
    for k in range(tries):
        try:
            r = requests.get(url, params=params, timeout=timeout)
            if r.status_code == 200:
                return r.content if raw else r.json()
            err = f"HTTP {r.status_code}: {r.text[:200]}"
            if r.status_code in (400, 401, 403, 404):
                break
        except Exception as e:  # noqa: BLE001
            err = str(e)
        time.sleep(2 * (k + 1))
    raise RuntimeError(f"{url}: {err}")


def items(product: str, bbox, tries: int = 4) -> list[dict]:
    """STAC items (one per AEZ) of a product that intersect bbox (lon/lat): id, aez_id, season, bbox."""
    js = _get(f"{STAC}/collections/{COLLECTION.format(product=product)}/items",
              dict(bbox=",".join(f"{v:.5f}" for v in bbox), limit=100), tries=tries, timeout=60 if tries > 1 else 20)
    out = []
    for f in js.get("features", []):
        p = f.get("properties", {})
        out.append(dict(id=f["id"], aez_id=p.get("aez_id"), season=p.get("season"), bbox=f.get("bbox")))
    return out


def zones(geom4326) -> list[dict] | None:
    """AEZs under the geometry and which products they have (dict aez_id + one bool per product), or None
    if the catalogue does not answer (then nothing is hidden in the app)."""
    b = tuple(round(v, 3) for v in geom4326.bounds)
    if b in _zone_cache:
        return _zone_cache[b]
    try:
        found: dict = {}
        for prod in PRODUCTS:
            for it in items(prod, b, tries=1):
                z = found.setdefault(it["aez_id"] or it["id"].split("_")[0], {p: False for p in PRODUCTS})
                z[prod] = True
        res = [dict(aez_id=k, **v) for k, v in sorted(found.items(), key=lambda kv: str(kv[0]))]
    except Exception:  # noqa: BLE001  catalogue down: do not restrict on spring cereals
        res = None
    _zone_cache[b] = res
    return res


def _tile_boxes(bounds, step=TILE_DEG):
    x0, y0, x1, y1 = bounds
    nx, ny = max(1, math.ceil((x1 - x0) / step - 1e-9)), max(1, math.ceil((y1 - y0) / step - 1e-9))
    return [(x0 + i * step, y0 + j * step, min(x0 + (i + 1) * step, x1), min(y0 + (j + 1) * step, y1))
            for i in range(nx) for j in range(ny)]


def read_tile(product: str, item_id: str, box):
    """Full-resolution classification of one bbox of one AEZ item: (array uint8, rasterio transform)."""
    import rasterio
    url = (f"{TITILER}/collections/{COLLECTION.format(product=product)}/items/{item_id}/bbox/"
           f"{box[0]:.6f},{box[1]:.6f},{box[2]:.6f},{box[3]:.6f}.tif")
    data = _get(url, dict(assets="classification"), raw=True)
    with rasterio.MemoryFile(io.BytesIO(data)) as mf, mf.open() as src:
        return src.read(1), src.transform, src.crs


def crop_from_worldcereal(regions, grid, product: str, progress: Callable | None = None):
    """Crop hectares per soil pixel from a WorldCereal product (pixels == 100), region by region. Same output as
    cropmask.crop_from_mask: (array (n, h, w) ha, check DataFrame)."""
    from rasterio.features import rasterize
    from .cropmask import _sum_onto
    crs, tr, w, h = grid
    reg4326 = regions.to_crs(4326)
    out = np.zeros((len(regions), h, w), "float32")
    rows = []
    for k, (_, r) in enumerate(reg4326.iterrows()):
        its = items(product, r.geometry.bounds)
        if not its:
            raise RuntimeError(f"WorldCereal has no {product} map over {r.region}")
        jobs = []
        for it in its:
            ib = it["bbox"] or r.geometry.bounds
            b = r.geometry.bounds
            inter = (max(b[0], ib[0]), max(b[1], ib[1]), min(b[2], ib[2]), min(b[3], ib[3]))
            if inter[0] < inter[2] and inter[1] < inter[3]:
                jobs += [(it["id"], t) for t in _tile_boxes(inter)]
        acc, n, done = np.zeros((h, w), "float64"), [0.0], [0]

        def one(job):
            a, t, src_crs = read_tile(product, *job)
            inside = rasterize([(r.geometry, 1)], out_shape=a.shape, transform=t, fill=0, dtype="uint8")
            s = (a == CROP_VALUE) & (inside == 1)
            res = None
            if s.any():
                lat = np.deg2rad(t.f + (np.nonzero(s)[0] + 0.5) * t.e)        # lon/lat pixel area by row
                px_ha = abs(t.a * t.e) * (111320 ** 2) * np.cos(lat) / 1e4
                res = (_sum_onto(s, t, src_crs, grid) * float(px_ha.mean()), float(px_ha.sum()))
            done[0] += 1
            if progress:
                progress(f"WorldCereal {product} {r.region}: tile {done[0]}/{len(jobs)}",
                         (k + done[0] / len(jobs)) / len(reg4326))
            return res
        with ThreadPoolExecutor(WORKERS) as ex:
            for res in ex.map(one, jobs):
                if res:
                    acc += res[0]
                    n[0] += res[1]
        out[k] = acc
        rows.append(dict(region=r.region, crop_ha_mask=round(n[0], 1), crop_ha_soilgrid=round(float(acc.sum()), 1),
                         rel_error_pct=round(100 * (acc.sum() - n[0]) / n[0], 3) if n[0] else None,
                         source=f"ESA WorldCereal 2021 {product} (AEZ {', '.join(str(i['aez_id']) for i in its)})"))
    return out, pd.DataFrame(rows)


def mask_on_grid(product: str, bounds4326, grid) -> np.ndarray:
    """Boolean crop mask (pixels == 100) of a product on any grid (crs, transform, w, h), nearest neighbour.
    Used for the Sentinel-2 LAI pixels and the 10 m figure."""
    from rasterio.warp import reproject, Resampling
    crs, tr, w, h = grid
    out = np.zeros((h, w), bool)
    b = bounds4326
    for it in items(product, b):
        ib = it["bbox"] or b
        inter = (max(b[0], ib[0]), max(b[1], ib[1]), min(b[2], ib[2]), min(b[3], ib[3]))
        if not (inter[0] < inter[2] and inter[1] < inter[3]):
            continue
        for t in _tile_boxes(inter):
            a, ttr, tcrs = read_tile(product, it["id"], t)
            dst = np.zeros((h, w), "uint8")
            reproject((a == CROP_VALUE).astype("uint8"), dst, src_transform=ttr, src_crs=tcrs, dst_transform=tr,
                      dst_crs=crs, resampling=Resampling.nearest, src_nodata=None, dst_nodata=None)
            out |= dst.astype(bool)
    return out
