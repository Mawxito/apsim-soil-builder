"""Presets: named sets of model settings, chosen in one click (sidebar step 5 or Defaults tab, CLI
--set preset=<id>), and the catalogue of every setting shown and edited in the Defaults tab.

A preset holds the model settings of a study: PTF (steps 05-06), APSIM layers (08), the ready-to-run
simulations and their management (10), the crop and the soil defaults of apsim.DEFAULTS. Applying one first
puts all these back to the soil builder's defaults, then sets the preset's values; the area, the crop mask,
the soil clusters and the Sentinel-2 options are not part of a preset. Every value stays editable afterwards.

Built-in presets are read-only. User presets (Defaults tab: "Save as new", "Save", "Delete") are kept in
presets.json next to the studies (USER_PATH), so every study of that folder can use them.

auto (the default)
    No model setting changed; the soil constants that depend on the soil (SWCON, Salb, CN2Bare, DiffusConst /
    DiffusSlope, soil C:N) are computed for each soil from its SoilGrids texture, carbon and nitrogen
    (soil_params = "auto", see soil_params.py).

none ("Fixed")
    soil_params = "fixed": one value of each soil constant for every soil (apsim.DEFAULTS, Defaults tab).

Every france_wheat* preset is for WINTER WHEAT (APSIM Wheat, sown in autumn): their labels start with
"Winter wheat, France" and the app shows the crop under the preset list. Auto and Fixed are for any crop.

france_wheat_yuval_west / _south / _center / _north / _east
    Winter wheat. One preset per soil of Yuval Sadeh's file (West = Brittany, South = Toulouse area, Center = Beauce,
    North = Hauts-de-France, East = Burgundy): his soil constants for that soil, fixed (SWCON by depth,
    DiffusConst / DiffusSlope, Salb, soil C:N, FInert, FOM, FBiom, and the U / Cona 6 / 2, CNCov 0 common to his
    soils), with the management of his plan that gave the best yield at that site (N 150 / 100 / 50 everywhere;
    cultivar, sowing window and density per site). For a study near one of his 5 sites.

france_wheat_yuval
    Winter wheat. From the France winter-wheat APSIM file made by Yuval Sadeh (NASA Harvest), France_Wheat_21_8_26.apsimx,
    sent by Rohan Sawahn in Dec. 2026. His file is a factorial plan (cultivar Dekan / Cesario / Accroc, N at
    sowing 50 / 100 / 150, at Z31 0 / 50 / 100, at Z40 0 / 50, sowing Early / Mid / Late, 180 / 300 plants/m2,
    5 SoilGrids soils West / South / Center / North / East). The preset keeps, for each factor, the level of
    his plan with the best yield over France: the whole plan (1 080 simulations) was run in APSIM 2025.11.7927
    on his 5 soils, each with its NASA POWER weather, 11 seasons 2014-15 to 2024-25 (best combination:
    8.3 t/ha mean, 7.7-9.2 t/ha by site):
      * cultivar Dekan (as good as Cesario on average, 8.28 vs 8.33 t/ha, but steadier: 10 % of the seasons
        below 6.4 t/ha vs 6.0; Accroc has the same parameters as Cesario in APSIM's Wheat.json);
      * N 150 kg N/ha at sowing, 100 at Z31 (1st node), 50 at Z40 (booting): the highest level of each, since
        yield still rose with every extra kg in his plan (50 + 100 + 50 gave 6.1 t/ha). 150 kg at sowing is not
        French practice (Nitrates directive, winter leaching): see the "france_wheat" preset;
      * Early sowing window only (1-oct .. 25-oct; Early > Mid > Late by 0.1-0.2 t/ha), still as a SowingDate
        factor on a manager named SowingRule, the structure vercye reads; sown on the window's first day;
      * 300 plants/m2 (vs 180: same yield, 8.28 vs 8.25 t/ha with Dekan, a little steadier);
      * wheat lower limit rising with depth: crop LL = LL15 + max(0, (mid-depth cm - 40) / 150) x (DUL - LL15),
        the rule found in all of Yuval Sadeh's soils (exact to 0.01), with his KL profile (0.06 down to 0.003
        at 2 m) and his 10 layers (4 x 150, 4 x 200, 2 x 300 mm = 0-2 m);
      * a daily 'Indicators' report: fAPAR, NDVI proxy (soil dry/wet + LAI), ET, soil evaporation, potential
        ET, PAW, root-zone FASW and growing degree-days, to compare with Sentinel-2;
      * the soil constants common to his 5 soils (U / Cona 6 summer, 2 winter; CNCov 0); the others follow each
        soil (soil_params "auto").
    Not taken: his single weather file for every region, soils starting at LL15 with no mineral N, and the end
    of the run on 30 July (the builder keeps one NASA POWER .met per region, a full profile, the whole period).

france_wheat
    Winter wheat. French winter-wheat practice, for any French region, not limited to Yuval Sadeh's plan: no N at sowing
    (Nitrates directive), three splits (end of winter / tillering, Z31 1st node, Z39 flag leaf), 250 plants/m2,
    sowing from early October to early November. The amounts were chosen by running 50 kg N/ha on 15-feb /
    1-mar / 15-mar x 80 / 100 / 120 at Z31 x 40 / 60 at Z39 x three windows on the same 5 soils and weathers:
      * 50 kg N/ha on 15 February: the end-of-winter split, given by date because APSIM Wheat has no Zadok 2x
        stages (a Zadok 25 trigger fires together with Z31). 15-feb gave the steadiest yields (10 % of seasons
        below 5.4 t/ha vs 5.0 on 1-mar, 4.6 on 15-mar);
      * 120 at Z31 and 60 at Z39, the best levels tested (total 230 kg N/ha): 7.0-7.2 t/ha mean, close to the
        French average (about 7 t/ha), and still a little N-responsive;
      * SowingDate factor Early 5-oct, Mid 20-oct, Late 5-nov (French sowing period, Late gave the best mean);
      * cultivar Dekan, the same soil options as Yuval Sadeh's preset (crop LL rising with depth, his KL and
        layers, Indicators report).
"""
from __future__ import annotations

