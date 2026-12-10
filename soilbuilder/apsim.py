"""Step 09 - APSIM configuration: one APSIM NG Soil node per kept soil, inserted into .apsimx templates,
laid out for vercye_ops; every non-PTF parameter is traced.

Node structure: APSIMInitiative/ApsimX Examples/Wheat.apsimx (file version 168), stored in
data/apsim_soil_template.json; only values are replaced (Alsace 06). vercye_ops validated APSIM 2025.11.7927:
open one generated file in that version before a large run (guide vercye_ops, section 01).

vercye integration (guide section 11):
  option 1  <region>_template.apsimx with the region's dominant soil  -> APSIM_TEMPLATE_PATHS, no code change
  option 2  <region>__<soil_id>_template.apsimx, one per main soil + soil_weights.csv to weight the yields
Plus <region>_all_soils.apsimx (one Simulation per soil) to compare soils in the APSIM GUI.
"""
from __future__ import annotations

import copy
import json
import math
import re
import sqlite3
from pathlib import Path

import numpy as np
import pandas as pd

from . import checks

DATA = Path(__file__).resolve().parent / "data"
SOIL_TYPE = "Models.Soils.Soil, Models"
SIM_TYPE = "Models.Core.Simulation, Models"
# APSIM Wheat example values by layer mid-depth (cm): depth defaults for non-PTF parameters (to calibrate)
EX_MID = [7.5, 22.5, 45, 75, 105, 135, 165]
EX_KL = [0.06, 0.06, 0.06, 0.04, 0.04, 0.02, 0.01]
EX_FBIOM = [0.04, 0.02, 0.02, 0.02, 0.01, 0.01, 0.01]
EX_FINERT = [0.4, 0.6, 0.8, 1.0, 1.0, 1.0, 1.0]
EX_FOM = [347.13, 270.34, 163.97, 99.45, 60.32, 36.59, 22.19]

TRACE = {   # parameter -> (source, value rule)   shown in the UI and written next to every soil
    "BD": ("input_data", "SoilGrids bdod, crop-weighted median"),
    "LL15, DUL, SAT, KS": ("computed_by_PTF", "primary PTF of the soil's plan (see ptf_plan)"),
    "AirDry": ("default_agronomic_assumption", "0.5 x LL15 above 15 cm, 0.8 x LL15 for 15-30 cm, LL15 below (APSoil)"),
    "Crop LL": ("default_agronomic_assumption", "= LL15"),
    "KL": ("default_agronomic_assumption", "APSIM Wheat example, interpolated by depth (to calibrate)"),
    "XF": ("default_agronomic_assumption", "1.0 in every layer (no root restriction)"),
    "Carbon": ("input_data", "SoilGrids soc / 10 (%), 0-30 cm mixed if plough_mix_soc"),
    "SoilCNRatio": ("default_agronomic_assumption", "12"),
    "FBiom, FInert, FOM": ("default_agronomic_assumption", "APSIM Wheat example, interpolated by depth"),
    "PH": ("input_data", "SoilGrids phh2o"),
    "Rocks": ("input_data", "SoilGrids cfvo / 100"),
    "SWCON": ("default_agronomic_assumption", "0.3"),
    "SummerDate / WinterDate": ("default_agronomic_assumption", "1-May / 1-Oct (north), 1-Nov / 1-Apr (south)"),
    "CN2Bare, Salb, U, Cona": ("default_agronomic_assumption", "APSIM Wheat example values"),
    "Initial water": ("default_agronomic_assumption", "full profile (DUL)"),
}


def _interp(x, xp, fp, log=False):
    if log:
        return [float(math.exp(v)) for v in np.interp(x, xp, np.log(fp))]
    return [float(v) for v in np.interp(x, xp, fp)]


def airdry_factor(mid_cm):
    return 0.5 if mid_cm < 15 else 0.8 if mid_cm < 30 else 1.0


def safe_name(s: str) -> str:
    return re.sub(r"[^A-Za-z0-9_]+", "_", str(s)).strip("_")


