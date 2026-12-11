"""Step 03 - crop area per SoilGrids pixel and per region (crop mask x region polygon -> soil grid).

Same principle as Alsace 03_wheat_by_region.py (see EXPLICATION_resolution_masque_soilgrids.txt): the soil grid
is never resampled; the fine crop mask is brought onto it. Generalised for any mask size and CRS:
  * the mask is read block by block (never fully in memory), only inside each region's window;
  * each block's 0/1 "crop AND inside region" pixels are counted in the soil pixel that holds their centre
    (sparse projection of crop pixels only) and multiplied by the mask pixel area: crop hectares are conserved
    exactly, block edges included (Alsace used a warp with average resampling: same result within 0.3 %);
  * the area on the soil grid is checked against the area counted on the mask (tolerance in settings).
No mask given:
  * "worldcover": ESA WorldCover 10 m (class 40 = cropland) from Microsoft Planetary Computer, read through
    its overviews at ~50 m (5 x 5 samples per 250 m soil pixel);
  * "none": every land pixel of the region counts (area of the region in the pixel).
"""
from __future__ import annotations

from pathlib import Path
from typing import Callable

import numpy as np
import pandas as pd

BLOCK_ROWS = 4096
PC_STAC = "https://planetarycomputer.microsoft.com/api/stac/v1"
PC_SAS = "https://planetarycomputer.microsoft.com/api/sas/v1/token/{collection}"
WORLDCOVER_CROPLAND = 40


def _grid_bounds(tr, w, h):
    return (tr.c, tr.f + h * tr.e, tr.c + w * tr.a, tr.f)


_TRANSFORMERS: dict = {}


def _sum_onto(src_bin, src_tr, src_crs, grid):
    """Count crop pixels per soil pixel: each fine pixel goes to the soil pixel holding its centre.
    Sparse (only crop pixels are projected) and exact in area; much faster than a warp of the whole block."""
    from pyproj import Transformer
    crs, tr, w, h = grid
    acc = np.zeros(h * w, "float64")
    r, c = np.nonzero(src_bin)
    if r.size == 0:
        return acc.reshape(h, w)
    x = src_tr.c + (c + 0.5) * src_tr.a + (r + 0.5) * src_tr.b
    y = src_tr.f + (c + 0.5) * src_tr.d + (r + 0.5) * src_tr.e
    key = (str(src_crs), str(crs))
    if key not in _TRANSFORMERS:
        _TRANSFORMERS[key] = Transformer.from_crs(src_crs, crs, always_xy=True)
    X, Y = _TRANSFORMERS[key].transform(x, y)
    col = np.floor((X - tr.c) / tr.a).astype(np.int64)
    row = np.floor((Y - tr.f) / tr.e).astype(np.int64)
    ok = (col >= 0) & (col < w) & (row >= 0) & (row < h)
    acc += np.bincount(row[ok] * w + col[ok], minlength=h * w)
    return acc.reshape(h, w)


def crop_from_mask(mask_path, regions, grid, crop_value=1, progress: Callable | None = None):
    """regions: GeoDataFrame with columns 'region' and geometry. Returns (ha array (n, h, w), check DataFrame)."""
    import rasterio
    from rasterio.features import rasterize
    from rasterio.windows import from_bounds, Window
    crs, tr, w, h = grid
    out = np.zeros((len(regions), h, w), "float32")
    rows = []
    with rasterio.open(mask_path) as m:
        reg = regions.to_crs(m.crs)
        px_ha = abs(m.transform.a * m.transform.e) / 1e4
        pad = 2 * abs(tr.a)
        for k, (_, r) in enumerate(reg.iterrows()):
            b = r.geometry.bounds
            win = from_bounds(b[0] - pad, b[1] - pad, b[2] + pad, b[3] + pad, transform=m.transform)
            win = win.round_offsets().round_lengths().intersection(Window(0, 0, m.width, m.height))
            n10 = 0.0
            acc = np.zeros((h, w), "float64")
            for r0 in range(int(win.row_off), int(win.row_off + win.height), BLOCK_ROWS):
                bw = Window(win.col_off, r0, win.width, min(BLOCK_ROWS, win.row_off + win.height - r0))
                a = m.read(1, window=bw)
                bt = m.window_transform(bw)
                inside = rasterize([(r.geometry, 1)], out_shape=a.shape, transform=bt, fill=0, dtype="uint8")
                src = (a == crop_value) & (inside == 1)
                if src.any():
                    n10 += float(src.sum())
                    acc += _sum_onto(src, bt, m.crs, grid)
            out[k] = acc * px_ha
            ha_mask, ha_grid = n10 * px_ha, float(out[k].sum())
            rows.append(dict(region=r.region, crop_ha_mask=round(ha_mask, 1), crop_ha_soilgrid=round(ha_grid, 1),
                             rel_error_pct=round(100 * (ha_grid - ha_mask) / ha_mask, 3) if ha_mask else None,
                             source=Path(mask_path).name))
            if progress:
                progress(f"crop mask {r.region}", (k + 1) / len(reg))
    return out, pd.DataFrame(rows)