import json
import re
from dataclasses import fields
from pathlib import Path

# A preset holds only values that differ from settings.Settings (capture() drops the others), e.g. france_wheat keeps
# the default 250 plants/m2 and tillering_date 15-feb.
# depth profiles of apsim.DEFAULTS are given at apsim.EX_MID (7.5, 22.5, 45, 75, 105, 135, 165 cm):
# Yuval Sadeh's KL (0.06, 0.06, 0.06, 0.055, 0.048, 0.04, 0.032, 0.024, 0.014, 0.003 at 7.5..185 cm),
# read at those depths
_YUVAL_KL = [0.06, 0.06, 0.058, 0.046, 0.034, 0.022, 0.012]
_YUVAL_LAYERS = [[0, 150], [150, 300], [300, 450], [450, 600], [600, 800], [800, 1000], [1000, 1200],
                 [1200, 1400], [1400, 1700], [1700, 2000]]

# Yuval Sadeh's soil constants of his 5 SoilGrids soils (France_Wheat_21_8_26.apsimx), read at apsim.EX_MID
# (7.5..165 cm) from his 10 layers; U / Cona, CNCov and FBiom are the same for his 5 soils.
_YUVAL_COMMON = dict(SummerU=6.0, SummerCona=6.0, WinterU=2.0, WinterCona=2.0, CNCov=0.0)
_YUVAL_SOIL = {
    "West": {"SWCON": [0.368, 0.389, 0.403, 0.357, 0.351, 0.342, 0.301], "DiffusConst": 39.84, "DiffusSlope": 22.46, "Salb": 0.14, "SoilCNRatio": 16.0, "FInert": [0.287, 0.43, 0.718, 0.986, 0.99, 0.99, 0.99], "FOM": [24.3, 19.4, 13.8, 8.5, 5.4, 3.4, 2.0], "FBiom": [0.04, 0.031, 0.012, 0.01, 0.01, 0.01, 0.01]},
    "South": {"SWCON": [0.3, 0.313, 0.309, 0.263, 0.264, 0.244, 0.188], "DiffusConst": 48.63, "DiffusSlope": 33.04, "Salb": 0.12, "SoilCNRatio": 8.6, "FInert": [0.254, 0.411, 0.762, 0.99, 0.99, 0.99, 0.99], "FOM": [36.4, 29.1, 20.7, 12.7, 8.1, 5.1, 3.1], "FBiom": [0.04, 0.031, 0.012, 0.01, 0.01, 0.01, 0.01]},
    "Center": {"SWCON": [0.277, 0.288, 0.292, 0.262, 0.276, 0.263, 0.212], "DiffusConst": 27.0, "DiffusSlope": 25.83, "Salb": 0.12, "SoilCNRatio": 8.0, "FInert": [0.26, 0.432, 0.765, 0.99, 0.99, 0.99, 0.99], "FOM": [12.1, 9.7, 6.9, 4.2, 2.7, 1.7, 1.0], "FBiom": [0.04, 0.031, 0.012, 0.01, 0.01, 0.01, 0.01]},
    "North": {"SWCON": [0.358, 0.361, 0.359, 0.329, 0.336, 0.324, 0.284], "DiffusConst": 16.98, "DiffusSlope": 20.05, "Salb": 0.14, "SoilCNRatio": 8.0, "FInert": [0.166, 0.317, 0.674, 0.99, 0.99, 0.99, 0.99], "FOM": [12.1, 9.7, 6.9, 4.2, 2.7, 1.7, 1.0], "FBiom": [0.04, 0.031, 0.012, 0.01, 0.01, 0.01, 0.01]},
    "East": {"SWCON": [0.394, 0.424, 0.43, 0.376, 0.367, 0.357, 0.308], "DiffusConst": 60.92, "DiffusSlope": 28.7, "Salb": 0.13, "SoilCNRatio": 8.3, "FInert": [0.216, 0.422, 0.822, 0.99, 0.99, 0.99, 0.99], "FOM": [24.3, 19.4, 13.8, 8.5, 5.4, 3.4, 2.0], "FBiom": [0.04, 0.031, 0.012, 0.01, 0.01, 0.01, 0.01]},
}
# best management of his plan at each site (2014-15..2024-25 NASA POWER weather; N 150/100/50 everywhere)
_YUVAL_BEST = {
    "West": ("Cesario", "Early", 300.0, "Ouest, Brittany 48.1 N 3.4 W"),
    "North": ("Cesario", "Early", 300.0, "Nord, Hauts-de-France 50.1 N 2.9 E"),
    "Center": ("Cesario", "Early", 180.0, "Centre, Beauce 48.1 N 1.9 E"),
    "East": ("Dekan", "Late", 180.0, "Est, Burgundy 46.6 N 5.1 E"),
    "South": ("Dekan", "Mid", 180.0, "Sud, Toulouse area 43.6 N 1.9 E"),
}
# crop a built-in preset is made for, shown in its label and under the preset list (user presets: none)
WINTER_WHEAT = "Winter wheat (APSIM Wheat, sown in autumn)"
_WINDOWS = {"Early": ["1-oct", "25-oct"], "Mid": ["20-oct", "15-nov"], "Late": ["10-nov", "1-dec"]}


