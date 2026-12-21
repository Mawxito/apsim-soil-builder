"""Yield of the whole selected area from the APSIM outputs (tab "Yield", after Run in APSIM).

APSIM writes <Region>.db (SQLite) next to each <Region>.apsimx written by Build soils. The 'Report' table has one
row per harvest ([Wheat].Harvesting) with Yield in kg/ha (Grain.Total.Wt*10) and, in the built-in template, the
biomass, grain protein, size and number. The legend (apsimx/simulations/legend.csv) says which simulation is which
soil of which region (or cluster) and the soil's weight in it; the crop area of each region comes from the crop mask:

    yield(region, year)    = sum over soils of  yield(soil, year) x weight_used(soil)
    yield(zone, year)      = sum over regions of  yield(region, year) x crop_ha(region)  /  sum of crop_ha
    production(zone, year) = sum over regions of  yield(region, year) x crop_ha(region)          (t)

crop_ha = crop area of the region under the mask (subregions.csv for clusters, crop_check.csv for the user's
regions as they are). Computed per sowing date when the build has several (APSIM Experiment SowingDate).
A region without a harvest a year (no Report row) is left out of that year and said so (n_regions < all).
Observed yields (optional CSV: year, yield_t_ha [, region, source], or fetched by observed.py) give bias, RMSE and r
against the simulated ones, and the 5-year mean of the observed yields (Agreste "moyenne quinquennale") as a
naive forecast to beat.
"""
from __future__ import annotations

import io
import sqlite3
import zipfile
from pathlib import Path

import numpy as np
import pandas as pd

ZONE = "Whole area"                       # name of the row that sums every region


# ------------------------------------------------------------------ reading the APSIM output
def _pick(cols, *names):
    low = {c.lower(): c for c in cols}
    for n in names:
        if n.lower() in low:
            return low[n.lower()]
    return None


def read_db(path) -> pd.DataFrame:
    """Harvest rows of one APSIM .db: simulation, date, yield (t/ha) and the crop indicators the Report holds."""
    con = sqlite3.connect(f"file:{Path(path)}?mode=ro", uri=True)
    try:
        tabs = pd.read_sql("SELECT name FROM sqlite_master WHERE type='table'", con).name.tolist()
        if "_Simulations" not in tabs:
            raise ValueError(f"{Path(path).name}: not an APSIM output (no _Simulations table)")
        sims = pd.read_sql("SELECT ID, Name FROM _Simulations", con)
        tab = "Report" if "Report" in tabs else next(
            (t for t in tabs if not t.startswith("_") and
             "yield" in [c.lower() for c in pd.read_sql(f'SELECT * FROM "{t}" LIMIT 0', con).columns]), None)
        if tab is None:
            return pd.DataFrame()
        rep = pd.read_sql(f'SELECT * FROM "{tab}"', con)
    finally:
        con.close()
    if rep.empty:
        return pd.DataFrame()
    c = rep.columns
    dc = _pick(c, "Clock.Today", "[Clock].Today", "Today", "Date")
    yc = _pick(c, "Yield")
    if dc is None or yc is None:
        raise ValueError(f"{Path(path).name}: table {tab} has no date or Yield column")
    if tab != "Report":
        # another table with a Yield column: a harvest table has a few rows a year, a daily one (Indicators,
        # DailyLAI...) hundreds, and its rows are not harvests. No Report table = APSIM never harvested.
        per_year = rep.groupby([rep.SimulationID, pd.to_datetime(rep[dc]).dt.year]).size()
        if len(per_year) and per_year.max() > 20:
            return pd.DataFrame()
    rep = rep.merge(sims, left_on="SimulationID", right_on="ID")
    out = pd.DataFrame(dict(simulation=rep.Name, date=pd.to_datetime(rep[dc]), yield_t_ha=rep[yc].astype(float) / 1000))
    if "SowingDate" in c:
        out["sowing_level"] = rep.SowingDate.fillna("").astype(str)
    extra = {   # column of the Wheat example Report -> (name here, factor to the unit here)
        "biomass_t_ha": (("Wheat.AboveGround.Wt", "AboveGround.Wt", "Biomass"), 0.01),       # g/m2 -> t/ha
        "protein_pct": (("Wheat.Grain.Protein", "Grain.Protein"), 1.0),                    # %
        "tkw_g": (("Wheat.Grain.Size", "Grain.Size"), 1000.0),                             # g/grain -> g / 1000 grains
        "grains_m2": (("Wheat.Grain.Number", "Grain.Number"), 1.0),                        # /m2
        "grain_n_kg_ha": (("Wheat.Grain.Total.N", "Grain.Total.N"), 10.0),                 # g/m2 -> kg/ha
    }
    for k, (names, f) in extra.items():
        col = _pick(c, *names)
        if col is not None:
            out[k] = pd.to_numeric(rep[col], errors="coerce") * f
    if "biomass_t_ha" in out:
        out["harvest_index"] = (out.yield_t_ha / out.biomass_t_ha).where(out.biomass_t_ha > 0)
    out["source"] = Path(path).name
    return out