def build_soil(prim: pd.DataFrame, plan: dict, meta: dict, s, template=None):
    """prim: the soil's layers (top_cm, bottom_cm, BD.. from hydraulics.compute, possibly re-layered).
    Returns (node, report, layer_rows)."""
    tpl = copy.deepcopy(template or json.loads((DATA / "apsim_soil_template.json").read_text()))
    rep = checks.Report(meta["soil_id"])
    prim = prim.sort_values("top_cm").reset_index(drop=True)
    thick = [float(10 * (b - t)) for t, b in zip(prim.top_cm, prim.bottom_cm)]
    mid = [(t + b) / 2 for t, b in zip(prim.top_cm, prim.bottom_cm)]
    p = checks.fix_physical(dict(BD=prim.bd, LL15=prim.LL15, DUL=prim.DUL, SAT=prim.SAT, KS=prim.KS), rep)
    p["AirDry"] = [round(airdry_factor(m) * l, 3) for m, l in zip(mid, p["LL15"])]
    p["Thickness"] = thick
    kl = [round(x, 3) for x in _interp(mid, EX_MID, EX_KL)]
    xf = [1.0] * len(mid)
    n = len(mid)
    col = lambda k, nd, f=1.0, default=None: [round(float(v) * f, nd) if np.isfinite(v) else default
                                              for v in prim[k]] if k in prim else [default] * n
    lat, lon = meta.get("lat"), meta.get("lon")
    south = lat is not None and lat < 0
    tpl["Name"] = meta["soil_id"]
    tpl.update(RecordNumber=0, ASCOrder=None, ASCSubOrder=None, SoilType=meta.get("soil_class"), LocalName=None,
               Site=meta.get("region"), NearestTown=None, Region=meta.get("region"), State=None,
               Country=plan.get("country"), NaturalVegetation=None, ApsoilNumber=None,
               Latitude=None if lat is None else round(lat, 4), Longitude=None if lon is None else round(lon, 4),
               LocationAccuracy=meta.get("location_accuracy", "crop-weighted centroid of the soil class"),
               YearOfSampling=0,
               DataSource=f"SoilGrids 2.0 (ISRIC, {meta.get('res_m', 250)} m, mean); {meta.get('data_note', '')}".strip(),
               Comments=(f"PTF {plan.get('primary_used')} (region '{plan.get('region')}', DUL {plan.get('dul_kpa'):g} kPa); "
                         f"ensemble {', '.join(plan.get('ensemble_used', []))}; difficult soil: {plan.get('difficult')}; "
                         f"crop weight {meta.get('weight', 1):.3f}. Non-PTF parameters are defaults to calibrate "
                         f"(see traceability.json). soil_builder."))
    crops = [s.crop] + [c for c in s.extra_crops if c != s.crop]
    for ch in tpl["Children"]:
        t = ch["$type"].split(",")[0]
        if "Thickness" in ch:
            ch["Thickness"] = thick
        if t == "Models.Soils.Physical":
            ch.update(BD=p["BD"], AirDry=p["AirDry"], LL15=p["LL15"], DUL=p["DUL"], SAT=p["SAT"], KS=p["KS"],
                      ParticleSizeClay=col("clay", 1), ParticleSizeSand=col("sand", 1), ParticleSizeSilt=col("silt", 1),
                      Rocks=col("cfvo", 3, 0.01, 0.0))
            base = next(c for c in ch["Children"] if c["$type"].startswith("Models.Soils.SoilCrop"))
            ch["Children"] = [c for c in ch["Children"] if not c["$type"].startswith("Models.Soils.SoilCrop")]
            for crop in crops:
                sc = copy.deepcopy(base)
                sc.update(Name=f"{crop}Soil", LL=p["LL15"], KL=kl, XF=xf)
                ch["Children"].append(sc)
        elif t == "Models.WaterModel.WaterBalance":
            ch.update(SummerDate="1-Nov" if south else "1-May", WinterDate="1-Apr" if south else "1-Oct",
                      SWCON=[0.3] * n)
        elif t == "Models.Soils.Organic":
            ch.update(Carbon=col("oc_pct", 3), SoilCNRatio=[s.soil_cn_ratio] * n,
                      FBiom=[round(x, 3) for x in _interp(mid, EX_MID, EX_FBIOM)],
                      FInert=[round(x, 3) for x in _interp(mid, EX_MID, EX_FINERT)],
                      FOM=[round(x, 1) for x in _interp(mid, EX_MID, EX_FOM, log=True)])
        elif t == "Models.Soils.Chemical":
            ch.update(PH=col("ph", 2, default=7.0))
            if "CEC" in ch and "cec" in prim:
                ch["CEC"] = col("cec", 1)
        elif t == "Models.Soils.Water":
            ch.update(InitialValues=p["DUL"], RelativeTo="LL15", FilledFromTop=False,
                      InitialPAWmm=round(sum((d - l) * th for d, l, th in zip(p["DUL"], p["LL15"], thick)), 1))
        elif t == "Models.Soils.Solute":
            ch["InitialValues"] = [ch["InitialValues"][0]] * n
    checks.apsim_check(p, p["LL15"], kl, xf, rep)
    rows = []
    for i in range(n):
        rows.append(dict(soil_id=meta["soil_id"], region=meta.get("region"), soil_class=meta.get("soil_class"),
                         weight=meta.get("weight", 1.0), layer=i + 1, top_mm=prim.top_cm[i] * 10,
                         bottom_mm=prim.bottom_cm[i] * 10, thickness_mm=thick[i],
                         **{k: p[k][i] for k in ("BD", "AirDry", "LL15", "DUL", "SAT", "KS")},
                         crop_LL=p["LL15"][i], KL=kl[i], XF=xf[i], Carbon_pct=col("oc_pct", 3)[i], pH=col("ph", 2)[i],
                         clay=col("clay", 1)[i], sand=col("sand", 1)[i], silt=col("silt", 1)[i],
                         PAW_mm=round((p["DUL"][i] - p["LL15"][i]) * thick[i], 1)))
    return tpl, rep, rows


