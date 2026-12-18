"""Step 04 - main soils under the crop in each region, their crop-area weights and representative profiles.

Port of Alsace 04_main_soils.py, generalised:
  1. pixel table: every soil pixel with >= min_crop_ha of crop in a region; units converted; texture closed
     to 100 % per depth; pixels without SoilGrids data are dropped and their crop area reported (excluded rest)
  2. soil class, same definition everywhere:
       texture  USDA texture class 0-30 cm x 30-100 cm (thickness-weighted), as in Alsace
       kmeans   k-means on standardised clay/sand/SOC/BD of 0-30 and 30-100 cm (crop-area weighted), for areas
                where texture classes discriminate poorly (Alsace: "most soils come out as clay loam")
  3. selection per region: "cover" = smallest set reaching min_cover of the crop (max max_soils, none under
     min_share), "top_n" = the n largest, "all" = every class; weights renormalised to 1
  4. profile per kept soil = crop-weighted median of every property at every depth (+ p10, p90)
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from .settings import BOTTOM_CM, DEPTHS, TOP_CM, UNIT

TEX = ("clay", "sand", "silt")


def usda_class(sand, silt, clay):
    s, si, c = (np.asarray(x, float) for x in (sand, silt, clay))
    out = np.full(s.shape, "", dtype=object)
    rules = [
        ("sand", (si + 1.5 * c) < 15),
        ("loamy sand", ((si + 1.5 * c) >= 15) & ((si + 2 * c) < 30)),
        ("silty clay", (c >= 40) & (si >= 40)),
        ("sandy clay", (c >= 35) & (s > 45)),
        ("clay", (c >= 40) & (s <= 45) & (si < 40)),
        ("silty clay loam", (c >= 27) & (c < 40) & (s <= 20)),
        ("clay loam", (c >= 27) & (c < 40) & (s > 20) & (s <= 45)),
        ("sandy clay loam", (c >= 20) & (c < 35) & (si < 28) & (s > 45)),
        ("silt", (si >= 80) & (c < 12)),
        ("silt loam", ((si >= 50) & (c >= 12) & (c < 27)) | ((si >= 50) & (si < 80) & (c < 12))),
        ("loam", (c >= 7) & (c < 27) & (si >= 28) & (si < 50) & (s <= 52)),
        ("sandy loam", np.ones(s.shape, bool)),
    ]
    for name, m in rules:
        out[(out == "") & m] = name
    return out


def wquantile(x, w, q):
    o = np.argsort(x)
    x, w = x[o], w[o]
    cw = np.cumsum(w) - 0.5 * w
    return float(np.interp(q * w.sum(), cw, x))


def pixel_table(stack, crop, region_names, props, min_crop_ha=0.5):
    """stack: 'prop_depth' -> array; crop: (n_regions, h, w) ha. Returns (pixels, lost_ha per region)."""
    rows = []
    for k, name in enumerate(region_names):
        iy, ix = np.nonzero(crop[k] >= min_crop_ha)
        df = pd.DataFrame({"region": name, "row": iy, "col": ix, "crop_ha": crop[k][iy, ix]})
        for key, a in stack.items():
            df[key] = a[iy, ix]
        rows.append(df)
    px = pd.concat(rows, ignore_index=True) if rows else pd.DataFrame()
    need = [f"{p}_{d}" for p in ("clay", "sand", "silt", "bdod", "soc") for d in DEPTHS]
    need = [c for c in need if c in px]
    bad = px[need].isna().any(axis=1) if len(px) else pd.Series(dtype=bool)
    lost = px[bad].groupby("region").crop_ha.sum() if len(px) else pd.Series(dtype=float)
    px = px[~bad].reset_index(drop=True)
    for d in DEPTHS:
        tot = sum(px[f"{p}_{d}"] for p in TEX)
        for p in TEX:
            px[f"{p}_{d}"] = 100 * px[f"{p}_{d}"] / tot
    th = np.array(BOTTOM_CM) - np.array(TOP_CM)
    for b, idx in {"0-30": [0, 1, 2], "30-100": [3, 4]}.items():
        ww = th[idx] / th[idx].sum()
        for p in TEX + ("soc", "bdod"):
            px[f"{p}_{b}"] = sum(wi * px[f"{p}_{DEPTHS[i]}"] for wi, i in zip(ww, idx))
        px[f"usda_{b}"] = usda_class(px[f"sand_{b}"], px[f"silt_{b}"], px[f"clay_{b}"])
    return px, lost


def _kmeans(X, w, k, seed=0, iters=100):
    rng = np.random.default_rng(seed)
    k = min(k, len(X))
    c = X[rng.choice(len(X), 1, p=w / w.sum())]
    while len(c) < k:                                  # k-means++ (weighted)
        d = ((X[:, None, :] - c[None]) ** 2).sum(-1).min(1) * w
        c = np.vstack([c, X[rng.choice(len(X), 1, p=d / d.sum() if d.sum() else None)]])
    for _ in range(iters):
        lab = ((X[:, None, :] - c[None]) ** 2).sum(-1).argmin(1)
        new = np.array([np.average(X[lab == j], axis=0, weights=w[lab == j]) if (lab == j).any() else c[j]
                        for j in range(k)])
        if np.allclose(new, c):
            break
        c = new
    return lab, c


def classify(px, method="texture", k=6):
    if method == "kmeans" and len(px) > 0:
        cols = [f"{p}_{b}" for b in ("0-30", "30-100") for p in ("clay", "sand", "soc", "bdod")]
        X = px[cols].to_numpy(float)
        X = (X - X.mean(0)) / np.where(X.std(0) > 0, X.std(0), 1)
        lab, _ = _kmeans(X, px.crop_ha.to_numpy(float), k)
        # name each cluster by its dominant texture so it stays readable
        px["cluster"] = lab
        name = {}
        for j in np.unique(lab):
            s = px[px.cluster == j]
            t = s.groupby(s["usda_0-30"] + " / " + s["usda_30-100"]).crop_ha.sum().idxmax()
            name[j] = f"C{j + 1} ({t})"
        px["soil_class"] = px.cluster.map(name)
    else:
        px["soil_class"] = px["usda_0-30"] + " / " + px["usda_30-100"]
    return px


def subregions(px, k=4, variables="clay,sand", horizons="0-30,30-100", min_share=0.05, seed=0):
    """Split every region into k sub-regions = crop-weighted k-means clusters of its soil pixels on their %
    (clay, sand, silt, soc ... over 0-30 and/or 30-100 cm). Clusters carrying less than min_share of the
    region's crop are merged into the nearest one. Clusters are numbered by increasing topsoil clay, named
    '<region>_C<i>'. Returns (px with region = sub-region and parent_region, table of the sub-regions)."""
    var = [v.strip() for v in str(variables).split(",") if v.strip()]
    hor = [h.strip() for h in str(horizons).split(",") if h.strip()]
    cols = [f"{v}_{h}" for h in hor for v in var if f"{v}_{h}" in px]
    if not cols:
        raise ValueError(f"no sub-region variable among {var} x {hor}")
    px = px.copy()
    px["parent_region"] = px.region
    rows = []
    for reg, g in px.groupby("region", sort=False):
        X = g[cols].to_numpy(float)
        sd = X.std(0)
        Xs = (X - X.mean(0)) / np.where(sd > 0, sd, 1)
        w = g.crop_ha.to_numpy(float)
        lab, cen = _kmeans(Xs, w, max(1, int(k)), seed)
        while True:                                     # merge clusters that are too small
            share = np.bincount(lab, weights=w, minlength=len(cen)) / w.sum()
            alive = np.flatnonzero(share > 0)
            small = [j for j in alive if share[j] < min_share]
            if not small or len(alive) == 1:
                break
            j = min(small, key=lambda i: share[i])
            others = [i for i in alive if i != j]
            near = others[int(np.argmin(((cen[others] - cen[j]) ** 2).sum(1)))]
            lab[lab == j] = near
        clay = f"clay_{hor[0]}" if f"clay_{hor[0]}" in g else cols[0]
        order = sorted(np.unique(lab), key=lambda j: np.average(g[clay].to_numpy(float)[lab == j],
                                                                weights=w[lab == j]))
        name = {j: f"{reg}_C{i}" for i, j in enumerate(order, 1)}
        sub = np.array([name[j] for j in lab])
        px.loc[g.index, "region"] = sub
        for j in order:
            m = lab == j
            gj = g[m]
            dom = gj.groupby(gj["usda_0-30"] + " / " + gj["usda_30-100"]).crop_ha.sum().idxmax()
            r = dict(parent_region=reg, region=name[j], n_pixels=int(m.sum()), crop_ha=round(float(w[m].sum()), 1),
                     parent_share=round(float(w[m].sum() / w.sum()), 4), dominant_texture=dom)
            for c in dict.fromkeys(cols + [f"{v}_{h}" for h in ("0-30", "30-100") for v in ("clay", "sand", "silt")]):
                if c in gj:
                    r[f"{c}_pct"] = round(float(np.average(gj[c], weights=w[m])), 1)
            rows.append(r)
    return px, pd.DataFrame(rows)


def subregions_zone(px, k=4, variables="clay,sand", horizons="0-30,30-100", min_share=0.05, seed=0):
    """k soil clusters over the WHOLE crop mask (all regions pooled): the map shows exactly k colours.
    Crop-weighted k-means on the soil % (clay, sand ... over 0-30 and/or 30-100 cm), clusters numbered 1..k by
    increasing topsoil clay. Each region is then cut by these clusters into sub-regions '<region>_C<i>'
    (one simulation each); a piece holding less than min_share of its region's crop joins the nearest
    cluster present in that region. Returns (px with region = sub-region, parent_region and cluster,
    table of the sub-regions with their cluster)."""
    var = [v.strip() for v in str(variables).split(",") if v.strip()]
    hor = [h.strip() for h in str(horizons).split(",") if h.strip()]
    cols = [f"{v}_{h}" for h in hor for v in var if f"{v}_{h}" in px]
    if not cols:
        raise ValueError(f"no sub-region variable among {var} x {hor}")
    px = px.copy()
    px["parent_region"] = px.region
    X = px[cols].to_numpy(float)
    sd = X.std(0)
    Xs = (X - X.mean(0)) / np.where(sd > 0, sd, 1)
    w = px.crop_ha.to_numpy(float)
    lab, cen = _kmeans(Xs, w, max(1, int(k)), seed)
    clay = f"clay_{hor[0]}" if f"clay_{hor[0]}" in px else cols[0]
    cv = px[clay].to_numpy(float)
    used = [j for j in range(len(cen)) if (lab == j).any()]
    order = sorted(used, key=lambda j: np.average(cv[lab == j], weights=w[lab == j]))
    num = {j: i for i, j in enumerate(order, 1)}
    clus = np.array([num[j] for j in lab])
    cen_of = {num[j]: cen[j] for j in used}
    for reg in px.region.unique():                      # tiny pieces of a region join a bigger cluster there
        m = (px.region == reg).to_numpy()
        while True:
            share = pd.Series(w[m]).groupby(clus[m]).sum() / w[m].sum()
            small = [c for c in share.index if share[c] < min_share]
            if not small or len(share) == 1:
                break
            c = min(small, key=lambda i: share[i])
            others = [i for i in share.index if i != c]
            near = min(others, key=lambda i: ((cen_of[i] - cen_of[c]) ** 2).sum())
            clus[m & (clus == c)] = near
    px["cluster_no"] = clus
    px["region"] = px.parent_region + "_C" + px.cluster_no.astype(str)
    rows = []
    tot = px.groupby("parent_region").crop_ha.sum()
    for (reg, c), gj in px.groupby(["parent_region", "cluster_no"], sort=True):
        dom = gj.groupby(gj["usda_0-30"] + " / " + gj["usda_30-100"]).crop_ha.sum().idxmax()
        r = dict(parent_region=reg, region=f"{reg}_C{c}", cluster=int(c), n_pixels=len(gj),
                 crop_ha=round(float(gj.crop_ha.sum()), 1), parent_share=round(float(gj.crop_ha.sum() / tot[reg]), 4),
                 dominant_texture=dom)
        for col in dict.fromkeys(cols + [f"{v}_{h}" for h in ("0-30", "30-100") for v in ("clay", "sand", "silt")]):
            if col in gj:
                r[f"{col}_pct"] = round(float(np.average(gj[col], weights=gj.crop_ha)), 1)
        rows.append(r)
    order_reg = list(dict.fromkeys(px.parent_region))
    t = pd.DataFrame(rows)
    t["_o"] = t.parent_region.map({r: i for i, r in enumerate(order_reg)})
    return px, t.sort_values(["_o", "cluster"]).drop(columns="_o").reset_index(drop=True)


def subregion_geojson(px, grid) -> dict:
    """One MultiPolygon (lon/lat) per sub-region: its 250 m soil cells, for the map."""
    from rasterio.warp import transform as wtransform
    crs, tr = grid[0], grid[1]
    feats = []
    for reg, g in px.groupby("region", sort=False):
        x0 = tr.c + g.col.to_numpy() * tr.a
        y0 = tr.f + g.row.to_numpy() * tr.e
        xs = np.concatenate([x0, x0 + tr.a, x0 + tr.a, x0])
        ys = np.concatenate([y0, y0, y0 + tr.e, y0 + tr.e])
        lon, lat = wtransform(crs, "EPSG:4326", xs.tolist(), ys.tolist())
        n = len(g)
        lon, lat = np.reshape(lon, (4, n)), np.reshape(lat, (4, n))
        polys = [[[[round(lon[c, i], 6), round(lat[c, i], 6)] for c in (0, 1, 2, 3, 0)]] for i in range(n)]
        props = dict(region=reg, parent_region=g.parent_region.iloc[0], crop_ha=round(float(g.crop_ha.sum()), 1))
        if "cluster_no" in g:
            props["cluster"] = int(g.cluster_no.iloc[0])
        feats.append(dict(type="Feature", properties=props,
                          geometry=dict(type="MultiPolygon", coordinates=polys)))
    return dict(type="FeatureCollection", features=feats)


def select(px, region_ids, lost, mode="cover", min_cover=0.8, max_soils=5, min_share=0.05, top_n=5):
    sel = []
    for name, rid in region_ids.items():
        g = px[px.region == name].groupby("soil_class").crop_ha.sum().sort_values(ascending=False)
        tot = g.sum()
        if tot == 0:
            continue
        share = g / tot
        keep, acc = [], 0.0
        for cls, s in share.items():
            if mode == "all":
                pass
            elif mode == "top_n":
                if len(keep) >= top_n:
                    break
            elif acc >= min_cover or len(keep) >= max_soils or (s < min_share and keep):
                break
            keep.append(cls)
            acc += s
        cum = share.cumsum()
        for rank, (cls, ha) in enumerate(g.items(), 1):
            sel.append(dict(region=name, region_id=rid, rank=rank, soil_class=cls, crop_ha=round(ha, 1),
                            share=round(share[cls], 4), cum_share=round(cum[cls], 4), kept=cls in keep,
                            weight=round(share[cls] / acc, 4) if cls in keep else 0.0,
                            crop_lost_on_nodata_ha=round(float(lost.get(name, 0.0)), 1)))
    sel = pd.DataFrame(sel)
    if sel.empty:
        return sel
    sel["soil_id"] = [f"R{r}S{i}" if k else None for r, i, k in zip(sel.region_id, sel["rank"], sel.kept)]
    return sel


def profiles(px, sel, props):
    prof = []
    for _, s in sel[sel.kept].iterrows():
        sub = px[(px.region == s.region) & (px.soil_class == s.soil_class)]
        w = sub.crop_ha.to_numpy()
        for i, d in enumerate(DEPTHS):
            for p in props:
                col = f"{p}_{d}"
                if col not in sub:
                    continue
                x = sub[col].to_numpy(float)
                ok = ~np.isnan(x)
                if not ok.any():
                    continue
                prof.append(dict(soil_id=s.soil_id, region=s.region, soil_class=s.soil_class, depth=d,
                                 top_cm=TOP_CM[i], bottom_cm=BOTTOM_CM[i], property=p, unit=UNIT[p],
                                 p10=round(wquantile(x[ok], w[ok], .1), 4), median=round(wquantile(x[ok], w[ok], .5), 4),
                                 p90=round(wquantile(x[ok], w[ok], .9), 4), n_pixels=int(ok.sum()),
                                 crop_ha=round(float(w[ok].sum()), 1)))
    return pd.DataFrame(prof)


def point_as_profile(long_df, soil_id="P1S1", region="point"):
    """A single-point SoilGrids profile (soilgrids.point_profile) in the same format as profiles()."""
    d = long_df.rename(columns={"value": "median"}).copy()
    d["p10"] = d["p90"] = d["median"]
    d["soil_id"], d["region"] = soil_id, region
    w = d.pivot_table(index="top_cm", columns="property", values="median")
    def cls(tops, wts):
        if not {"sand", "silt", "clay"} <= set(w):
            return "?"
        v = [np.average(w[p].loc[tops], weights=wts) for p in ("sand", "silt", "clay")]
        return str(np.ravel(usda_class(*v))[0])
    d["soil_class"] = f"{cls([0, 5, 15], [5, 10, 15])} / {cls([30, 60], [30, 40])}"
    d["unit"] = d.property.map(UNIT)
    d["n_pixels"], d["crop_ha"] = 1, np.nan
    return d


def wide(prof, plough_mix_soc=True):
    """Long profiles -> one row per (soil_id, depth), properties as columns; texture closed; plough-layer SOC."""
    w = prof.pivot_table(index=["soil_id", "region", "soil_class", "depth", "top_cm", "bottom_cm"],
                         columns="property", values="median").reset_index().sort_values(["soil_id", "top_cm"])
    tot = w.clay + w.sand + w.silt
    for p in TEX:
        w[p] = 100 * w[p] / tot
    if plough_mix_soc and "soc" in w:
        top = w.top_cm < 30
        th = (w.bottom_cm - w.top_cm).where(top)
        for p in ("soc", "nitrogen"):              # ploughed layer: carbon and nitrogen mixed alike (soil C:N)
            if p in w:
                mean = (w[p] * th).groupby(w.soil_id).transform("sum") / th.groupby(w.soil_id).transform("sum")
                w.loc[top, p] = mean[top]
    return w.reset_index(drop=True)
