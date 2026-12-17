"""Presets: named sets of model settings, chosen in one click (sidebar step 5 or Defaults tab, CLI
--set preset=<id>), and the catalogue of every setting shown and edited in the Defaults tab.

A preset holds the model settings of a study: PTF (steps 05-06), APSIM layers (08), the ready-to-run
simulations and their management (10), the crop and the soil defaults of apsim.DEFAULTS. Applying one first
puts all these back to the soil builder's defaults, then sets the preset's values; the area, the crop mask,
the soil clusters and the Sentinel-2 options are not part of a preset. Every value stays editable afterwards.

Built-in presets are read-only. User presets (Defaults tab: "Save as new", "Save", "Delete") are kept in
presets.json next to the studies (USER_PATH), so every study of that folder can use them.

france_wheat_yuval
    From the France winter-wheat APSIM file made by Yuval Sadeh (NASA Harvest), France_Wheat_21_8_26.apsimx,
    sent by Rohan Sawahn in Dec. 2026. Only the parts that improve on the soil builder's defaults are kept:
      * cultivar Dekan (APSIM Wheat cultivar from European trials; Accroc is the alternative, Cesario has the
        same parameters as Accroc in APSIM's Wheat.json);
      * N split by Zadok stage: 50 kg N/ha at sowing, 100 at Z31 (1st node), 50 at Z40 (booting), the middle
        levels of Yuval Sadeh's factorial, instead of 160 kg N/ha at sowing;
      * a SowingDate factor (Early / Mid / Late) on a manager named SowingRule, the structure vercye reads;
        sown on the window's first day (fixed date, as the builder's default rule);
      * wheat lower limit rising with depth: crop LL = LL15 + max(0, (mid-depth cm - 40) / 150) x (DUL - LL15),
        the rule found in all of Yuval Sadeh's soils (exact to 0.01), with his KL profile (0.06 down to 0.003
        at 2 m) and his 10 layers (4 x 150, 4 x 200, 2 x 300 mm = 0-2 m);
      * a daily 'Indicators' report: fAPAR, NDVI proxy (soil dry/wet + LAI), ET, soil evaporation, potential
        ET, PAW, root-zone FASW and growing degree-days, to compare with Sentinel-2.
    Not taken: his single weather file for every region, 120 plants/m2, soils starting at LL15 with no mineral
    N, and the end of the run on 30 July (the builder keeps one NASA POWER .met per region, 250 plants/m2,
    a full profile, and the whole weather period).
"""
from __future__ import annotations

import json
import re
from dataclasses import fields
from pathlib import Path

# depth profiles of apsim.DEFAULTS are given at apsim.EX_MID (7.5, 22.5, 45, 75, 105, 135, 165 cm):
# Yuval Sadeh's KL (0.06, 0.06, 0.06, 0.055, 0.048, 0.04, 0.032, 0.024, 0.014, 0.003 at 7.5..185 cm),
# read at those depths
_YUVAL_KL = [0.06, 0.06, 0.058, 0.046, 0.034, 0.022, 0.012]
_YUVAL_LAYERS = [[0, 150], [150, 300], [300, 450], [450, 600], [600, 800], [800, 1000], [1000, 1200],
                 [1200, 1400], [1400, 1700], [1700, 2000]]

BUILTIN = {
    "none": dict(label="None (soil builder defaults)", values={}, defaults={}),
    "france_wheat_yuval": dict(
        label="France wheat (Yuval Sadeh, NASA Harvest)",
        values=dict(cultivar="Dekan", n_at_sowing=50.0, n_z31=100.0, n_z40=50.0,
                    sowing_dates={"Early": ["1-oct", "25-oct"], "Mid": ["20-oct", "15-nov"],
                                  "Late": ["10-nov", "1-dec"]},
                    crop_ll="depth", indicators_report=True, layers_mm=_YUVAL_LAYERS),
        defaults=dict(KL=_YUVAL_KL)),
}

USER_PATH: Path | None = None   # set by the web app / CLI: <studies folder>/presets.json

# settings.py sections whose settings belong to a preset, and single settings that do
SECTIONS_IN_PRESET = ("05-06 PTF", "08 APSIM layers", "09 APSIM", "10 ready-to-run simulations")
EXTRA_IN_PRESET = {"crop", "extra_crops", "lai_daily_report"}
# never shown in the Defaults tab: identity of the study, its area, or edited elsewhere
HIDDEN = {"name", "country", "continent", "region_column", "mask_column", "mask_codes", "preset",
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
    return [dict(id=k, label=v["label"], user=bool(v.get("user")), values=v["values"], defaults=v["defaults"])
            for k, v in all_presets().items()]