# ------------------------------------------------------------------ insertion into .apsimx
def _replace(node, soil) -> int:
    k = 0
    for i, c in enumerate(node.get("Children", [])):
        if c.get("$type") == SOIL_TYPE:
            new = copy.deepcopy(soil)
            new["LocalName"], new["Name"] = soil["Name"], c["Name"]     # keep [Soil] references working
            node["Children"][i] = new
            k += 1
        else:
            k += _replace(c, soil)
    return k


def _sims(root):
    return [c for c in root.get("Children", []) if c.get("$type") == SIM_TYPE]


def insert(template: dict, soil: dict, sim_name: str | None = None) -> dict:
    doc = copy.deepcopy(template)
    if _replace(doc, soil) == 0:
        raise ValueError("no Soil node in the .apsimx template")
    if sim_name and _sims(doc):
        _sims(doc)[0]["Name"] = sim_name
    return doc


def all_soils(template: dict, soils: list[dict], prefix: str) -> dict:
    doc = copy.deepcopy(template)
    sims = _sims(doc)
    if len(sims) != 1:
        raise ValueError(f"template must contain exactly 1 Simulation, found {len(sims)}")
    base = sims[0]
    pos = doc["Children"].index(base)
    rest = [c for c in doc["Children"] if c is not base]
    for k, s in enumerate(soils):
        sim = copy.deepcopy(base)
        _replace(sim, s)
        sim["Name"] = f"{prefix}__{s['Name']}"
        rest.insert(pos + k, sim)
    doc["Children"] = rest
    return doc


def export_vercye(out: Path, nodes: dict[str, dict], weights: pd.DataFrame, template_path=None) -> list[str]:
    """Write the .apsimx files for vercye_ops. weights: region, soil_id, weight (kept soils)."""
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    tpath = Path(template_path) if template_path else DATA / "Wheat_example.apsimx"
    tpl = json.loads(tpath.read_text(encoding="utf-8-sig"))
    written, paths = [], {}
    for region, g in weights.groupby("region", sort=False):
        g = g.sort_values("weight", ascending=False)
        r = safe_name(region)
        dom = g.soil_id.iloc[0]
        f = out / f"{r}_template.apsimx"
        f.write_text(json.dumps(insert(tpl, nodes[dom], f"{r}__{dom}"), indent=1))
        written.append(f.name)
        paths[r] = str(f.name)
        for sid in g.soil_id:
            f = out / f"{r}__{sid}_template.apsimx"
            f.write_text(json.dumps(insert(tpl, nodes[sid], f"{r}__{sid}"), indent=1))
            written.append(f.name)
        f = out / f"{r}_all_soils.apsimx"
        f.write_text(json.dumps(all_soils(tpl, [nodes[s] for s in g.soil_id], r), indent=1))
        written.append(f.name)
    weights.to_csv(out / "soil_weights.csv", index=False)
    snippet = ("# vercye_ops config.yaml, option 1 (dominant soil per region). Region names must match\n"
               "# the cleaned names of your shapefile (cleaned_region_name_vercye).\n"
               "APSIM_TEMPLATE_PATHS_FILTER_COL_NAME: cleaned_region_name_vercye\nAPSIM_TEMPLATE_PATHS:\n" +
               "".join(f"  {k}: \"<path>/{v}\"\n" for k, v in paths.items()))
    (out / "vercye_template_paths.yaml").write_text(snippet)
    return written + ["soil_weights.csv", "vercye_template_paths.yaml"]


