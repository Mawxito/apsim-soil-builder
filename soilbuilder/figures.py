"""Report figures (PNG): the crop mask, the soil clusters, the LAI curves.

  mask_figure      overview of the crop share of every SoilGrids 250 m cell, a zoom on the real 10 m mask
                   (RPG fields, raster mask or WorldCover) where the crop is densest, and the key figures;
  clusters_figure  the same two maps coloured by soil cluster (k-means on clay and sand %), and the soil
                   texture of every cluster (USDA class, sand/silt/clay 0-30 and 30-100 cm with p10-p90);
  lai_figure       simulated (APSIM) vs Sentinel-2 LAI over a period: overlaid, side by side, or one each.
"""
from __future__ import annotations

import io
import json
import math
from pathlib import Path

import numpy as np
import pandas as pd

GREEN = "#1f5f3a"
MUTED = "#5f6b66"
ORANGE = "#e07b00"
# well separated colours for clusters (Okabe-Ito + Tableau, colour-blind friendly first)
CLUSTER_COLORS = ["#0072B2", "#E69F00", "#009E73", "#CC79A7", "#D55E00", "#56B4E9", "#F0E442", "#7F3C8D", "#11A579", "#3969AC", "#F2B701", "#E73F74", "#80BA5A", "#8B4513", "#4B4B8F", "#FF6F61", "#008080", "#B8860B", "#9C27B0", "#5D6D7E"]  # 20 colours, same list as SUBCOL in app.js


def cluster_color(i: int) -> str:
    """i-th cluster colour: the 20 fixed colours, then golden-angle hues (same rule as app.js)."""
    if i < len(CLUSTER_COLORS):
        return CLUSTER_COLORS[i]
    import colorsys
    h = (i * 0.618034) % 1.0
    r, g, b = colorsys.hls_to_rgb(h, 0.45 + 0.12 * (i % 3) / 2, 0.65)
    return "#%02x%02x%02x" % tuple(int(v * 255 + 0.5) for v in (r, g, b))


def _plt():
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    plt.rcParams.update({"font.family": "DejaVu Sans", "font.size": 8.5, "axes.edgecolor": "#c9cfcc"})
    return plt


def _png(fig) -> bytes:
    buf = io.BytesIO()
    fig.savefig(buf, format="png", dpi=170, bbox_inches="tight", facecolor="white")
    _plt().close(fig)
    return buf.getvalue()


def _scalebar(ax, extent_m, units_per_m=1.0, y=0.05, margin=False):
    """Scale bar of a round length at the bottom left (axes in metres).
    margin=True first adds an empty strip under the map so the bar never covers data."""
    x0, x1, y0, y1 = ax.get_xlim()[0], ax.get_xlim()[1], ax.get_ylim()[0], ax.get_ylim()[1]
    if margin:
        y0 -= 0.09 * (y1 - y0)
        ax.set_ylim(y0, y1)
        y = 0.035
    span = (x1 - x0) / units_per_m
    nice = [100, 200, 500, 1000, 2000, 5000, 10000, 20000, 50000, 100000, 200000]
    L = max([n for n in nice if n <= span / 4] or [nice[0]])
    xs = x0 + 0.06 * (x1 - x0)
    yb = y0 + y * (y1 - y0)
    ax.plot([xs, xs + L * units_per_m], [yb, yb], color="black", lw=2, solid_capstyle="butt")
    ax.text(xs + L * units_per_m + 0.02 * (x1 - x0), yb, f"{L / 1000:g} km" if L >= 1000 else f"{L} m",
            va="center", fontsize=8)


def _clean(ax):
    ax.set_xticks([]), ax.set_yticks([])
    ax.set_xlabel(""), ax.set_ylabel("")
    ax.set_aspect("equal")


def _crop_grid(st):
    import rasterio
    with rasterio.open(st.p("crop_by_region.tif")) as src:
        return src.read().sum(axis=0), src.transform, src.crs


def _regions_in(st, crs):
    reg = st.regions()
    return reg.to_crs(crs) if reg is not None else None


