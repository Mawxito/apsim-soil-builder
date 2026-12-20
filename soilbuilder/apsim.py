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

from . import checks, soil_params

DATA = Path(__file__).resolve().parent / "data"
SOIL_TYPE = "Models.Soils.Soil, Models"
SIM_TYPE = "Models.Core.Simulation, Models"
# APSIM Wheat example values by layer mid-depth (cm): depth defaults for non-PTF parameters (to calibrate)
EX_MID = [7.5, 22.5, 45, 75, 105, 135, 165]
EX_KL = [0.06, 0.06, 0.06, 0.04, 0.04, 0.02, 0.01]
EX_FBIOM = [0.04, 0.02, 0.02, 0.02, 0.01, 0.01, 0.01]
EX_FINERT = [0.4, 0.6, 0.8, 1.0, 1.0, 1.0, 1.0]
EX_FOM = [347.13, 270.34, 163.97, 99.45, 60.32, 36.59, 22.19]

# Every value the soil builder does NOT derive from the data: the defaults, editable in the app (tab "Defaults")
# or with --set apsim_defaults='{"SWCON": 0.4}'. Depth profiles are given at EX_MID (cm) and interpolated.
# key -> (default, unit, APSIM node.field, what it is)   settings fields (population...) are edited directly.
DEFAULTS = {
    "KL": (EX_KL, "/day", "SoilCrop.KL", "root water extraction rate by depth (7.5..165 cm)"),
    "XF": (1.0, "0-1", "SoilCrop.XF", "root exploration factor (1 = no restriction)"),
    "AirDry_0_15": (0.5, "x LL15", "Physical.AirDry", "air-dry water content above 15 cm"),
    "AirDry_15_30": (0.8, "x LL15", "Physical.AirDry", "air-dry water content 15-30 cm (LL15 below)"),
    "SWCON": (0.3, "/day", "SoilWater.SWCON", "drainage coefficient"),
    "CN2Bare": (73.0, "-", "SoilWater.CN2Bare", "runoff curve number, bare soil"),
    "CNRed": (20.0, "-", "SoilWater.CNRed", "curve number reduction at full cover"),
    "CNCov": (0.8, "0-1", "SoilWater.CNCov", "cover for the full reduction"),
    "Salb": (0.12, "0-1", "SoilWater.Salb", "bare soil albedo"),
    "SummerU": (5.0, "mm", "SoilWater.SummerU", "stage 1 evaporation, summer"),
    "WinterU": (5.0, "mm", "SoilWater.WinterU", "stage 1 evaporation, winter"),
    "SummerCona": (5.0, "mm/day^0.5", "SoilWater.SummerCona", "stage 2 evaporation, summer"),
    "WinterCona": (5.0, "mm/day^0.5", "SoilWater.WinterCona", "stage 2 evaporation, winter"),
    "DiffusConst": (40.0, "-", "SoilWater.DiffusConst", "unsaturated flow constant"),
    "DiffusSlope": (16.0, "-", "SoilWater.DiffusSlope", "unsaturated flow slope"),
    "SoilCNRatio": (12.0, "-", "Organic.SoilCNRatio", "soil C:N ratio"),
    "FOMCNRatio": (40.0, "-", "Organic.FOMCNRatio", "fresh organic matter C:N ratio"),
    "FBiom": (EX_FBIOM, "0-1", "Organic.FBiom", "microbial fraction of humic C by depth"),
    "FInert": (EX_FINERT, "0-1", "Organic.FInert", "inert fraction of C by depth"),
    "FOM": (EX_FOM, "kg/ha", "Organic.FOM", "fresh organic matter by depth (log interpolated)"),
    "InitialWater": (1.0, "0-1 of PAW", "Water.InitialValues", "initial soil water (1 = full profile, DUL)"),
    "NO3": (1.0, "ppm", "NO3.InitialValues", "initial nitrate, every layer"),
    "NH4": (0.1, "ppm", "NH4.InitialValues", "initial ammonium, every layer"),
}
MGMT_DEFAULTS = {   # settings field -> (unit, Manager parameter, what it is)
    "population": ("plants/m2", "Population", "plant density"),
    "row_spacing": ("mm", "RowSpacing", "row spacing"),
    "sowing_depth": ("mm", "SowingDepth", "sowing depth"),
    "n_at_sowing": ("kg N/ha", "Amount", "N fertiliser at sowing (NO3N)"),
    "n_tillering": ("kg N/ha", "FertiliseTillering.Amount", "N fertiliser at the end of winter, tillering (0 = none)"),
    "tillering_date": ("d-mmm", "FertiliseTillering.Date", "date of the end-of-winter (tillering) N application"),
    "n_z31": ("kg N/ha", "FertiliseZadokStage31.Amount", "N fertiliser at Zadok 31, first node (0 = none)"),
    "n_z39": ("kg N/ha", "FertiliseZadokStage39.Amount", "N fertiliser at Zadok 39, flag leaf (0 = none)"),
    "n_z40": ("kg N/ha", "FertiliseZadokStage40.Amount", "N fertiliser at Zadok 40, booting (0 = none)"),
    "sow_min_esw": ("mm", "MinESW", "minimum extractable soil water to sow (-1 = fixed date)"),
    "sow_min_rain": ("mm", "MinRain", "minimum rain to sow (-1 = fixed date)"),
}