def unpack(name: str, data: bytes, folder: Path) -> list[Path]:
    """Save an uploaded .db (or every .db of a .zip) in folder; returns the saved paths."""
    folder.mkdir(parents=True, exist_ok=True)
    name = Path(name or "out.db").name
    if name.lower().endswith(".zip"):
        paths = []
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            for m in z.namelist():
                if m.lower().endswith(".db") and not Path(m).name.startswith("."):
                    paths.append(folder / Path(m).name)
                    paths[-1].write_bytes(z.read(m))
        if not paths:
            raise ValueError(f"{name}: no .db inside")
        return paths
    if not name.lower().endswith(".db"):
        raise ValueError(f"{name}: expected the APSIM output .db (or a .zip of them)")
    (folder / name).write_bytes(data)
    return [folder / name]


def read_observed(data: bytes) -> pd.DataFrame:
    """Observed yields: CSV with a year column and a yield column in t/ha (or q/ha, kg/ha: converted), optional
    region column. ',' or ';' separated, ',' or '.' decimals."""
    txt = data.decode("utf-8-sig", errors="replace")
    sep = ";" if txt.count(";") > txt.count(",") else ","
    d = pd.read_csv(io.StringIO(txt), sep=sep, decimal="," if sep == ";" else ".")
    cols = {c: c.strip().lower() for c in d.columns}
    yc = next((c for c, l in cols.items() if l in ("year", "harvest_year", "annee", "année", "campagne")), None)
    vc = next((c for c, l in cols.items() if "yield" in l or "rendement" in l or l in ("rdt", "t_ha", "q_ha")), None)
    if yc is None or vc is None:
        raise ValueError("observed yields: need a 'year' column and a 'yield_t_ha' (or rendement) column")
    rc = next((c for c, l in cols.items() if l in ("region", "région", "departement", "département", "zone")), None)
    v = pd.to_numeric(d[vc], errors="coerce")
    if v.median() > 250:          # kg/ha
        v = v / 1000
    elif v.median() > 25:         # q/ha (Agreste)
        v = v / 10
    o = pd.DataFrame(dict(harvest_year=pd.to_numeric(d[yc], errors="coerce"), obs_t_ha=v,
                          region=d[rc].astype(str) if rc else ZONE)).dropna()
    sc = next((c for c, l in cols.items() if l == "source"), None)
    if sc:
        o["source"] = d.loc[o.index, sc].fillna("").astype(str)
    o["harvest_year"] = o.harvest_year.astype(int)
    return o


# ------------------------------------------------------------------ the computation
def region_areas(legend: pd.DataFrame, subregions: pd.DataFrame | None, crop_check: pd.DataFrame | None) -> pd.DataFrame:
    """region, parent (the user's region), crop_ha: area that each simulated region stands for."""
    regs = legend.drop_duplicates("region")
    parent = regs.parent_region if "parent_region" in regs else regs.region
    a = pd.DataFrame(dict(region=regs.region.values, parent=parent.fillna(regs.region).values))
    ha = pd.Series(np.nan, index=a.region)
    if subregions is not None and {"region", "crop_ha"} <= set(subregions.columns):
        ha = ha.fillna(subregions.set_index("region").crop_ha.reindex(a.region))
    if crop_check is not None and "region" in crop_check:
        col = next((c for c in ("crop_ha_soilgrid", "crop_ha_mask") if c in crop_check), None)
        if col:
            ha = ha.fillna(crop_check.set_index("region")[col].reindex(a.region))
    a["crop_ha"] = ha.values
    return a