def _zoom_window(a, tr, size_m):
    """Centre of the size_m x size_m window holding the most crop (250 m grid), in grid CRS metres."""
    n = max(1, int(round(size_m / abs(tr.a))))
    from numpy.lib.stride_tricks import sliding_window_view
    if a.shape[0] < n or a.shape[1] < n:
        r, c = np.array(a.shape) // 2
    else:
        s = sliding_window_view(np.nan_to_num(a), (n, n)).sum(axis=(2, 3))
        r, c = np.unravel_index(np.argmax(s), s.shape)
        r, c = r + n // 2, c + n // 2
    return tr.c + (c + 0.5) * tr.a, tr.f + (r + 0.5) * tr.e


def _fine_mask(st, region_geom_crs, crs, centre, size_m, res=10.0):
    """The real crop mask at res m on a size_m window (grid CRS) around centre: (bool array, transform)."""
    from rasterio.transform import from_origin
    import geopandas as gpd
    from rasterio.features import rasterize
    from . import cropmask
    cx, cy = centre
    tr = from_origin(cx - size_m / 2, cy + size_m / 2, res, res)
    n = int(size_m / res)
    grid = (crs, tr, n, n)
    reg = st.regions()
    path, value, column, codes, origin = st.mask_for(reg.region.iloc[0])
    if path and cropmask.is_vector(path):
        from shapely.geometry import box
        win = gpd.GeoSeries([box(cx - size_m / 2, cy - size_m / 2, cx + size_m / 2, cy + size_m / 2)], crs=crs)
        g = gpd.read_file(path, bbox=tuple(win.to_crs(gpd.read_file(path, rows=1).crs or 4326).total_bounds))
        if column and codes and column in g:
            g = g[g[column].astype(str).isin([str(c) for c in codes])]
        g = g.to_crs(crs)
        geoms = [x for x in g.geometry.make_valid() if x is not None and not x.is_empty]
        m = rasterize(geoms, out_shape=(n, n), transform=tr, fill=0, dtype="uint8").astype(bool) if geoms \
            else np.zeros((n, n), bool)
        src = "parcels"
    elif path:
        from .lai import _warp_read
        m = _warp_read(path, grid) == int(value)
        src = "raster"
    elif origin.startswith("worldcereal:"):
        from shapely.geometry import box
        from . import worldcereal
        win4326 = gpd.GeoSeries([box(cx - size_m / 2, cy - size_m / 2, cx + size_m / 2, cy + size_m / 2)],
                                crs=crs).to_crs(4326).iloc[0]
        m = worldcereal.mask_on_grid(origin.split(":", 1)[1], win4326.bounds, grid)
        src = "WorldCereal 2021"
    elif origin == "worldcover":
        from .lai import _warp_read
        from shapely.geometry import box
        win4326 = gpd.GeoSeries([box(cx - size_m / 2, cy - size_m / 2, cx + size_m / 2, cy + size_m / 2)],
                                crs=crs).to_crs(4326).iloc[0]
        m = np.zeros((n, n), bool)
        for u in cropmask._pc_items(win4326.bounds):
            m |= _warp_read(u, grid) == cropmask.WORLDCOVER_CROPLAND
        src = "WorldCover"
    else:
        return None, tr, "none"
    if region_geom_crs is not None:
        inside = rasterize([(region_geom_crs, 1)], out_shape=(n, n), transform=tr, fill=0, dtype="uint8").astype(bool)
        m &= inside
    return m, tr, src


def _title(fig, title, sub):
    fig.text(0.01, 0.985, title, fontsize=15, fontweight="bold", color=GREEN, va="top")
    fig.text(0.01, 0.94, sub, fontsize=8.5, color=MUTED, va="top")


def _place_name(st):
    reg = st.regions()
    names = list(reg.region) if reg is not None else []
    return names[0] if len(names) == 1 else f"{len(names)} regions"


def _key_table(ax, rows, title):
    ax.axis("off")
    ax.set_xlim(0, 1), ax.set_ylim(0, 1)
    ax.text(0, 1.0, title, fontsize=11, fontweight="bold", va="top")
    y = 0.9
    for k, v in rows:
        ax.text(0, y, k, color=MUTED, va="center")
        ax.text(1, y, v, ha="right", fontweight="bold", va="center")
        ax.plot([0, 1], [y - 0.035, y - 0.035], color="#e4e8e6", lw=0.8, transform=ax.transAxes)
        y -= 0.075