# ------------------------------------------------------------------ ready-to-run simulations (Alsace 08-09)
def _desc(node, prefix):
    out = []
    for c in node.get("Children", []):
        if c.get("$type", "").startswith(prefix):
            out.append(c)
        out += _desc(c, prefix)
    return out


def management(lat: float, s, clim: dict | None = None) -> dict:
    """Sowing / N settings for a region. 'auto' window and cultivar follow the climate (weather.climate/sowing):
    winter wheat sown 10-oct..15-nov with Winter Quick in temperate climates (the Alsace set), spring wheat after
    the thaw in cold ones, cool-season Hartog in subtropical and tropical ones. 250 pl/m2, 150 mm rows, 160 kg
    N at sowing. Without weather the zone comes from the latitude."""
    from . import weather
    so = weather.sowing(clim or weather.climate(None, lat))
    a = lambda v, k: so[k] if v == "auto" else v
    return dict(StartDate=a(s.sow_start, "StartDate"), EndDate=a(s.sow_end, "EndDate"),
                MinESW=s.sow_min_esw, MinRain=s.sow_min_rain, CultivarName=a(s.cultivar, "CultivarName"),
                Population=s.population, RowSpacing=s.row_spacing, SowingDepth=s.sowing_depth,
                Amount=s.n_at_sowing, warnings=so["warnings"])


def _set_params(m, values):
    for p in m.get("Parameters", []):
        if p["Key"] in values and values[p["Key"]] is not None:
            p["Value"] = str(values[p["Key"]])


def add_daily_lai(sim: dict, crop: str = "Wheat") -> None:
    """Daily report 'DailyLAI' (date, LAI) next to the first Report, to compare with Sentinel-2 (step 11)."""
    if any(c.get("Name") == "DailyLAI" for c in _desc(sim, "Models.Report")):
        return

    def find(n):
        for c in n.get("Children", []):
            if c.get("$type", "").startswith("Models.Report"):
                return n
            f = find(c)
            if f is not None:
                return f
        return None
    parent = find(sim)
    if parent is None:
        return
    parent["Children"].append({"$type": "Models.Report, Models", "VariableNames": [
        "[Clock].Today", f"[{crop}].LAI", f"[{crop}].Phenology.Zadok.Stage"], "EventNames": ["[Clock].DoReport"],
        "GroupByVariableName": None, "Name": "DailyLAI", "ResourceName": None, "Children": [], "Enabled": True,
        "ReadOnly": False})


def configure_sim(sim: dict, met_name: str | None, start: str, end: str, mgmt: dict | None) -> dict:
    """Clock, weather file (relative to the .apsimx) and management of one Simulation node (in place)."""
    for c in _desc(sim, "Models.Clock"):
        c["Start"], c["End"] = f"{start}T00:00:00", f"{end}T00:00:00"
    if met_name:
        for w in _desc(sim, "Models.Climate.Weather"):
            w["FileName"] = met_name
    if mgmt:
        for m in _desc(sim, "Models.Manager"):
            keys = {p["Key"] for p in m.get("Parameters", [])}
            if {"StartDate", "EndDate", "CultivarName"} <= keys:            # the sowing rule
                _set_params(m, {k: v for k, v in mgmt.items() if k not in ("Amount", "warnings")})
            elif {"FertiliserType", "Amount"} <= keys:                       # fertiliser at sowing
                _set_params(m, {"Amount": mgmt["Amount"]})
    return sim