def _yuval_zone(zone: str) -> dict:
    cv, win, pop, where = _YUVAL_BEST[zone]
    return dict(label=f"Winter wheat, France: Yuval Sadeh {zone} ({where.split(',')[0]})", crop=WINTER_WHEAT,
                values=dict(cultivar=cv, population=pop, n_at_sowing=150.0, n_z31=100.0, n_z40=50.0,
                            sowing_dates={win: _WINDOWS[win]}, soil_params="fixed",
                            crop_ll="depth", indicators_report=True, layers_mm=_YUVAL_LAYERS),
                defaults=dict(KL=_YUVAL_KL, **_YUVAL_COMMON, **_YUVAL_SOIL[zone]))


BUILTIN = {
    "auto": dict(label="Auto (any crop; soil values follow each soil)", crop="", values={}, defaults={}),
    "none": dict(label="Fixed (any crop; same soil values for every soil)", crop="", values=dict(soil_params="fixed"),
                 defaults={}),
    "france_wheat_yuval": dict(
        label="Winter wheat, France: Yuval Sadeh (NASA Harvest)", crop=WINTER_WHEAT,
        values=dict(cultivar="Dekan", population=300.0, n_at_sowing=150.0, n_z31=100.0, n_z40=50.0,
                    sowing_dates={"Early": ["1-oct", "25-oct"]},
                    crop_ll="depth", indicators_report=True, layers_mm=_YUVAL_LAYERS),
        defaults=dict(KL=_YUVAL_KL, **_YUVAL_COMMON)),
    **{f"france_wheat_yuval_{z.lower()}": _yuval_zone(z) for z in ("West", "South", "Center", "North", "East")},
    "france_wheat": dict(
        label="Winter wheat, France: French practice (3 N splits)", crop=WINTER_WHEAT,
        values=dict(cultivar="Dekan", n_at_sowing=0.0, n_tillering=50.0, n_z31=120.0, n_z39=60.0,
                    sowing_dates={"Early": ["5-oct", "20-oct"], "Mid": ["20-oct", "5-nov"],
                                  "Late": ["5-nov", "25-nov"]},
                    crop_ll="depth", indicators_report=True, layers_mm=_YUVAL_LAYERS),
        defaults=dict(KL=_YUVAL_KL)),
}