# ------------------------------------------------------------------ crop mask
def mask_figure(st, zoom_km: float = 5.0) -> bytes:
    plt = _plt()
    from matplotlib.colors import LinearSegmentedColormap
    from matplotlib.patches import Rectangle
    a, tr, crs = _crop_grid(st)
    cell_ha = abs(tr.a * tr.e) / 1e4
    share = 100 * a / cell_ha
    reg = _regions_in(st, crs)
    chk = pd.read_csv(st.p("crop_check.csv"))
    info = json.loads(st.p("crop_mask_info.json").read_text(encoding="utf-8")) if st.p("crop_mask_info.json").exists() else {}
    src = st.mask_source()
    cmap = LinearSegmentedColormap.from_list("crop", ["#f3f8f3", "#a8d5a2", "#4f9a55", "#0f4d2a"])
    fig = plt.figure(figsize=(13, 5.6))
    _title(fig, f"{src['crop']['label'].split(' (')[0]} mask — {_place_name(st)}",
           f"{(info.get('rpg') or {}).get('source') or src['label']}"
           + (f" · RPG {info['rpg']['year']}" if info.get("rpg") else "")
           + f" · brought onto the SoilGrids {abs(tr.a):.0f} m grid")
    ax1 = fig.add_axes([0.01, 0.12, 0.25, 0.74])
    h, w = a.shape
    ext = [tr.c, tr.c + w * tr.a, tr.f + h * tr.e, tr.f]
    sm = np.ma.masked_where(a <= 0, share)
    im = ax1.imshow(sm, extent=ext, cmap=cmap, vmin=0, vmax=max(10, min(100, np.nanpercentile(share[a > 0], 98)))
                    if (a > 0).any() else 50, interpolation="nearest")
    if reg is not None:
        reg.boundary.plot(ax=ax1, color="#7a8580", lw=0.6)
        x0, y0, x1, y1 = reg.total_bounds
        pad = 0.03 * max(x1 - x0, y1 - y0)
        ax1.set_xlim(x0 - pad, x1 + pad), ax1.set_ylim(y0 - pad, y1 + pad)
    _clean(ax1)
    ax1.set_title(f"{_place_name(st)} · {abs(tr.a):.0f} m cells", loc="left", fontsize=9, color=MUTED)
    size = min(zoom_km * 1000, 0.5 * max(ax1.get_xlim()[1] - ax1.get_xlim()[0], 2000))
    cx, cy = _zoom_window(a, tr, size)
    ax1.add_patch(Rectangle((cx - size / 2, cy - size / 2), size, size, fill=False, ec=ORANGE, lw=1.6))
    _scalebar(ax1, None, margin=True)
    cax = fig.add_axes([0.01, 0.06, 0.25, 0.018])
    cb = fig.colorbar(im, cax=cax, orientation="horizontal")
    cb.set_label(f"share of each {abs(tr.a):.0f} m cell covered by the crop (%)", fontsize=8, color=MUTED)
    ax2 = fig.add_axes([0.29, 0.06, 0.4, 0.8])
    geom = reg.geometry.union_all() if reg is not None else None
    fine, ftr, fsrc = _fine_mask(st, geom, crs, (cx, cy), size)
    if fine is not None:
        ax2.imshow(np.ma.masked_where(~fine, fine), extent=[ftr.c, ftr.c + fine.shape[1] * ftr.a,
                                                             ftr.f + fine.shape[0] * ftr.e, ftr.f],
                   cmap=LinearSegmentedColormap.from_list("g", ["#2e7d32", "#2e7d32"]), interpolation="nearest")
        pct = 100 * fine.mean()
        ax2.text(0.98, 0.03, f"{pct:.0f} % crop in this window", transform=ax2.transAxes, ha="right",
                 fontweight="bold", bbox=dict(fc="white", ec="none", alpha=0.85))
    ax2.set_xlim(cx - size / 2, cx + size / 2), ax2.set_ylim(cy - size / 2, cy + size / 2)
    if reg is not None:
        reg.boundary.plot(ax=ax2, color="#555", lw=0.8, ls="--")
    _clean(ax2)
    for s_ in ax2.spines.values():
        s_.set_edgecolor(ORANGE), s_.set_linewidth(1.6)
    ax2.set_title(f"Zoom · one pixel = 10 m — the actual mask ({fsrc})", loc="left", fontsize=9, color=MUTED)
    _scalebar(ax2, None)
    ax3 = fig.add_axes([0.73, 0.1, 0.26, 0.76])
    ha_mask = float(chk.crop_ha_mask.sum()) if "crop_ha_mask" in chk else float("nan")
    ha_grid = float(chk.crop_ha_soilgrid.sum())
    area_ha = float(reg.area.sum() / 1e4) if reg is not None else float("nan")
    rows = []
    path = st.mask_for(reg.region.iloc[0])[0] if reg is not None else None
    if info.get("rpg"):
        rows.append(("Fields (RPG parcels)", f"{info['rpg']['parcels']:,}"))
        try:
            import geopandas as gpd
            g = gpd.read_file(path)
            if "surf_parc" in g:
                rows.append(("Declared area", f"{g.surf_parc.astype(float).sum():,.0f} ha"))
        except Exception:  # noqa: BLE001
            pass
    rows += [("Area from the mask", f"{ha_mask:,.0f} ha"), (f"Area on the {abs(tr.a):.0f} m grid", f"{ha_grid:,.0f} ha"),
             ("Difference", f"{100 * (ha_grid - ha_mask) / ha_mask:+.2f} %" if ha_mask else "–"),
             ("Crop share of the area", f"{100 * ha_grid / area_ha:.1f} %" if area_ha else "–"),
             ("Cells with crop", f"{int((a > 0).sum()):,} of {cell_ha:.2f} ha"),
             ("Mask", fsrc if fsrc != "parcels" else f"parcels, {', '.join(src['crop']['codes'])}"),
             ("Grid", f"SoilGrids {abs(tr.a):.0f} m, Homolosine")]
    _key_table(ax3, rows, "Key figures")
    return _png(fig)