def _stats(s: pd.Series, years: pd.Series | None = None) -> dict:
    s = s.astype(float)
    d = dict(mean=s.mean(), sd=s.std(ddof=1) if len(s) > 1 else np.nan, min=s.min(), max=s.max(),
             p10=s.quantile(.1), p50=s.median(), p90=s.quantile(.9), n_years=int(s.notna().sum()))
    d["cv_pct"] = 100 * d["sd"] / d["mean"] if d["mean"] else np.nan
    if years is not None and len(s) >= 3:
        d["trend_t_ha_yr"] = float(np.polyfit(years.astype(float), s, 1)[0])
        d["year_min"], d["year_max"] = int(years[s.idxmin()]), int(years[s.idxmax()])
    elif years is not None and len(s):
        d["year_min"], d["year_max"] = int(years[s.idxmin()]), int(years[s.idxmax()])
    return d


def five_year_mean(ob: pd.DataFrame) -> pd.Series:
    """Mean of the 5 previous observed years of the same region (NaN when one is missing), as Agreste does."""
    o = ob.groupby(["region", "harvest_year"]).obs_t_ha.mean()
    def f(r):
        prev = [o.get((r.region, r.harvest_year - k)) for k in range(1, 6)]
        prev = [p for p in prev if p is not None and not pd.isna(p)]
        return float(np.mean(prev)) if len(prev) == 5 else np.nan
    return ob.apply(f, axis=1) if len(ob) else pd.Series(dtype=float)


def _per_group(d: pd.DataFrame, keys: list, fn) -> pd.DataFrame:
    """groupby(keys) -> fn(group) -> Series, as one row per group (same result on every pandas version)."""
    rows = [dict(zip(keys, k if isinstance(k, tuple) else (k,))) | dict(fn(g)) for k, g in d.groupby(keys)]
    return pd.DataFrame(rows)


IND = ["biomass_t_ha", "harvest_index", "protein_pct", "tkw_g", "grains_m2", "grain_n_kg_ha", "harvest_doy"]