USER_PATH: Path | None = None   # set by the web app / CLI: <studies folder>/presets.json

# settings.py sections whose settings belong to a preset, and single settings that do
SECTIONS_IN_PRESET = ("05-06 PTF", "08 APSIM layers", "09 APSIM", "10 ready-to-run simulations")
EXTRA_IN_PRESET = {"crop", "extra_crops", "lai_daily_report"}
# never shown in the Defaults tab: identity of the study, its area, or edited elsewhere
# mask_fallback: set by the "Generate crop mask" button (France: RPG parcels, so the fallback is never used
# unless the RPG service fails); shown in the Defaults tab it read as if WorldCover replaced the RPG
HIDDEN = {"name", "country", "continent", "region_column", "mask_column", "mask_codes", "mask_fallback", "preset",
          "apsim_defaults", "apsim_version_note"}


# help of the settings that have no comment in settings.py
HELP = {
    "top_n": "number of soils kept when selection = top_n", "props": "SoilGrids properties downloaded",
    "margin_km": "margin around the area for the SoilGrids download (km)",
    "kmeans_k": "number of classes when classifier = kmeans",
    "min_cover": "keep main soils until they cover this share of the crop area",
    "max_soils": "at most this many main soils per region", "min_share": "drop a soil below this share of the crop",
    "ptf_ensemble_min": "minimum number of PTFs in the ensemble", "dul_kpa": "suction of DUL (kPa): 33 or 10",
    "oc_to_om": "organic carbon -> organic matter factor",
    "detect_difficult": "detect difficult soils (ferralitic, vertic, volcanic...) and use their PTF rules",
    "lai_end": "\"auto\" = the simulation period of each region",
    "sow_min_rain": "-1 = sown on sow_start every year (fixed date)",
}


# ------------------------------------------------------------------ catalogue of the settings (from settings.py)
def catalogue() -> list[dict]:
    """Every editable setting with its section, type, default and help text, read from settings.py comments."""
    from . import settings as S
    src = Path(S.__file__).read_text(encoding="utf-8").splitlines()
    sec, last, info = "", None, {}
    for line in src:
        m = re.match(r"\s*# -{10,}\s*(.+)$", line)
        if m:
            sec, last = m.group(1).strip(), None
            continue
        m = re.match(r"    (\w+): [^=]+=[^#]*(?:#\s*(.*))?$", line)
        if m:
            last = m.group(1)
            info[last] = dict(section=sec, help=(m.group(2) or "").strip())
            continue
        m = re.match(r"\s{20,}#\s*(.*)$", line)
        if m and last:
            info[last]["help"] = (info[last]["help"] + " " + m.group(1).strip()).strip()
    base = S.Settings()
    out = []
    for f in fields(S.Settings):
        if f.name in HIDDEN or f.name not in info:
            continue
        sec = info[f.name]["section"]
        out.append(dict(key=f.name, section=sec, type=str(f.type), default=getattr(base, f.name),
                        help=info[f.name]["help"],
                        in_preset=sec in SECTIONS_IN_PRESET or f.name in EXTRA_IN_PRESET))
    return out


def preset_keys() -> list[str]:
    return [c["key"] for c in catalogue() if c["in_preset"]]