def build_simulations(out: Path, nodes: dict, weights: pd.DataFrame, template_path, regions: dict, s) -> list[dict]:
    """One <Region>.apsimx per region, one Simulation per kept soil (same weather and management), its .met next
    to it, ready to open in APSIM and Run. regions: region -> dict(met=<file name or None>, lat, start, end).
    Returns the legend rows (which simulation = which soil, its weight)."""
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    tpath = Path(template_path) if template_path else DATA / "Wheat_example.apsimx"
    tpl = json.loads(tpath.read_text(encoding="utf-8-sig"))
    use_mgmt = s.management == "builtin" or (s.management == "auto" and not template_path)
    legend = []
    for region, g in weights.groupby("region", sort=False):
        info = regions.get(region) or {}
        g = g.sort_values("weight", ascending=False).reset_index(drop=True)
        if s.dominant_only:
            g = g.head(1)
        rs = safe_name(region)
        doc = copy.deepcopy(tpl)
        sims = _sims(doc)
        if len(sims) != 1:
            raise ValueError(f"template must contain exactly 1 Simulation, found {len(sims)}")
        base = sims[0]
        pos = doc["Children"].index(base)
        rest = [c for c in doc["Children"] if c is not base]
        mg = management(info.get("lat"), s, info.get("climate")) if use_mgmt else None
        for k, r in g.iterrows():
            sim = copy.deepcopy(base)
            _replace(sim, nodes[r.soil_id])
            sim["Name"] = f"{rs}__{r.soil_id}"
            configure_sim(sim, info.get("met"), info["start"], info["end"], mg)
            if getattr(s, "lai_daily_report", True):
                add_daily_lai(sim, s.crop)
            rest.insert(pos + k, sim)
            legend.append(dict(file=f"{rs}.apsimx", simulation=sim["Name"], region=region, soil_id=r.soil_id,
                               soil_class=r.soil_class, weight=round(float(r.weight), 4),
                               weight_used=round(float(r.weight / g.weight.sum()), 4),
                               PAW_mm=round(float(r.PAW_mm_profile), 1), weather=info.get("met") or "template",
                               start=info["start"], end=info["end"],
                               sowing=f"{mg['StartDate']}..{mg['EndDate']}" if mg else "template",
                               cultivar=mg["CultivarName"] if mg else "template",
                               climate=(info.get("climate") or {}).get("zone", ""),
                               **({"parent_region": r.parent_region, "parent_share": float(r.parent_share)}
                                  if "parent_region" in g else {})))
        doc["Children"] = rest
        (out / f"{rs}.apsimx").write_text(json.dumps(doc, indent=1))
    pd.DataFrame(legend).to_csv(out / "legend.csv", index=False)
    return legend


# ------------------------------------------------------------------ after APSIM: weighted yield (Alsace 10)
def weighted_yield(db_paths, weights: pd.DataFrame, yield_col="Yield") -> pd.DataFrame:
    """Simulations named '<region>__<soil_id>' (as written above); yield in kg/ha -> t/ha, crop-weighted."""
    res = []
    for p in db_paths:
        con = sqlite3.connect(p)
        try:
            sims = pd.read_sql("SELECT ID, Name FROM _Simulations", con)
            rep = pd.read_sql("SELECT * FROM Report", con)
        finally:
            con.close()
        dc = next(c for c in rep.columns if c.lower() in ("clock.today", "[clock].today", "today"))
        rep = rep.merge(sims, left_on="SimulationID", right_on="ID")
        rep["date"] = pd.to_datetime(rep[dc])
        res.append(rep[["Name", "date", yield_col]])
    r = pd.concat(res, ignore_index=True)
    r["soil_id"] = r.Name.str.split("__").str[-1]
    r = r.merge(weights[["region", "soil_id", "weight"]], on="soil_id")
    r["year"] = r.date.dt.year
    r["t_ha"] = r[yield_col] / 1000
    out = []
    for (reg, y), g in r.groupby(["region", "year"]):
        w = g.weight / g.weight.sum()
        out.append(dict(region=reg, harvest_year=y, yield_t_ha=round(float((g.t_ha * w).sum()), 2), n_soils=len(g)))
    out = pd.DataFrame(out)
    if "parent_region" in weights and weights.parent_region.notna().any():   # sub-regions -> parent region
        sh = weights.drop_duplicates("region").set_index("region")[["parent_region", "parent_share"]]
        o = out.join(sh, on="region")
        par = []
        for (pr, y), g in o.groupby(["parent_region", "harvest_year"]):
            ww = g.parent_share / g.parent_share.sum()
            par.append(dict(region=pr, harvest_year=y, yield_t_ha=round(float((g.yield_t_ha * ww).sum()), 2),
                            n_soils=int(g.n_soils.sum()), n_subregions=len(g)))
        out = pd.concat([o.drop(columns=["parent_share"]), pd.DataFrame(par)], ignore_index=True)
    return out
