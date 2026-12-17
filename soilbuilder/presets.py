"""Presets: named sets of settings chosen in one click (UI "Preset" list, CLI --set preset=<name>).

A preset only fills ordinary settings, so every value it sets stays visible and editable afterwards
(sidebar, Defaults tab, study.json). Choosing "none" puts the fields a preset touches back to the defaults.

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

# depth profiles of apsim.DEFAULTS are given at apsim.EX_MID (7.5, 22.5, 45, 75, 105, 135, 165 cm):
# Yuval Sadeh's KL (0.06, 0.06, 0.06, 0.055, 0.048, 0.04, 0.032, 0.024, 0.014, 0.003 at 7.5..185 cm),
# read at those depths
_YUVAL_KL = [0.06, 0.06, 0.058, 0.046, 0.034, 0.022, 0.012]
_YUVAL_LAYERS = [[0, 150], [150, 300], [300, 450], [450, 600], [600, 800], [800, 1000], [1000, 1200],
                 [1200, 1400], [1400, 1700], [1700, 2000]]

PRESETS = {
    "none": dict(label="None (soil builder defaults)", values={}, defaults={}),
    "france_wheat_yuval": dict(
        label="France wheat (Yuval Sadeh, NASA Harvest)",
        values=dict(cultivar="Dekan", n_at_sowing=50.0, n_z31=100.0, n_z40=50.0,
                    sowing_dates={"Early": ["1-oct", "25-oct"], "Mid": ["20-oct", "15-nov"],
                                  "Late": ["10-nov", "1-dec"]},
                    crop_ll="depth", indicators_report=True, layers_mm=_YUVAL_LAYERS),
        defaults=dict(KL=_YUVAL_KL)),
}


# settings a preset sets that are not in apsim.DEFAULTS / MGMT_DEFAULTS: shown in the Defaults tab, section "Preset"
FIELDS = {   # setting -> (unit, APSIM node.field, what it is)
    "cultivar": ("", "SowingRule.CultivarName", "cultivar ('auto' = from the climate zone)"),
    "sowing_dates": ("{level: [start, end]}", "Factor SowingDate", "SowingDate factor levels, sown on the start "
                     "date ({} = one window, no experiment)"),
    "crop_ll": ("ll15 | depth", "SoilCrop.LL", "crop lower limit: = LL15, or rising towards DUL below 40 cm"),
    "layers_mm": ("[[top, bottom], ...] mm", "Physical.Thickness", "APSIM layers (null = the 6 SoilGrids layers)"),
    "indicators_report": ("true | false", "Report Indicators", "daily fAPAR, NDVI proxy, ET, PAW, degree-days"),
}


def fields_touched() -> set[str]:
    return {k for p in PRESETS.values() for k in p["values"]}


def apply(s, name: str) -> None:
    """Set the preset's values on settings s (in place). 'none' restores every field a preset touches."""
    if name not in PRESETS:
        raise KeyError(f"unknown preset '{name}' (choose {', '.join(PRESETS)})")
    from .settings import Settings
    base = Settings()
    for k in fields_touched():
        setattr(s, k, getattr(base, k))
    keys = {k for p in PRESETS.values() for k in p["defaults"]}
    s.apsim_defaults = {k: v for k, v in (s.apsim_defaults or {}).items() if k not in keys}
    p = PRESETS[name]
    for k, v in p["values"].items():
        setattr(s, k, v)
    s.apsim_defaults.update(p["defaults"])
    s.preset = name


def table() -> list[dict]:
    return [dict(id=k, label=v["label"], values=v["values"], defaults=v["defaults"]) for k, v in PRESETS.items()]