VECTOR_EXT = (".gpkg", ".shp", ".geojson", ".json", ".parquet", ".fgb", ".zip")


def is_vector(path) -> bool:
    return str(path).lower().endswith(VECTOR_EXT)


def crop_from_vector(path, regions, grid, column=None, values=None, res_m=10.0, progress: Callable | None = None):
    """Crop mask given as parcels (e.g. the French RPG: column CODE_CULTU, values BTH, BTP for soft wheat).
    Parcels are filtered on column in values (all parcels if no column), rasterised at res_m metres in the
    soil-grid CRS (equal-area metres) tile by tile inside each region, then counted onto the soil grid like a
    raster mask. Area check: parcel area inside the region (exact polygons) vs crop ha on the soil grid."""
    import geopandas as gpd
    from rasterio.features import rasterize
    from rasterio.transform import from_origin
    crs, tr, w, h = grid
    reg = regions.to_crs(crs)
    reg["geometry"] = reg.geometry.make_valid()
    out = np.zeros((len(reg), h, w), "float32")
    rows = []
    want = {str(v).strip() for v in (values or []) if str(v).strip()}
    for k, (_, r) in enumerate(reg.iterrows()):
        g = gpd.read_file(path, bbox=tuple(gpd.GeoSeries([r.geometry], crs=crs).to_crs(
            gpd.read_file(path, rows=1).crs or 4326).total_bounds))
        if column and want:
            if column not in g:
                raise ValueError(f"column '{column}' not in {Path(path).name} (columns: {', '.join(map(str, g.columns[:15]))})")
            g = g[g[column].astype(str).str.strip().isin(want)]
        g = g.to_crs(crs)
        bad = ~g.is_valid                     # some RPG fields self-intersect: GEOS TopologyException otherwise
        if bad.any():
            g.loc[bad, "geometry"] = g.loc[bad].geometry.make_valid().buffer(0)
        g = g[~g.is_empty & g.intersects(r.geometry)]
        clipped = g.geometry.intersection(r.geometry)
        ha_exact = float(clipped.union_all().area / 1e4) if len(clipped) else 0.0   # overlaps counted once
        acc = np.zeros((h, w), "float64")
        if len(g):
            xmin, ymin, xmax, ymax = r.geometry.bounds
            tile = 4096 * res_m
            for x0 in np.arange(xmin, xmax, tile):
                for y1 in np.arange(ymax, ymin, -tile):
                    tw = int(np.ceil(min(tile, xmax - x0) / res_m))
                    th = int(np.ceil(min(tile, y1 - ymin) / res_m))
                    tt = from_origin(x0, y1, res_m, res_m)
                    geoms = [geom for geom in clipped.cx[x0:x0 + tw * res_m, y1 - th * res_m:y1] if not geom.is_empty]
                    if not geoms:
                        continue
                    a = rasterize(geoms, out_shape=(th, tw), transform=tt, fill=0, dtype="uint8")
                    acc += _sum_onto(a, tt, crs, grid)
        out[k] = acc * res_m * res_m / 1e4
        hg = float(out[k].sum())
        rows.append(dict(region=r.region, crop_ha_mask=round(ha_exact, 1), crop_ha_soilgrid=round(hg, 1),
                         rel_error_pct=round(100 * (hg - ha_exact) / ha_exact, 3) if ha_exact else None,
                         source=f"{Path(path).name} (parcels" + (f", {column} in {sorted(want)})" if want else ")")))
        if progress:
            progress(f"parcels {r.region}", (k + 1) / len(reg))
    return out, pd.DataFrame(rows)