# ------------------------------------------------------------------ clusters
def clusters_figure(st, zoom_km: float = 5.0) -> bytes:
    plt = _plt()
    from matplotlib.colors import ListedColormap
    from matplotlib.patches import Rectangle
    a, tr, crs = _crop_grid(st)
    px = pd.read_csv(st.p("pixels.csv.gz"))
    sub = pd.read_csv(st.p("subregions.csv"))
    if "cluster" in sub and "cluster_no" in px:     # k clusters over the whole zone: one row and colour each
        px["region"] = "C" + px.cluster_no.astype(int).astype(str)
        tot = float(px.crop_ha.sum())
        rows = []
        for c, g in px.groupby(px.cluster_no.astype(int)):
            dom = g.groupby(g["usda_0-30"] + " / " + g["usda_30-100"]).crop_ha.sum().idxmax()
            nreg = sub[sub.cluster == c].parent_region.nunique()
            rows.append(dict(region=f"C{c}", crop_ha=float(g.crop_ha.sum()), parent_share=float(g.crop_ha.sum()) / tot,
                             dominant_texture=dom + (f" · in {nreg} regions" if nreg > 1 else "")))
        sub = pd.DataFrame(rows)
    names = list(sub.region)
    col = {n: cluster_color(i) for i, n in enumerate(names)}
    idx = np.full(a.shape, -1, int)
    idx[px.row.values, px.col.values] = px.region.map({n: i for i, n in enumerate(names)}).fillna(-1).astype(int).values
    reg = _regions_in(st, crs)
    ncol = 1 if len(names) <= 10 else 2 if len(names) <= 30 else 3  # table columns
    per_col = -(-len(names) // ncol)
    W = 13.5 + 4.4 * (ncol - 1)            # each extra table column widens the figure
    H = max(6.0, 1.3 + 0.62 * per_col)     # and many rows make it taller
    k = 6.0 / H                            # keeps the table spacing constant in inches
    sx = 13.5 / W                          # map panels keep their size in inches
    fig = plt.figure(figsize=(W, H))
    ha_mask = float(a.sum())
    ha_cl = float(sub.crop_ha.sum())
    _title(fig, f"{st.mask_source()['crop']['label'].split(' (')[0]} by soil cluster — {_place_name(st)}",
           f"k-means on {st.settings.subregion_vars.replace(',', ' and ')} % ({st.settings.subregion_horizons} cm, "
           f"SoilGrids {abs(tr.a):.0f} m) · each crop pixel takes the colour of its cluster · grey = crop not in a cluster")
    ax1 = fig.add_axes([0.01 * sx, 0.12, 0.24 * sx, 0.74])
    h, w = a.shape
    ext = [tr.c, tr.c + w * tr.a, tr.f + h * tr.e, tr.f]
    grey = np.ma.masked_where(~((a > 0) & (idx < 0)), np.ones_like(a))
    ax1.imshow(grey, extent=ext, cmap=ListedColormap(["#cfd4d2"]), interpolation="nearest")
    cm = ListedColormap([col[n] for n in names])
    ax1.imshow(np.ma.masked_where(idx < 0, idx), extent=ext, cmap=cm, vmin=-0.5, vmax=len(names) - 0.5,
               interpolation="nearest")
    if reg is not None:
        reg.boundary.plot(ax=ax1, color="#7a8580", lw=0.6)
        x0, y0, x1, y1 = reg.total_bounds
        pad = 0.03 * max(x1 - x0, y1 - y0)
        ax1.set_xlim(x0 - pad, x1 + pad), ax1.set_ylim(y0 - pad, y1 + pad)
    _clean(ax1)
    ax1.set_title(f"{_place_name(st)} · {abs(tr.a):.0f} m cells", loc="left", fontsize=9, color=MUTED)
    size = min(zoom_km * 1000, 0.5 * max(ax1.get_xlim()[1] - ax1.get_xlim()[0], 2000))
    cx, cy = _zoom_window(a, tr, size)
    ax1.add_patch(Rectangle((cx - size / 2, cy - size / 2), size, size, fill=False, ec=ORANGE, lw=1.6))
    _scalebar(ax1, None, margin=True)
    ax2 = fig.add_axes([0.27 * sx, 0.06, 0.37 * sx, 0.8])
    geom = reg.geometry.union_all() if reg is not None else None
    fine, ftr, fsrc = _fine_mask(st, geom, crs, (cx, cy), size)
    if fine is not None:
        n = fine.shape[0]
        rr, cc = np.mgrid[0:n, 0:n]
        X = ftr.c + (cc + 0.5) * ftr.a
        Y = ftr.f + (rr + 0.5) * ftr.e
        gr = np.floor((Y - tr.f) / tr.e).astype(int).clip(0, h - 1)
        gc = np.floor((X - tr.c) / tr.a).astype(int).clip(0, w - 1)
        lab = np.where(fine, idx[gr, gc], -2)
        fext = [ftr.c, ftr.c + n * ftr.a, ftr.f + n * ftr.e, ftr.f]
        ax2.imshow(np.ma.masked_where(lab != -1, np.ones_like(lab)), extent=fext, cmap=ListedColormap(["#cfd4d2"]),
                   interpolation="nearest")
        ax2.imshow(np.ma.masked_where(lab < 0, lab), extent=fext, cmap=cm, vmin=-0.5, vmax=len(names) - 0.5,
                   interpolation="nearest")
    ax2.set_xlim(cx - size / 2, cx + size / 2), ax2.set_ylim(cy - size / 2, cy + size / 2)
    if reg is not None:
        reg.boundary.plot(ax=ax2, color="#333", lw=0.8, ls="--")
    _clean(ax2)
    for s_ in ax2.spines.values():
        s_.set_edgecolor(ORANGE), s_.set_linewidth(1.6)
    ax2.set_title("Zoom · one pixel = 10 m · dashed line = region border", loc="left", fontsize=9, color=MUTED)
    _scalebar(ax2, None)
    # texture table
    ax3 = fig.add_axes([0.67 * sx, 0.02, 1 - 0.68 * sx, 0.88])
    ax3.axis("off")
    ax3.set_xlim(0, 1), ax3.set_ylim(0, 1)
    ax3.text(0, 1.0, "Soil texture by cluster", fontsize=11, fontweight="bold", va="top")
    cw = 1.0 / ncol
    X = lambda c, f: c * cw + f * (cw - (0.03 if c < ncol - 1 else 0))  # noqa: E731  x inside column c
    for c in range(ncol):
        ax3.text(X(c, 1), 1.0, "crop ha", ha="right", va="top", color=MUTED)
    top = 1.0 - 0.07 * k
    dy = 0.135 * k
    for i, r in sub.iterrows():
        c, y = i // per_col, top - (i % per_col) * dy
        p = px[px.region == r.region]
        ax3.add_patch(Rectangle((X(c, 0), y - 0.022 * k), 0.025 * cw, 0.03 * k, color=col[r.region], transform=ax3.transAxes, clip_on=False))
        ax3.text(X(c, 0.04), y, f"{i + 1}  {r.region}", fontweight="bold", va="center")
        ax3.text(X(c, 1), y, f"{r.crop_ha:,.0f}  ({100 * r.parent_share:.0f} %)", ha="right", va="center", fontweight="bold")
        ax3.text(X(c, 0.04), y - 0.03 * k, f"USDA: {r.dominant_texture}", fontsize=7.5, color=MUTED, va="center")
        for j, b in enumerate(("0-30", "30-100")):
            if f"clay_{b}" in p:
                q = np.percentile(p[f"clay_{b}"], [10, 90])
                t = (f"{b} cm   sand {p[f'sand_{b}'].median():.0f} · silt {p[f'silt_{b}'].median():.0f} · "
                     f"clay {p[f'clay_{b}'].median():.0f} %   (clay p10–p90 {q[0]:.0f}–{q[1]:.0f})")
            else:
                t = f"{b} cm   clay {r.get(f'clay_{b}_pct', float('nan')):.0f} %  sand {r.get(f'sand_{b}_pct', float('nan')):.0f} %"
            ax3.text(X(c, 0.04), y - (0.055 + 0.024 * j) * k, t, fontsize=7, color=MUTED, va="center")
    y = min(top - per_col * dy, 0.16 * k + 0.02)
    ax3.text(0, y, "Crop in the mask", color=MUTED)
    ax3.text(X(0, 1), y, f"{ha_mask:,.0f} ha", ha="right", fontweight="bold")
    ax3.text(0, y - 0.06 * k, f"Crop in the {len(names)} clusters", color=MUTED)
    ax3.text(X(0, 1), y - 0.06 * k, f"{ha_cl:,.0f} ha  ({100 * ha_cl / ha_mask:.1f} %)" if ha_mask else "–", ha="right",
             fontweight="bold")
    return _png(fig)


# ------------------------------------------------------------------ LAI curves
def lai_figure(obs: pd.DataFrame, sim: pd.DataFrame, region: str, start=None, end=None, mode="overlay") -> bytes:
    """mode: overlay (one chart), side (two charts side by side), obs / sim (one curve alone)."""
    plt = _plt()
    o = obs[(obs.region == region)].copy() if len(obs) else obs
    s = sim[(sim.region == region)].copy() if sim is not None and len(sim) else pd.DataFrame(columns=["date", "lai_sim"])
    for d in (o, s):
        if len(d):
            d["date"] = pd.to_datetime(d["date"])
    if start:
        o, s = o[o.date >= pd.Timestamp(start)], s[s.date >= pd.Timestamp(start)] if len(s) else s
    if end:
        o, s = o[o.date <= pd.Timestamp(end)], s[s.date <= pd.Timestamp(end)] if len(s) else s

    def draw_obs(ax):
        if len(o):
            if "lai_p25" in o:
                ax.vlines(o.date, o.lai_p25, o.lai_p75, color="#7fb685", lw=1, alpha=0.7, label="Sentinel-2 p25–p75")
            ax.plot(o.date, o.lai_median, "o", ms=3.2, color=GREEN, label="Sentinel-2 median (crop pixels)")

    def draw_sim(ax):
        if len(s):
            ax.plot(s.date, s.lai_sim, "-", lw=1.6, color="#0072B2", label="APSIM simulated (soil-weighted)")

    period = f"{(start or (o.date.min() if len(o) else s.date.min() if len(s) else ''))!s:.10} to " \
             f"{(end or (o.date.max() if len(o) else s.date.max() if len(s) else ''))!s:.10}"
    if mode == "side":
        fig, axs = plt.subplots(1, 2, figsize=(13, 4.2), sharey=True)
        draw_obs(axs[0]), draw_sim(axs[1])
        axs[0].set_title("Sentinel-2 LAI", loc="left", fontweight="bold")
        axs[1].set_title("APSIM LAI", loc="left", fontweight="bold")
        axes = axs
    else:
        fig, ax = plt.subplots(figsize=(10, 4.2))
        if mode in ("overlay", "obs"):
            draw_obs(ax)
        if mode in ("overlay", "sim"):
            draw_sim(ax)
        axes = [ax]
    for ax in axes:
        ax.set_ylabel("LAI (m²/m²)")
        ax.grid(alpha=0.25)
        ax.set_ylim(bottom=0)
        if ax.get_legend_handles_labels()[0]:
            ax.legend(frameon=False, fontsize=8, loc="upper left")
    fig.suptitle(f"LAI — {region} · {period}", x=0.01, ha="left", fontweight="bold", color=GREEN)
    fig.autofmt_xdate()
    return _png(fig)