def dflt(s, key):
    """Value of a default, with the study's override (settings.apsim_defaults) if any."""
    if key == "SoilCNRatio" and "SoilCNRatio" not in (getattr(s, "apsim_defaults", None) or {}):
        return float(s.soil_cn_ratio)
    v = (getattr(s, "apsim_defaults", None) or {}).get(key, DEFAULTS[key][0])
    return [float(x) for x in v] if isinstance(v, (list, tuple)) else float(v)


TRACE = {   # parameter -> (source, value rule)   shown in the UI and written next to every soil
    "BD": ("input_data", "SoilGrids bdod, crop-weighted median"),
    "LL15, DUL, SAT, KS": ("computed_by_PTF", "primary PTF of the soil's plan (see ptf_plan)"),
    "AirDry": ("default_agronomic_assumption", "0.5 x LL15 above 15 cm, 0.8 x LL15 for 15-30 cm, LL15 below (APSoil)"),
    "Crop LL": ("default_agronomic_assumption", "= LL15, or rising with depth below 40 cm (crop_ll = depth)"),
    "KL": ("default_agronomic_assumption", "APSIM Wheat example, interpolated by depth (to calibrate)"),
    "XF": ("default_agronomic_assumption", "1.0 in every layer (no root restriction)"),
    "Carbon": ("input_data", "SoilGrids soc / 10 (%), 0-30 cm mixed if plough_mix_soc"),
    "SoilCNRatio": ("input_data", "soil_params auto: SoilGrids soc / nitrogen by layer (6-25); else 12"),
    "FBiom, FInert, FOM": ("default_agronomic_assumption", "APSIM Wheat example, interpolated by depth"),
    "PH": ("input_data", "SoilGrids phh2o"),
    "Rocks": ("input_data", "SoilGrids cfvo / 100"),
    "SWCON": ("default_agronomic_assumption", "soil_params auto: by layer texture class (0.25 clay .. 0.75 sand); else 0.3"),
    "SummerDate / WinterDate": ("default_agronomic_assumption", "1-May / 1-Oct (north), 1-Nov / 1-Apr (south)"),
    "CN2Bare, Salb, DiffusConst/Slope": ("default_agronomic_assumption",
                                         "soil_params auto: top-layer texture class (APSIM SoilWat guidance); else fixed"),
    "U, Cona, CNRed, CNCov": ("default_agronomic_assumption", "APSIM Wheat example values"),
    "Initial water": ("default_agronomic_assumption", "full profile (DUL)"),
}


def _interp(x, xp, fp, log=False):
    if log:
        return [float(math.exp(v)) for v in np.interp(x, xp, np.log(fp))]
    return [float(v) for v in np.interp(x, xp, fp)]


def crop_lower_limit(mid_cm, ll15, dul, rule="ll15"):
    """Crop lower limit by layer. "ll15": = LL15. "depth": LL15 in the top 40 cm, then rising towards DUL with
    depth, LL = LL15 + min(0.97, (mid - 40) / 150) x (DUL - LL15): roots extract less of the deep water (the
    rule of Yuval Sadeh's France wheat soils, NASA Harvest; same shape as APSoil crop LLs)."""
    if rule == "ll15":
        return list(ll15)
    if rule != "depth":
        raise ValueError(f"crop_ll must be 'll15' or 'depth', not '{rule}'")
    return [round(l + min(0.97, max(0.0, (m - 40) / 150)) * (d - l), 3) for m, l, d in zip(mid_cm, ll15, dul)]


def airdry_factor(mid_cm, top=0.5, mid=0.8):
    return top if mid_cm < 15 else mid if mid_cm < 30 else 1.0


def safe_name(s: str) -> str:
    return re.sub(r"[^A-Za-z0-9_]+", "_", str(s)).strip("_")


