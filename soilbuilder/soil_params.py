"""Soil parameters that depend on the soil ("auto" soil defaults, setting soil_params = "auto").

SoilGrids gives texture, carbon and nitrogen but not the APSIM water-balance and organic-matter constants. With
soil_params = "fixed" the soil builder uses one value for every soil (apsim.DEFAULTS, editable). With "auto"
(the default) these values follow each soil:

* SWCON (drainage fraction per day), by the USDA texture class of each layer: sandier layers drain faster;
* Salb (bare-soil albedo), CN2Bare (runoff curve number), DiffusConst / DiffusSlope (unsaturated flow), by the
  texture class of the top layer;
* SoilCNRatio by layer = SoilGrids soc / nitrogen (both g/kg), kept within 6-25; the fixed value (soil_cn_ratio,
  12) when the nitrogen layer is missing.

Class values follow the APSIM SoilWat guidance (APSIM documentation, APSoil practice; same values as the apsimx R
package texture table, Miguez): SWCON 0.25 (clay) to 0.75 (sand), albedo 0.12 (dark clay) to 0.19 (sand), curve
number 73 (68 for sands), DiffusConst/Slope 40/16 (clays), 88/35 (loams), 250/22 (sands).
A value set in the Defaults tab (apsim_defaults) always wins over the auto value.
"""
from __future__ import annotations

import math

import numpy as np

from .profiles import usda_class

#                       Salb  CN2Bare SWCON DiffusConst DiffusSlope
CLASS = {
    "clay":            (0.12, 73.0, 0.25, 40.0, 16.0),
    "silty clay":      (0.12, 73.0, 0.30, 40.0, 16.0),
    "sandy clay":      (0.13, 73.0, 0.30, 40.0, 16.0),
    "clay loam":       (0.13, 73.0, 0.40, 40.0, 16.0),
    "silty clay loam": (0.12, 73.0, 0.50, 40.0, 16.0),
    "sandy clay loam": (0.13, 73.0, 0.50, 88.0, 35.0),
    "loam":            (0.13, 73.0, 0.50, 88.0, 35.0),
    "silt loam":       (0.14, 73.0, 0.50, 88.0, 35.0),
    "sandy loam":      (0.13, 68.0, 0.60, 88.0, 35.0),
    "silt":            (0.13, 73.0, 0.50, 88.0, 35.0),
    "loamy sand":      (0.16, 68.0, 0.60, 250.0, 22.0),
    "sand":            (0.19, 68.0, 0.75, 250.0, 22.0),
}
KEYS = ("Salb", "CN2Bare", "SWCON", "DiffusConst", "DiffusSlope")
CN_MIN, CN_MAX = 6.0, 25.0


def _ok(v) -> bool:
    try:
        return v is not None and math.isfinite(float(v))
    except (TypeError, ValueError):
        return False


def classes(sand, silt, clay) -> list[str]:
    out = []
    for s, si, c in zip(sand, silt, clay):
        out.append(str(usda_class([s], [si], [c])[0]) if all(_ok(x) for x in (s, si, c)) else "loam")
    return out


def auto(sand, silt, clay, soc_gkg=None, n_gkg=None, cn_default: float = 12.0) -> dict:
    """Per-soil values. Inputs are per-layer lists (top layer first). Returns SWCON and SoilCNRatio by layer,
    Salb, CN2Bare, DiffusConst, DiffusSlope (from the top layer) and the texture classes used."""
    cl = classes(sand, silt, clay)
    top = CLASS.get(cl[0], CLASS["loam"])
    n = len(cl)
    soc = list(soc_gkg) if soc_gkg is not None else [None] * n
    nit = list(n_gkg) if n_gkg is not None else [None] * n
    cn = [round(min(CN_MAX, max(CN_MIN, float(c) / float(x))), 1) if _ok(c) and _ok(x) and float(x) > 0
          else float(cn_default) for c, x in zip(soc, nit)]
    return dict(Salb=top[0], CN2Bare=top[1], DiffusConst=top[3], DiffusSlope=top[4],
                SWCON=[CLASS.get(c, CLASS["loam"])[2] for c in cl], SoilCNRatio=cn, classes=cl,
                cn_from_soilgrids=any(_ok(x) for x in nit))


def as_profile(v, mid, xp, fp_log=False):
    """A default (number or profile at depths xp) at the layer mid-depths."""
    if isinstance(v, (list, tuple)):
        if fp_log:
            return [float(math.exp(x)) for x in np.interp(mid, xp, np.log(v))]
        return [float(x) for x in np.interp(mid, xp, v)]
    return [float(v)] * len(mid)