def compute(rep: pd.DataFrame, legend: pd.DataFrame, areas: pd.DataFrame, observed: pd.DataFrame | None = None,
            fail_t_ha: float = 1.0) -> dict:
    """Every yield figure of the tab, as DataFrames (+ notes). rep = read_db rows of every .db."""
    notes = []
    leg = legend.copy()
    leg["sowing_level"] = leg.get("sowing_level", pd.Series("", index=leg.index)).fillna("").astype(str)
    known = set(leg.simulation)
    got = set(rep.simulation)
    other = sorted(got - known)
    if other:
        notes.append(f"{len(other)} simulation(s) of the .db are not in this build's legend and are left out "
                     f"(e.g. {other[0]}): an older build or another study")
    missing = sorted(known - got)
    if missing:
        notes.append(f"{len(missing)} simulation(s) of the build have no harvest in the .db files given "
                     f"(e.g. {missing[0]}): .db missing, not run, or no harvest in the period")
    r = rep[rep.simulation.isin(known)].drop(columns=["sowing_level"], errors="ignore")
    if r.empty:
        raise ValueError("no harvest of this build in the .db files: run the .apsimx of the last Build soils in "
                         "APSIM, then add the .db written next to them")
    r = r.merge(leg[["simulation", "region", "soil_id", "soil_class", "weight_used", "sowing_level"] +
                    (["PAW_mm"] if "PAW_mm" in leg else [])], on="simulation")
    if {"start", "end"} <= set(leg.columns):
        per = leg.set_index("simulation")[["start", "end"]].reindex(r.simulation)
        out = ((r.date.values < pd.to_datetime(per.start).values) | (r.date.values > pd.to_datetime(per.end).values))
        if out.any():
            notes.append(f"{int(out.sum())} harvest(s) fall outside the period of the last build: the .db may come "
                         "from an older build (run the new .apsimx again)")
    r["harvest_year"] = r.date.dt.year
    r["harvest_doy"] = r.date.dt.dayofyear.astype(float)
    dup = r.duplicated(["simulation", "harvest_year"], keep=False)
    if dup.any():
        notes.append("some simulations harvest twice in a year (kept: the sum of both)")
    ind = [c for c in IND if c in r]
    lv = ["sowing_level"]

    # soils -> regions (clusters): weighted by the soil weights, renormalised over the soils harvested that year
    def wavg(g, cols):
        w = g.weight_used / g.weight_used.sum()
        return pd.Series({c: float((g[c] * w).sum()) if g[c].notna().all() else
                          float(np.average(g[c].dropna(), weights=w[g[c].notna()])) if g[c].notna().any() else np.nan
                          for c in cols} | {"n_soils": len(g)})
    soil_year = r.groupby(lv + ["region", "soil_id", "harvest_year"], as_index=False).agg(
        {**{c: "sum" if c == "yield_t_ha" else "mean" for c in ["yield_t_ha"] + ind}, "weight_used": "first",
         "soil_class": "first", **({"PAW_mm": "first"} if "PAW_mm" in r else {})})
    reg_year = _per_group(soil_year, lv + ["region", "harvest_year"], lambda g: wavg(g, ["yield_t_ha"] + ind))
    reg_year = reg_year.merge(areas, on="region", how="left")
    no_area = reg_year.crop_ha.isna()
    if no_area.any():
        notes.append("no crop area for " + ", ".join(sorted(reg_year.region[no_area].unique())[:5]) +
                     ": these regions count with equal weight and no production (points or no crop mask)")
    reg_year["w"] = reg_year.crop_ha.fillna(1.0)
    reg_year["production_t"] = reg_year.yield_t_ha * reg_year.crop_ha

    # regions -> the user's regions (parents) and the whole area: weighted by the crop area
    def zone(g):
        w = g.w / g.w.sum()
        d = {c: float(np.nansum(g[c] * w) / w[g[c].notna()].sum()) if g[c].notna().any() else np.nan
             for c in ["yield_t_ha"] + ind}
        d.update(production_t=float(g.production_t.sum()) if g.crop_ha.notna().all() else np.nan,
                 crop_ha=float(g.crop_ha.sum()) if g.crop_ha.notna().all() else np.nan, n_regions=len(g))
        return pd.Series(d)
    tot_regions = areas.region.nunique()
    by_year = [_per_group(reg_year, lv + ["harvest_year"], zone).assign(zone=ZONE)]
    parents = areas.parent.nunique()
    if parents > 1 or (areas.parent != areas.region).any():
        by_year.append(_per_group(reg_year, lv + ["parent", "harvest_year"], zone).rename(columns={"parent": "zone"}))
    by_year = pd.concat(by_year, ignore_index=True)
    by_year["n_regions_all"] = by_year.zone.map(areas.groupby("parent").region.nunique()).fillna(tot_regions)
    part = by_year[(by_year.zone == ZONE) & (by_year.n_regions < tot_regions)]
    if len(part):
        notes.append("years with only part of the regions harvested (the yield is over those only): " +
                     ", ".join(str(int(y)) for y in sorted(part.harvest_year.unique())))
    area_tot = float(areas.crop_ha.sum()) if areas.crop_ha.notna().all() else np.nan

    # summary per zone and sowing date, over the years
    summ = []
    for (lvl, z), g in by_year.groupby(lv + ["zone"]):
        g = g.sort_values("harvest_year").reset_index(drop=True)
        d = dict(sowing_level=lvl, zone=z, crop_ha=g.crop_ha.max())
        d.update({f"yield_{k}": v for k, v in _stats(g.yield_t_ha, g.harvest_year).items()})
        d["production_mean_t"] = g.production_t.mean()
        d["production_total_t"] = g.production_t.sum(min_count=1)
        d["years_below_fail"] = int((g.yield_t_ha < fail_t_ha).sum())
        d.update({c: g[c].mean() for c in ind})
        summ.append(d)
    summary = pd.DataFrame(summ)

    # per region (cluster), over the years
    regs = []
    for (lvl, reg), g in reg_year.groupby(lv + ["region"]):
        g = g.reset_index(drop=True)
        st = _stats(g.yield_t_ha, g.harvest_year)
        regs.append(dict(sowing_level=lvl, region=reg, parent=g.parent.iloc[0], crop_ha=g.crop_ha.iloc[0],
                         area_share=g.crop_ha.iloc[0] / area_tot if area_tot else np.nan,
                         yield_mean=st["mean"], yield_sd=st["sd"], yield_cv_pct=st["cv_pct"], yield_min=st["min"],
                         yield_max=st["max"], production_mean_t=g.production_t.mean(), n_years=st["n_years"],
                         n_soils=int(g.n_soils.max()), **{c: g[c].mean() for c in ind}))
    by_region = pd.DataFrame(regs)
    if len(by_region):
        tot = by_region.groupby("sowing_level").production_mean_t.transform("sum")
        by_region["production_share"] = by_region.production_mean_t / tot

    # per soil, over the years
    by_soil = soil_year.groupby(lv + ["region", "soil_id"]).agg(
        soil_class=("soil_class", "first"), weight_used=("weight_used", "first"),
        **({"PAW_mm": ("PAW_mm", "first")} if "PAW_mm" in soil_year else {}),
        yield_mean=("yield_t_ha", "mean"), yield_sd=("yield_t_ha", "std"), yield_min=("yield_t_ha", "min"),
        yield_max=("yield_t_ha", "max"), n_years=("yield_t_ha", "size")).reset_index()

    # sowing dates side by side (whole area), and the best one each year
    sowing = pd.DataFrame()
    levels = sorted(by_year.sowing_level.unique())
    if len(levels) > 1:
        z = by_year[by_year.zone == ZONE]
        sowing = z.pivot_table(index="harvest_year", columns="sowing_level", values="yield_t_ha").reset_index()
        sowing["best"] = sowing[levels].idxmax(axis=1)
        sowing["spread_t_ha"] = sowing[levels].max(axis=1) - sowing[levels].min(axis=1)
        nr = z.pivot_table(index="harvest_year", columns="sowing_level", values="n_regions").reindex(sowing.harvest_year)
        sowing["partial"] = [", ".join(l for l in levels if nr.loc[y].get(l, 0) < tot_regions) for y in sowing.harvest_year]

    # observed vs simulated
    comp, comp_m = pd.DataFrame(), pd.DataFrame()
    if observed is not None and len(observed):
        sim = by_year[["sowing_level", "zone", "harvest_year", "yield_t_ha"]].rename(columns={"zone": "region"})
        ob = observed.copy()
        zones = set(sim.region)
        unmatched = sorted(set(ob.region) - zones)
        if unmatched and len(zones) and ZONE in zones:
            if set(ob.region) == set(unmatched) and ob.region.nunique() == 1:
                ob["region"] = ZONE                    # one observed series = the whole area
            else:
                notes.append("observed regions not found in the study: " + ", ".join(unmatched[:5]))
        ob["obs_5y_mean"] = five_year_mean(ob)         # 'moyenne quinquennale', from every observed year given
        comp = ob.merge(sim, on=["region", "harvest_year"])
        comp["error_t_ha"] = comp.yield_t_ha - comp.obs_t_ha
        comp["obs_vs_5y_pct"] = 100 * (comp.obs_t_ha / comp.obs_5y_mean - 1)
        comp["sim_vs_5y_pct"] = 100 * (comp.yield_t_ha / comp.obs_5y_mean - 1)
        m = []
        for (lvl, reg), g in comp.groupby(["sowing_level", "region"]):
            e = g.error_t_ha
            d = dict(sowing_level=lvl, region=reg, n_years=len(g), obs_mean=g.obs_t_ha.mean(),
                     sim_mean=g.yield_t_ha.mean(), bias=e.mean(), rmse=float(np.sqrt((e ** 2).mean())),
                     mape_pct=float((e.abs() / g.obs_t_ha).mean() * 100),
                     r=float(np.corrcoef(g.yield_t_ha, g.obs_t_ha)[0, 1])
                     if len(g) > 2 and g.yield_t_ha.std() > 0 and g.obs_t_ha.std() > 0 else np.nan)
            # the 5-year mean as a naive forecast: does APSIM say more about the year than the 5-year mean does?
            h = g.dropna(subset=["obs_5y_mean"])
            if len(h):
                e5 = h.obs_5y_mean - h.obs_t_ha
                d["rmse_5y"] = float(np.sqrt((e5 ** 2).mean()))
                d["rmse_sim_5y_years"] = float(np.sqrt((h.error_t_ha ** 2).mean()))
                d["skill_vs_5y"] = 1 - d["rmse_sim_5y_years"] / d["rmse_5y"] if d["rmse_5y"] > 0 else np.nan
                # same sign of the anomaly: the year above / below its 5-year mean in both
                d["same_direction"] = int((np.sign(h.yield_t_ha - h.obs_5y_mean) == np.sign(h.obs_t_ha - h.obs_5y_mean)).sum())
                d["n_years_5y"] = len(h)
            m.append(d)
        comp_m = pd.DataFrame(m)
        if comp.empty:
            notes.append("observed yields given, but no year in common with the simulations")

    return dict(summary=summary, by_year=by_year.drop(columns=["n_regions_all"]), by_region=by_region,
                by_soil=by_soil, region_year=reg_year.drop(columns=["w"]), sowing=sowing, observed=comp,
                observed_metrics=comp_m, notes=notes, levels=levels,
                area_ha=None if np.isnan(area_tot) else round(area_tot, 1),
                sources=sorted(rep.source.unique()) if "source" in rep else [])