def build_soil(prim: pd.DataFrame, plan: dict, meta: dict, s, template=None):
    """prim: the soil's layers (top_cm, bottom_cm, BD.. from hydraulics.compute, possibly re-layered).
    Returns (node, report, layer_rows)."""
    tpl = copy.deepcopy(template or json.loads((DATA / "apsim_soil_template.json").read_text(encoding="utf-8")))
    rep = checks.Report(meta["soil_id"])
    prim = prim.sort_values("top_cm").reset_index(drop=True)
    thick = [float(10 * (b - t)) for t, b in zip(prim.top_cm, prim.bottom_cm)]
    mid = [(t + b) / 2 for t, b in zip(prim.top_cm, prim.bottom_cm)]
    p = checks.fix_physical(dict(BD=prim.bd, LL15=prim.LL15, DUL=prim.DUL, SAT=prim.SAT, KS=prim.KS), rep)
    p["AirDry"] = [round(airdry_factor(m, dflt(s, "AirDry_0_15"), dflt(s, "AirDry_15_30")) * l, 3)
                   for m, l in zip(mid, p["LL15"])]
    p["Thickness"] = thick
    kl = [round(x, 3) for x in _interp(mid, EX_MID, dflt(s, "KL"))]
    xf = [dflt(s, "XF")] * len(mid)
    crop_ll = crop_lower_limit(mid, p["LL15"], p["DUL"], getattr(s, "crop_ll", "ll15"))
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
    ov = getattr(s, "apsim_defaults", None) or {}
    auto = soil_params.auto(col("sand", 3), col("silt", 3), col("clay", 3), col("oc_pct", 4, 10.0),
                            col("n_gkg", 4), s.soil_cn_ratio) if getattr(s, "soil_params", "fixed") == "auto" else {}
    use = lambda k: k in auto and k not in ov          # an auto value, unless set in the Defaults tab
    prof = lambda k, log=False: soil_params.as_profile(dflt(s, k), mid, EX_MID, log)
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
                sc.update(Name=f"{crop}Soil", LL=crop_ll, KL=kl, XF=xf)
                ch["Children"].append(sc)
        elif t == "Models.WaterModel.WaterBalance":
            ch.update(SummerDate="1-Nov" if south else "1-May", WinterDate="1-Apr" if south else "1-Oct",
                      SWCON=auto["SWCON"] if use("SWCON") else [round(x, 3) for x in prof("SWCON")],
                      **{k: auto[k] if use(k) else dflt(s, k)
                         for k in ("CN2Bare", "CNRed", "CNCov", "Salb", "SummerU", "WinterU",
                                   "SummerCona", "WinterCona", "DiffusConst", "DiffusSlope")})
        elif t == "Models.Soils.Organic":
            cn = auto["SoilCNRatio"] if use("SoilCNRatio") and auto.get("cn_from_soilgrids") \
                else [round(x, 1) for x in prof("SoilCNRatio")]
            ch.update(Carbon=col("oc_pct", 3), SoilCNRatio=cn,
                      FOMCNRatio=dflt(s, "FOMCNRatio"),
                      FBiom=[round(x, 3) for x in _interp(mid, EX_MID, dflt(s, "FBiom"))],
                      FInert=[round(x, 3) for x in _interp(mid, EX_MID, dflt(s, "FInert"))],
                      FOM=[round(x, 1) for x in _interp(mid, EX_MID, dflt(s, "FOM"), log=True)])
        elif t == "Models.Soils.Chemical":
            ch.update(PH=col("ph", 2, default=7.0))
            if "CEC" in ch and "cec" in prim:
                ch["CEC"] = col("cec", 1)
        elif t == "Models.Soils.Water":
            f = dflt(s, "InitialWater")
            ini = [round(l + f * (d - l), 4) for d, l in zip(p["DUL"], p["LL15"])]
            ch.update(InitialValues=ini, RelativeTo="LL15", FilledFromTop=False,
                      InitialPAWmm=round(sum((v - l) * th for v, l, th in zip(ini, p["LL15"], thick)), 1))
        elif t == "Models.Soils.Solute":
            v = dflt(s, ch["Name"]) if ch.get("Name") in ("NO3", "NH4") else ch["InitialValues"][0]
            ch["InitialValues"] = [v] * n
    checks.apsim_check(p, crop_ll, kl, xf, rep)
    rows = []
    for i in range(n):
        rows.append(dict(soil_id=meta["soil_id"], region=meta.get("region"), soil_class=meta.get("soil_class"),
                         weight=meta.get("weight", 1.0), layer=i + 1, top_mm=prim.top_cm[i] * 10,
                         bottom_mm=prim.bottom_cm[i] * 10, thickness_mm=thick[i],
                         **{k: p[k][i] for k in ("BD", "AirDry", "LL15", "DUL", "SAT", "KS")},
                         crop_LL=crop_ll[i], KL=kl[i], XF=xf[i], Carbon_pct=col("oc_pct", 3)[i], pH=col("ph", 2)[i],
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


# APSIM NG Wheat cultivars (Models/Resources/Wheat.json) by growth habit, from their vernalisation need
# ([Phenology].CAMP.FLNparams.VrnLN: >= 5 winter type, <= 3 spring type). Offered in the "Cultivar" list; when
# the crop mask fixes the habit (WorldCereal winter / spring cereals) only that habit can be chosen.
WHEAT_CULTIVARS = {
    "winter": ["Winter Very-Quick", "Winter Quick", "Winter Mid", "Winter Very Slow", "Anapurna", "Accroc",
               "Cesario", "Calibro", "Dekan", "Rosario", "Ararat", "Robigus", "Rex", "Stephens", "Keyu13",
               "Rosella", "Revenue", "Manning"],
    "spring": ["Spring Very Quick-Quick", "Spring Quick", "Spring Quick-Mid", "Spring Mid", "Spring Mid-Slow",
               "Spring Slow", "Hartog", "Janz", "Yitpi", "Mace", "Scepter", "Tybalt", "Yecora", "Konya", "HAR1685",
               "Gorgan", "AGP_FAST"],
}


WARM_LAT = 35.0     # below this latitude WorldCereal "winter cereals" are mostly cool-season spring types


def cultivars_for(crop_key: str, lat: float | None = None) -> dict:
    """Cultivars that can be chosen for a crop of parcels.CROPS: {"winter": [...], "spring": [...]}. One habit
    only for WorldCereal spring cereals, and for winter cereals outside the warm latitudes (|lat| < 35, where
    the "winter" cereal season is the cool season of spring wheats); none for maize (built-in management is
    wheat's: use a maize .apsimx template)."""
    from .parcels import CROP_HABIT, crop_info
    if crop_info(crop_key)["apsim"] != "Wheat":
        return {}
    habit = CROP_HABIT.get(crop_key)
    if habit == "winter" and lat is not None and abs(lat) < WARM_LAT:
        habit = None
    return {h: v for h, v in WHEAT_CULTIVARS.items() if habit in (None, h)}


def management(lat: float, s, clim: dict | None = None) -> dict:
    """Sowing / N settings for a region. 'auto' window and cultivar follow the climate (weather.climate/sowing):
    winter wheat sown 10-oct..15-nov with Winter Quick in temperate climates (the Alsace set), spring wheat after
    the thaw in cold ones, cool-season Hartog in subtropical and tropical ones. With a WorldCereal winter / spring
    cereals mask the habit of the mask wins, and a chosen cultivar of the other habit is replaced. 250 pl/m2,
    150 mm rows, 160 kg N at sowing. Without weather the zone comes from the latitude."""
    from . import weather
    from .parcels import CROP_HABIT
    habit = CROP_HABIT.get(getattr(s, "crop_type", ""))
    clim = clim or weather.climate(None, lat)
    so = weather.sowing(clim, habit)
    a = lambda v, k: so[k] if v == "auto" else v
    cv = a(s.cultivar, "CultivarName")
    if habit == "winter" and clim["zone"] not in ("temperate", "cold"):
        habit = None                       # cool-season cereals of warm climates: any habit
    if habit and s.cultivar != "auto" and s.cultivar not in WHEAT_CULTIVARS[habit]:
        so["warnings"].append(f"cultivar '{s.cultivar}' is not a {habit} type but the mask is {habit} cereals: "
                              f"'{so['CultivarName']}' used")
        cv = so["CultivarName"]
    return dict(StartDate=a(s.sow_start, "StartDate"), EndDate=a(s.sow_end, "EndDate"),
                MinESW=s.sow_min_esw, MinRain=s.sow_min_rain, CultivarName=cv,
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


def _node(t, name, children=(), **kw):
    return {"$type": f"{t}, Models", **kw, "Name": name, "ResourceName": None, "Children": list(children),
            "Enabled": True, "ReadOnly": False}


def _zone_of(sim, pred):
    """The node (Zone) holding the first child for which pred(child) is true."""
    for c in sim.get("Children", []):
        if pred(c):
            return sim
        z = _zone_of(c, pred)
        if z is not None:
            return z
    return None


def add_zadok_n(sim: dict, stages: dict, crop: str = "Wheat") -> None:
    """One manager per Zadok stage {31: kg N/ha, ...}: NO3N applied once the crop reaches that stage (Yuval Sadeh's
    France wheat managers). Written in the style of the template's 'Fertilise at sowing' manager (same file
    version), next to it."""
    fert = next((m for m in _desc(sim, "Models.Manager")
                 if {"FertiliserType", "Amount"} <= {p["Key"] for p in m.get("Parameters", [])}), None)
    zone = _zone_of(sim, lambda c: c is fert) if fert else _zone_of(sim, lambda c: c.get("$type", "").startswith("Models.Manager"))
    if zone is None:
        return
    code = ["using Models.Soils;", "using System;", "using System.Linq;", "using Models.Core;", "using Models.PMF;",
            "namespace Models", "{", "    [Serializable]", "    public class Script : Model", "    {",
            "        [Link] Fertiliser Fertiliser;", "        private bool fertilised = false;", "",
            '        [Description("Crop to be fertilised")]', "        public IPlant Crop { get; set; }", "",
            '        [Description("Zadok growth stage that triggers fertiliser application")]',
            "        public double ZadokStage { get; set; }", "",
            '        [Description("Type of fertiliser to apply? ")] ',
            "        public Fertiliser.Types FertiliserType { get; set; }", "",
            '        [Description("Amount of fertiliser to be applied (kg/ha)")]',
            "        public double Amount { get; set; }", "",
            '        [EventSubscribe("Sowing")]', "        private void OnSowing(object sender, EventArgs e)",
            "        {", "            fertilised = false;", "        }", "",
            '        [EventSubscribe("DoManagement")]', "        private void OnDoManagement(object sender, EventArgs e)",
            "        {", "            Plant plant = Crop as Plant;",
            "            if (plant != null && plant.IsAlive && !fertilised && Amount > 0 && plant.Phenology.Zadok >= ZadokStage)",
            "            {", "                Fertiliser.Apply(Amount: Amount, Type: FertiliserType);",
            "                fertilised = true;", "            }", "        }", "    }", "}"]
    pos = zone["Children"].index(fert) + 1 if fert else len(zone["Children"])
    for k, (stage, amount) in enumerate(sorted(stages.items())):
        if not amount:
            continue
        zone["Children"].insert(pos + k, _node("Models.Manager", f"FertiliseZadokStage{stage:g}", CodeArray=code,
                                               Parameters=[dict(Key="Crop", Value=crop),
                                                           dict(Key="ZadokStage", Value=f"{stage:g}"),
                                                           dict(Key="FertiliserType", Value="NO3N"),
                                                           dict(Key="Amount", Value=f"{float(amount):g}")]))


def add_dated_n(sim: dict, name: str, date: str, amount: float, crop: str = "Wheat") -> None:
    """A manager `name` applying `amount` kg N/ha as NO3N on `date` (d-mmm) each year the crop is alive: the
    end-of-winter (tillering) application of French practice. A date, not a Zadok stage, because APSIM Wheat
    goes from Zadok ~19 straight to 30+ in spring (no 2x stages), so a Zadok 25 trigger fires with Zadok 31.
    Placed next to the other N managers, in the same style."""
    fert = next((m for m in _desc(sim, "Models.Manager")
                 if {"FertiliserType", "Amount"} <= {p["Key"] for p in m.get("Parameters", [])}), None)
    zone = _zone_of(sim, lambda c: c is fert) if fert else _zone_of(sim, lambda c: c.get("$type", "").startswith("Models.Manager"))
    if zone is None or not amount:
        return
    code = ["using Models.Soils;", "using System;", "using System.Linq;", "using Models.Core;", "using Models.PMF;",
            "using APSIM.Shared.Utilities;",
            "namespace Models", "{", "    [Serializable]", "    public class Script : Model", "    {",
            "        [Link] Clock Clock;", "        [Link] Fertiliser Fertiliser;", "",
            '        [Description("Crop to be fertilised")]', "        public IPlant Crop { get; set; }", "",
            '        [Description("Date of the application (d-mmm)")]', "        public string Date { get; set; }", "",
            '        [Description("Type of fertiliser to apply? ")] ',
            "        public Fertiliser.Types FertiliserType { get; set; }", "",
            '        [Description("Amount of fertiliser to be applied (kg/ha)")]',
            "        public double Amount { get; set; }", "",
            '        [EventSubscribe("DoManagement")]', "        private void OnDoManagement(object sender, EventArgs e)",
            "        {", "            if (Crop.IsAlive && Amount > 0 && DateUtilities.DatesEqual(Date, Clock.Today))",
            "                Fertiliser.Apply(Amount: Amount, Type: FertiliserType);", "        }", "    }", "}"]
    pos = zone["Children"].index(fert) + 1 if fert else len(zone["Children"])
    zone["Children"].insert(pos, _node("Models.Manager", name, CodeArray=code,
                                       Parameters=[dict(Key="Crop", Value=crop), dict(Key="Date", Value=date),
                                                   dict(Key="FertiliserType", Value="NO3N"),
                                                   dict(Key="Amount", Value=f"{float(amount):g}")]))

def add_indicators(sim: dict, crop: str = "Wheat") -> None:
    """Daily report 'Indicators' and its functions, from Yuval Sadeh's France wheat file: fAPAR (k of the cultivar),
    NDVI proxy (soil NDVI from the top layer's wetness, 0.05 dry / 0.20 wet, green crop 0.85, k 0.45), ET terms,
    PAW, root-zone FASW, degree-days (base 0 C). Constants replace his Spectral model (newer APSIM only)."""
    zone = _zone_of(sim, lambda c: c.get("$type", "").startswith("Models.Report"))
    if zone is None or any(c.get("Name") == "Indicators" for c in zone["Children"]):
        return
    ref = lambda n, v: _node("Models.Functions.VariableReference", n, VariableName=v)
    const = lambda n, v: _node("Models.Functions.Constant", n, FixedValue=v, Units=None)
    expr = lambda n, e, ch: _node("Models.Functions.ExpressionFunction", n, ch, Expression=e, Units=None)
    zone["Children"] += [
        expr("DailyGDD", "max(0, ((Tmax + Tmin)/2) - Tbase)",
             [ref("Tmax", "[Weather].MaxT"), ref("Tmin", "[Weather].MinT"), const("Tbase", 0.0)]),
        expr("FAPAR", "1 - exp(-k * LAI)",
             [ref("LAI", f"[{crop}].Leaf.LAI"), ref("k", f"[{crop}].Leaf.ExtinctionCoeff.VegetativePhase.FixedValue")]),
        expr("SurfaceRWC_proxy", "(SW - AirDry) / (DUL - AirDry)",
             [ref("SW", "[Soil].SoilWater.SW[1]"), ref("AirDry", "[Soil].Physical.AirDry[1]"),
              ref("DUL", "[Soil].Physical.DUL[1]")]),
        expr("SoilNDVI_proxy", "DrySoilNDVI + (WetSoilNDVI - DrySoilNDVI) * RWC",
             [const("DrySoilNDVI", 0.05), const("WetSoilNDVI", 0.2), ref("RWC", "[SurfaceRWC_proxy].Value()")]),
        expr("NDVI_proxy", "SoilNDVI + (GreenCropNDVI - SoilNDVI) * (1 - exp(-K * LAI)) ^ (1 - SoilNDVI)",
             [ref("SoilNDVI", "[SoilNDVI_proxy].Value()"), const("GreenCropNDVI", 0.85),
              ref("LAI", f"[{crop}].Leaf.LAI"), const("K", 0.45)]),
        _node("Models.Report", "Indicators", VariableNames=[
            "[Clock].Today", "[Clock].Today.DayOfYear", f"[{crop}].Phenology.CurrentStageName",
            f"[{crop}].Phenology.Zadok.Stage as Zadok", f"[{crop}].Leaf.LAI as LAI", f"[{crop}].AboveGround.Wt as Biomass",
            f"[{crop}].Grain.Total.Wt*10 as Yield", "[DailyGDD].Value() as GDD_daily",
            "sum of [DailyGDD].Value() from [Clock].StartOfSimulation to [Clock].Today as CumulativeGDD",
            "[FAPAR].Value() as fAPAR", "[NDVI_proxy].Value() as NDVI_proxy",
            f"[{crop}].Leaf.Transpiration as Transpiration", "[Soil].SoilWater.Es as SoilEvaporation",
            "[Soil].SoilWater.Eo as PotentialET", "sum([Soil].SoilWater.PAWmm) as PAWmm",
            f"[{crop}].Root.FASW as RootZoneFASW"],
            EventNames=["[Clock].DoReport"], GroupByVariableName=None)]


def sowing_experiment(sim: dict, dates: dict) -> dict:
    """Wrap one Simulation in an APSIM Experiment with a SowingDate factor (one level per window) on the sowing
    manager, renamed SowingRule (the vercye structure, as in Yuval Sadeh's file). APSIM names the runs
    <experiment>SowingDate<level>. The experiment takes the simulation's name."""
    rule = next((m for m in _desc(sim, "Models.Manager")
                 if {"StartDate", "EndDate", "CultivarName"} <= {p["Key"] for p in m.get("Parameters", [])}), None)
    if rule is None:
        raise ValueError("no sowing manager (StartDate, EndDate, CultivarName) in the template: no SowingDate factor")
    rule["Name"] = "SowingRule"
    levels = [_node("Models.Factorial.CompositeFactor", lvl, Specifications=[
        f"[SowingRule].Script.StartDate = {a}", f"[SowingRule].Script.EndDate = {b}"], Paths=None, Values=None)
        for lvl, (a, b) in dates.items()]
    factors = _node("Models.Factorial.Factors", "Factors",
                    [_node("Models.Factorial.Factor", "SowingDate", levels, Specification=None)])
    return _node("Models.Factorial.Experiment", sim["Name"], [factors, sim], DisabledSimNames=None)


def color_by_sowing(sim: dict) -> None:
    """Graph of the template inside a SowingDate experiment: one coloured line per sowing window. Without it APSIM
    joins the runs of every window into one zigzag line."""
    for g in _desc(sim, "Models.Graph"):
        for se in _desc(g, "Models.Series"):
            se.update(FactorToVaryColours="SowingDate", ShowInLegend=True, Marker=0, MarkerSize=0)


def sowing_summary(s) -> dict:
    """What Build soils will write for sowing (hover on the button): cultivar, sowing windows, period, and a
    warning when the period holds no harvest. 'auto' values are only known at build (climate of the .met)."""
    from . import weather
    cv = s.cultivar if s.cultivar != "auto" else "auto (from the climate at build: Winter Quick in a temperate north)"
    if s.management == "template":
        windows = {"template": "sowing of the .apsimx template"}
    elif s.sowing_dates:
        windows = {k: f"{a} to {b}" for k, (a, b) in s.sowing_dates.items()}
    elif s.sow_start != "auto" or s.sow_end != "auto":
        windows = {"": f"{s.sow_start} to {s.sow_end}"}
    else:
        wn = weather.CALENDAR["temperate"][0]
        windows = {"": f"auto (from the climate at build: {wn[0]} to {wn[1]} in a temperate north)"}
    start, end = weather.default_period(None, s.sim_start, s.sim_end)[1:]
    rows = [dict(file="this study", sowing=w.split(" to ")[0] + ".." + w.split(" to ")[-1], start=start, end=end)
            for w in windows.values() if " to " in w and not w.startswith("auto")]
    if not rows and s.management != "template":
        wn = weather.CALENDAR["temperate"][0]
        rows = [dict(file="this study", sowing=f"{wn[0]}..{wn[1]}", start=start, end=end)]
    return dict(cultivar=cv, windows=windows, start=start, end=end, population=s.population,
                warnings=[w.replace("this study: ", "") for w in harvest_warnings(rows)])


def harvest_warnings(legend: list[dict]) -> list[str]:
    """Simulation periods too short for one sowing-to-harvest season (e.g. 1 Jan to 31 Dec with autumn sowing:
    the wheat is sown in October and the clock stops before harvest, so the run has no yield)."""
    import datetime as dt
    mon = {m: i + 1 for i, m in enumerate(["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct",
                                           "nov", "dec"])}
    out, seen = [], set()
    for r in legend:
        key = (r["file"], r["sowing"], r["start"], r["end"])
        if key in seen or ".." not in str(r["sowing"]):
            continue
        seen.add(key)
        try:
            d, m = str(r["sowing"]).split("..")[0].split("-")
            a, b = dt.date.fromisoformat(r["start"]), dt.date.fromisoformat(r["end"])
            sow = dt.date(a.year, mon[m.lower()[:3]], int(d))
        except (ValueError, KeyError, IndexError):
            continue
        if sow < a:
            sow = sow.replace(year=sow.year + 1)
        need = 270 if sow.month >= 8 or sow.month <= 1 else 150      # autumn (winter) crop vs spring crop
        n = 0
        while sow + dt.timedelta(days=need) <= b:
            n, sow = n + 1, sow.replace(year=sow.year + 1)
        if n == 0:
            out.append(f"{r['file']}: {r['start']} to {r['end']} holds no full season for sowing {r['sowing']} "
                       f"(sown {sow.isoformat()}, harvest about {need // 30} months later): no yield. Lengthen "
                       f"the simulation period (step 5, Start / End).")
    return out


def run_names(name: str, dates: dict | None) -> list[tuple[str, str]]:
    """(APSIM simulation name, sowing level) of one simulation or experiment."""
    return [(f"{name}SowingDate{lvl}", lvl) for lvl in dates] if dates else [(name, "")]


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
            if mg and (getattr(s, "n_z31", 0) or getattr(s, "n_z39", 0) or getattr(s, "n_z40", 0)):
                add_zadok_n(sim, {31: s.n_z31, 39: getattr(s, "n_z39", 0), 40: s.n_z40}, s.crop)
            if mg and getattr(s, "n_tillering", 0):
                add_dated_n(sim, "FertiliseTillering", getattr(s, "tillering_date", "15-feb"), s.n_tillering, s.crop)
            if getattr(s, "indicators_report", False):
                add_indicators(sim, s.crop)
            dates = getattr(s, "sowing_dates", None) if mg else None
            if dates:
                color_by_sowing(sim)
            node = sowing_experiment(sim, dates) if dates else sim
            rest.insert(pos + k, node)
            for run, lvl in run_names(sim["Name"], dates):
                legend.append(dict(file=f"{rs}.apsimx", simulation=run, region=region, soil_id=r.soil_id,
                                   soil_class=r.soil_class, weight=round(float(r.weight), 4),
                                   weight_used=round(float(r.weight / g.weight.sum()), 4),
                                   PAW_mm=round(float(r.PAW_mm_profile), 1), weather=info.get("met") or "template",
                                   start=info["start"], end=info["end"],
                                   sowing=(f"{dates[lvl][0]}..{dates[lvl][1]}" if lvl else
                                           f"{mg['StartDate']}..{mg['EndDate']}" if mg else "template"),
                                   sowing_level=lvl,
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
    tail = r.Name.str.split("__").str[-1].str.extract(r"^(.*?)(?:SowingDate(.+))?$")
    r["soil_id"], r["sowing_level"] = tail[0], tail[1].fillna("")    # experiments: <soil>SowingDate<level>
    r = r.merge(weights[["region", "soil_id", "weight"]], on="soil_id")
    r["year"] = r.date.dt.year
    r["t_ha"] = r[yield_col] / 1000
    out = []
    for (reg, y, lvl), g in r.groupby(["region", "year", "sowing_level"]):
        w = g.weight / g.weight.sum()
        out.append(dict(region=reg, harvest_year=y, yield_t_ha=round(float((g.t_ha * w).sum()), 2), n_soils=len(g),
                        **({"sowing_level": lvl} if lvl else {})))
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


# ------------------------------------------------------------------ inputs of a generated simulation (tab "APSIM inputs")
_SKIP = {"$type", "Name", "ResourceName", "Enabled", "ReadOnly", "Children", "Code", "CodeArray", "Script"}
_DEDUCED = {   # node.field -> how it is obtained from the data
    "Soil.Latitude": "crop-weighted centroid of the soil's 250 m pixels",
    "Soil.Longitude": "crop-weighted centroid of the soil's 250 m pixels",
    "Soil.SoilType": "USDA texture class 0-30 / 30-100 cm (SoilGrids)",
    "Soil.Region": "region or cluster of the study", "Soil.Site": "region or cluster of the study",
    "Soil.Country": "country of the PTF plan",
    "Physical.Thickness": "APSIM layers (SoilGrids depths or layers_mm)",
    "Physical.BD": "SoilGrids bdod, crop-weighted median",
    "Physical.LL15": "pedotransfer function of the region (PTF plan)",
    "Physical.DUL": "pedotransfer function of the region (PTF plan)",
    "Physical.SAT": "pedotransfer function of the region (PTF plan)",
    "Physical.KS": "pedotransfer function of the region (PTF plan)",
    "Physical.AirDry": "calculated: LL15 x AirDry factor (default)",
    "Physical.ParticleSizeClay": "SoilGrids clay", "Physical.ParticleSizeSand": "SoilGrids sand",
    "Physical.ParticleSizeSilt": "SoilGrids silt", "Physical.Rocks": "SoilGrids cfvo / 100",
    "SoilCrop.LL": "= LL15 of the PTF (crop_ll = ll15) or LL15 rising towards DUL below 40 cm (crop_ll = depth)",
    "SoilWater.SummerDate": "hemisphere of the soil", "SoilWater.WinterDate": "hemisphere of the soil",
    "SoilWater.Thickness": "APSIM layers", "Organic.Thickness": "APSIM layers", "Chemical.Thickness": "APSIM layers",
    "Water.Thickness": "APSIM layers", "Solute.Thickness": "APSIM layers",
    "Organic.Carbon": "SoilGrids soc / 10 (0-30 cm mixed if ploughed)",
    "Chemical.PH": "SoilGrids phh2o", "Chemical.CEC": "SoilGrids cec",
    "Water.InitialValues": "calculated: LL15 + InitialWater x (DUL - LL15)",
    "Water.InitialPAWmm": "calculated from the initial water",
    "Clock.Start": "simulation period (weather, sim_start)", "Clock.End": "simulation period (weather, sim_end)",
    "Weather.FileName": "NASA POWER daily weather at the region's crop-weighted centroid",
    "Manager.StartDate": "sowing window from the climate zone (coldest month, .met)",
    "Manager.EndDate": "sowing window from the climate zone (coldest month, .met)",
    "Manager.CultivarName": "cultivar from the climate zone",
}
_DEFAULT_BY_FIELD = {v[2].split(".")[0] + "." + v[2].split(".")[1]: k for k, v in DEFAULTS.items()}


def _short(v):
    if isinstance(v, list):
        vals = [round(x, 4) if isinstance(x, float) else x for x in v]
        return ", ".join(map(str, vals))
    return v


def simulation_inputs(apsimx: Path, sim_name: str, s) -> list[dict]:
    """Every input value of one Simulation of a generated .apsimx, grouped 'deduced' (from the data) or 'default'
    (a default of the soil builder, editable, or a fixed value of the template)."""
    doc = json.loads(Path(apsimx).read_text(encoding="utf-8-sig"))
    every = [c for c in _desc(doc, "Models.Core.Simulation")]          # also the base simulation of an experiment
    sim = next((c for c in every if c["Name"] == sim_name), None)
    if sim is None:                                  # a run of a SowingDate experiment: its level's window
        sim = next((c for c in every if sim_name.startswith(c["Name"] + "SowingDate")), None)
        if sim is not None:
            lvl = sim_name[len(sim["Name"] + "SowingDate"):]
            cf = next((c for c in _desc(doc, "Models.Factorial.CompositeFactor") if c["Name"] == lvl), None)
            spec = dict(x.split("=", 1) for x in (cf or {}).get("Specifications") or [] if "=" in x)
            sim = copy.deepcopy(sim)
            for m in _desc(sim, "Models.Manager"):
                for p in m.get("Parameters", []):
                    v = spec.get(f"[{m['Name']}].Script.{p['Key']} ")
                    if v is not None:
                        p["Value"] = v.strip()
    if sim is None:
        raise ValueError(f"simulation '{sim_name}' not in {Path(apsimx).name}")
    mg_by_param = {v[1]: k for k, v in MGMT_DEFAULTS.items()}
    rows = []

    def node_kind(n):
        t = n.get("$type", "").split(",")[0].split(".")[-1]
        if t == "WaterBalance":
            return "SoilWater"
        return t

    def walk(n, path):
        kind = node_kind(n)
        here = f"{path}/{n.get('Name')}" if path else n.get("Name")
        if kind == "Manager":
            for p in n.get("Parameters", []):
                key = f"Manager.{p['Key']}"
                zk = f"{n.get('Name')}.{p['Key']}"
                if zk in mg_by_param:                                    # Zadok-stage N managers
                    st = mg_by_param[zk]
                    rows.append(dict(group="default", node=here, parameter=p["Key"], value=p["Value"],
                                     unit=MGMT_DEFAULTS[st][0], setting=st, source=MGMT_DEFAULTS[st][2]))
                elif p["Key"] in mg_by_param:
                    rows.append(dict(group="default", node=here, parameter=p["Key"], value=p["Value"],
                                     unit=MGMT_DEFAULTS[mg_by_param[p["Key"]]][0], setting=mg_by_param[p["Key"]],
                                     source=MGMT_DEFAULTS[mg_by_param[p["Key"]]][2]))
                elif key in _DEDUCED and getattr(s, {"StartDate": "sow_start", "EndDate": "sow_end",
                                                    "CultivarName": "cultivar"}[p["Key"]], "auto") == "auto":
                    rows.append(dict(group="deduced", node=here, parameter=p["Key"], value=p["Value"], unit="",
                                     source=_DEDUCED[key]))
                else:
                    rows.append(dict(group="default", node=here, parameter=p["Key"], value=p["Value"], unit="",
                                     source="manager script of the template (or your setting)"))
        elif kind not in ("Report", "Simulation", "Folder", "Summary", "DataStore", "Graph", "Series"):
            for k, v in n.items():
                if k in _SKIP or k.endswith("Metadata") or k.endswith("Units") or v is None or v == "NaN":
                    continue
                key0 = f"{kind}.{k}"
                if isinstance(v, (dict, bool)) or (isinstance(v, str) and key0 not in _DEDUCED) or v == "" \
                        or k in ("RecordNumber", "YearOfSampling", "ApsoilNumber"):
                    continue                     # descriptive text: not a model input
                key = f"{'Solute' if kind == 'Solute' and k == 'Thickness' else kind}.{k}"
                dkey = DEFAULTS.get(n.get("Name")) and n.get("Name") if kind == "Solute" and k == "InitialValues" \
                    else _DEFAULT_BY_FIELD.get(key)
                if key in _DEDUCED and not (kind == "Solute" and k == "InitialValues"):
                    rows.append(dict(group="deduced", node=here, parameter=k, value=_short(v), unit="",
                                     source=_DEDUCED[key]))
                elif dkey:
                    rows.append(dict(group="default", node=here, parameter=k, value=_short(v),
                                     unit=DEFAULTS[dkey][1], setting=f"apsim_defaults.{dkey}",
                                     source=DEFAULTS[dkey][3]))
                elif isinstance(v, (int, float, str, list)) and kind != "Simulation":
                    rows.append(dict(group="default", node=here, parameter=k, value=_short(v), unit="",
                                     source="fixed by the APSIM template"))
        for c in n.get("Children", []):
            walk(c, here)

    for c in sim.get("Children", []):
        walk(c, "")
    return rows