def parse_value(key: str, v):
    """A value typed in the Defaults tab (text) -> the setting's type. Lists, dicts and null are JSON."""
    from . import settings as S
    t = next(str(f.type) for f in fields(S.Settings) if f.name == key)
    if not isinstance(v, str):
        return v
    s = v.strip()
    if t == "str":
        return s
    if t == "bool":
        if s.lower() not in ("true", "false", "1", "0", "yes", "no"):
            raise ValueError(f"{key}: true or false")
        return s.lower() in ("true", "1", "yes")
    if t in ("int", "float"):
        try:
            return int(s) if t == "int" else float(s)
        except ValueError:
            raise ValueError(f"{key}: a number is expected") from None
    if t.startswith("list[str]") and not s.startswith("["):
        return [x.strip() for x in s.split(",") if x.strip()]
    try:
        return json.loads(s) if s else None
    except json.JSONDecodeError:
        raise ValueError(f"{key}: JSON expected, e.g. {json.dumps(getattr(S.Settings(), key))}") from None


# ------------------------------------------------------------------ user presets
def _user() -> dict:
    if USER_PATH and Path(USER_PATH).exists():
        try:
            return json.loads(Path(USER_PATH).read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return {}
    return {}


def _write_user(d: dict) -> None:
    if USER_PATH is None:
        raise ValueError("no folder for user presets")
    Path(USER_PATH).write_text(json.dumps(d, indent=2), encoding="utf-8")


def all_presets() -> dict:
    return {**BUILTIN, **{k: dict(v, user=True) for k, v in _user().items()}}


def get(pid: str) -> dict:
    p = all_presets().get(pid)
    if p is None:
        raise KeyError(f"unknown preset '{pid}' (choose {', '.join(all_presets())})")
    return p


def slug(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_") or "preset"


def capture(s) -> dict:
    """The preset made of settings s: its model settings that differ from the defaults, and its soil defaults."""
    from .settings import Settings
    base = Settings()
    return dict(values={k: getattr(s, k) for k in preset_keys() if getattr(s, k) != getattr(base, k)},
                defaults=dict(s.apsim_defaults or {}))


def save(s, name: str | None = None, pid: str | None = None) -> str:
    """Save settings s as a user preset: a new one named `name`, or over the user preset `pid`. Returns its id."""
    user = _user()
    if pid:
        if pid in BUILTIN:
            raise ValueError(f"'{BUILTIN[pid]['label']}' is a built-in preset: save as a new preset instead")
        if pid not in user:
            raise KeyError(f"unknown user preset '{pid}'")
        label = user[pid]["label"]
    else:
        label = (name or "").strip()
        if not label:
            raise ValueError("give the new preset a name")
        pid = slug(label)
        if pid in BUILTIN or pid in user:
            raise ValueError(f"a preset named '{label}' already exists: choose another name, or select it and Save")
    user[pid] = dict(label=label, **json.loads(json.dumps(capture(s))))
    _write_user(user)
    s.preset = pid
    return pid


def delete(pid: str) -> None:
    if pid in BUILTIN:
        raise ValueError("built-in presets cannot be deleted")
    user = _user()
    if pid not in user:
        raise KeyError(f"unknown user preset '{pid}'")
    del user[pid]
    _write_user(user)


def apply(s, pid: str) -> None:
    """Put the model settings of s back to the defaults, then set the preset's values (in place)."""
    p = get(pid)
    from .settings import Settings
    base = Settings()
    for k in preset_keys():
        setattr(s, k, getattr(base, k))
    for k, v in p["values"].items():
        setattr(s, k, json.loads(json.dumps(v)))
    s.apsim_defaults = json.loads(json.dumps(p["defaults"]))
    s.preset = pid


def modified(s) -> bool:
    """True when the model settings of s are no longer those of its preset."""
    try:
        p = get(s.preset)
    except KeyError:
        return True
    cur = json.loads(json.dumps(capture(s)))
    return cur["values"] != p["values"] or cur["defaults"] != p["defaults"]


def table() -> list[dict]:
    return [dict(id=k, label=v["label"], crop=v.get("crop", ""), user=bool(v.get("user")), values=v["values"],
                 defaults=v["defaults"])
            for k, v in all_presets().items()]