def crop_everywhere(regions, grid, land_mask=None):
    """No crop mask: hectares of region per soil pixel (optionally only where SoilGrids has data)."""
    from rasterio.features import rasterize
    crs, tr, w, h = grid
    reg = regions.to_crs(crs)
    px_ha = abs(tr.a * tr.e) / 1e4
    sub = 5                                     # 5 x 5 sub-samples per soil pixel for partial pixels
    from rasterio.transform import Affine
    tr_f = tr * Affine.scale(1 / sub)
    out = np.zeros((len(reg), h, w), "float32")
    rows = []
    for k, (_, r) in enumerate(reg.iterrows()):
        fine = rasterize([(r.geometry, 1)], out_shape=(h * sub, w * sub), transform=tr_f, fill=0, dtype="uint8")
        frac = fine.reshape(h, sub, w, sub).mean(axis=(1, 3))
        if land_mask is not None:
            frac = frac * land_mask
        out[k] = frac * px_ha
        rows.append(dict(region=r.region, crop_ha_mask=None, crop_ha_soilgrid=round(float(out[k].sum()), 1),
                         rel_error_pct=None, source="no mask: whole region area"))
    return out, pd.DataFrame(rows)


def _pc_items(bbox):
    import requests
    r = requests.post(f"{PC_STAC}/search", json={"collections": ["esa-worldcover"], "bbox": list(bbox), "limit": 100},
                      timeout=60)
    r.raise_for_status()
    feats = r.json()["features"]
    latest = max((f["properties"].get("esa_worldcover:product_version", "") for f in feats), default="")
    feats = [f for f in feats if f["properties"].get("esa_worldcover:product_version", "") == latest]
    tok = requests.get(PC_SAS.format(collection="esa-worldcover"), timeout=60).json()["token"]
    return [f["assets"]["map"]["href"] + "?" + tok for f in feats]


def crop_from_worldcover(regions, grid, progress: Callable | None = None, sample_m=50.0):
    """ESA WorldCover cropland (class 40), read at ~sample_m through COG overviews, summed onto the soil grid."""
    import rasterio
    from rasterio.enums import Resampling
    from rasterio.features import rasterize
    from rasterio.windows import from_bounds, Window
    crs, tr, w, h = grid
    reg4326 = regions.to_crs(4326)
    urls = _pc_items(tuple(reg4326.total_bounds))
    out = np.zeros((len(regions), h, w), "float32")
    rows = []
    with rasterio.Env(GDAL_DISABLE_READDIR_ON_OPEN="EMPTY_DIR"):
        for k, (_, r) in enumerate(reg4326.iterrows()):
            acc, n = np.zeros((h, w), "float64"), 0.0
            for u in urls:
                with rasterio.open(u) as src:
                    b = r.geometry.bounds
                    win = from_bounds(*b, transform=src.transform).round_offsets().round_lengths()
                    try:              # a tile that only touches the region (e.g. its edge) has no overlap
                        win = win.intersection(Window(0, 0, src.width, src.height)) if win.width > 0 else None
                    except Exception:  # noqa: BLE001  rasterio WindowError
                        continue
                    if win is None or win.width <= 0 or win.height <= 0:
                        continue
                    step = max(1, int(round(sample_m / 10)))
                    oh, ow = max(1, int(win.height // step)), max(1, int(win.width // step))
                    a = src.read(1, window=win, out_shape=(oh, ow), resampling=Resampling.nearest)
                    wt = src.window_transform(win) * rasterio.Affine.scale(win.width / ow, win.height / oh)
                    inside = rasterize([(r.geometry, 1)], out_shape=a.shape, transform=wt, fill=0, dtype="uint8")
                    s = (a == WORLDCOVER_CROPLAND) & (inside == 1)
                    if s.any():
                        # pixel area in ha of a lon/lat pixel at this latitude
                        lat = np.deg2rad((b[1] + b[3]) / 2)
                        px_ha = abs(wt.a * wt.e) * (111320 ** 2) * np.cos(lat) / 1e4
                        acc += _sum_onto(s, wt, src.crs, grid) * px_ha
                        n += float(s.sum()) * px_ha
            out[k] = acc
            rows.append(dict(region=r.region, crop_ha_mask=round(n, 1), crop_ha_soilgrid=round(float(acc.sum()), 1),
                             rel_error_pct=round(100 * (acc.sum() - n) / n, 3) if n else None,
                             source="ESA WorldCover cropland (class 40), Planetary Computer"))
            if progress:
                progress(f"WorldCover {r.region}", (k + 1) / len(regions))
    return out, pd.DataFrame(rows)


def write_crop_raster(path, arr, grid, names):
    import rasterio
    crs, tr, w, h = grid
    prof = dict(driver="GTiff", dtype="float32", count=len(names), width=w, height=h, crs=crs, transform=tr,
                compress="deflate", tiled=True, blockxsize=256, blockysize=256)
    with rasterio.open(path, "w", **prof) as dst:
        dst.write(arr)
        for k, n in enumerate(names, 1):
            dst.set_band_description(k, f"{n} | crop ha per soil pixel")
