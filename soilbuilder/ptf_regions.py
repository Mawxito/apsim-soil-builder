"""Steps 05 - which PTF for which place: workbook ranking, location -> PTF region, difficult soils.

The ranking is read from the workbook "PTF par région APSIM SoilGrids" (sheet "Classement détaillé",
cached formula values), so re-weighting the criteria in Excel and saving changes the choice here.
The "À éviter" rules of the sheet "Synthèse par région" and the three soil families of "Sols difficiles"
are encoded below (they are prose in the workbook).
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

import numpy as np

from . import ptfs

DATA = Path(__file__).resolve().parent / "data"
WORKBOOK = DATA / "ptf_by_region.xlsx"

NA, EU, SAT, SAM = "Amérique du Nord", "Europe", "Amérique du Sud tropicale", "Amérique du Sud tempérée"
AFD, AFH, MENA = "Afrique subsaharienne sèche", "Afrique subsaharienne humide", "Afrique du Nord / Moyen-Orient"
SA, EA, OC = "Asie du Sud", "Asie de l'Est et du Sud-Est", "Océanie"
REGIONS = [NA, EU, SAT, SAM, AFD, AFH, MENA, SA, EA, OC]

# --------------------------------------------------------------------- "À éviter" (Synthèse par région)
AVOID: dict[str, dict[str, str]] = {
    NA: {},
    EU: {"hypres_1999": "HYPRES to avoid in Central and Eastern Europe"},
    SAT: {},
    SAM: {},
    AFD: {},
    AFH: {},
    MENA: {},
    SA: {},
    EA: {},
    OC: {},
}
CENTRAL_EAST_EU = {"POL", "CZE", "SVK", "HUN", "ROU", "BGR", "UKR", "BLR", "MDA", "RUS", "LTU", "LVA", "EST",
                   "SVN", "HRV", "SRB", "BIH", "MNE", "MKD", "ALB", "AUT", "CHE", "DEU", "XKX", "KOS"}
# Workbook: sub-Saharan Africa split dry / humid. Default list (editable in the UI / study.json).
AFRICA_HUMID = {"CMR", "CAF", "COG", "COD", "GAB", "GNQ", "LBR", "SLE", "GIN", "CIV", "GHA", "TGO", "BEN",
                "NGA", "UGA", "RWA", "BDI", "MDG", "GNB", "AGO", "ZMB", "MWI", "TZA", "MOZ", "SSD", "STP"}
NORTH_AFRICA_ME = {"DZA", "EGY", "LBY", "MAR", "TUN", "ESH", "SDN", "IRN", "AFG", "TUR"}


@dataclass
class Ranked:
    region: str
    rank: str            # "1er choix" | "Alternative"
    name: str
    score: float | None
    remark: str
    ptf_id: str | None

    @property
    def executable(self) -> bool:
        return self.ptf_id is not None and ptfs.CATALOGUE[self.ptf_id].executable


@lru_cache(maxsize=4)
def load_ranking(path: str | None = None) -> dict[str, list[Ranked]]:
    import openpyxl
    wb = openpyxl.load_workbook(path or WORKBOOK, data_only=True, read_only=True)
    ws = wb["Classement détaillé"]
    out: dict[str, list[Ranked]] = {r: [] for r in REGIONS}
    for row in ws.iter_rows(min_row=5, values_only=True):
        region, rank, name = row[0], row[1], row[2]
        if region not in out or not name:
            continue
        score = row[9] if isinstance(row[9], (int, float)) else None
        out[region].append(Ranked(region, rank, name, score, row[11] or "", ptfs.BY_NAME.get(name)))
    for r in out:   # 1er choix first, then by score (ties: workbook order)
        out[r].sort(key=lambda x: (x.rank != "1er choix", -(x.score or 0)))
    return out


# --------------------------------------------------------------------- location -> PTF region
@lru_cache(maxsize=1)
def _countries():
    import geopandas as gpd
    g = gpd.read_file(DATA / "countries_110m.geojson")
    return g[g.CONTINENT != "Antarctica"].reset_index(drop=True)


@dataclass
class Place:
    lat: float
    lon: float
    country: str | None
    iso3: str | None
    continent: str | None
    subregion: str | None
    ptf_region: str | None
    note: str = ""


def locate(lat: float, lon: float, africa_humid: set[str] | None = None) -> Place:
    from shapely.geometry import Point
    g = _countries()
    pt = Point(lon, lat)
    hit = g[g.contains(pt)]
    note = ""
    if hit.empty:                                    # coast / small island: nearest country within ~2 deg
        d = g.distance(pt)
        i = int(d.idxmin())
        if d[i] > 2:
            return Place(lat, lon, None, None, None, None, None, "outside every country (sea?)")
        hit, note = g.loc[[i]], "nearest country (point on the coast or a small island)"
    c = hit.iloc[0]
    iso = c.ISO_A3 if c.ISO_A3 not in (None, "-99") else c.ADM0_A3
    reg, n2 = ptf_region_of(iso, c.CONTINENT, c.SUBREGION, lat, africa_humid or AFRICA_HUMID)
    return Place(lat, lon, c.ADMIN, iso, c.CONTINENT, c.SUBREGION, reg, "; ".join(x for x in (note, n2) if x))


def ptf_region_of(iso3, continent, subregion, lat, africa_humid=AFRICA_HUMID) -> tuple[str, str]:
    if iso3 in NORTH_AFRICA_ME or subregion == "Western Asia":
        return MENA, ""
    if continent == "Europe":
        return EU, ""
    if subregion == "Northern America" or iso3 == "MEX":
        return NA, ""
    if subregion in ("Central America", "Caribbean"):
        return SAT, "not in the workbook: tropical South America used (closest pedoclimate)"
    if continent == "South America":
        return (SAT, "") if lat > -23.44 else (SAM, "")
    if continent == "Africa":
        return (AFH, "") if iso3 in africa_humid else (AFD, "")
    if subregion == "Southern Asia":
        return SA, ""
    if subregion == "Central Asia":
        return MENA, "not in the workbook: North Africa / Middle East used (dry pedoclimate)"
    if continent == "Asia":
        return EA, ""
    if continent == "Oceania":
        return OC, ""
    return NA, "no rule: North America (Saxton & Rawls default)"


# --------------------------------------------------------------------- difficult soils
@dataclass
class Difficult:
    organic: bool = False
    vertic: bool = False
    ferralitic: bool = False
    reasons: list[str] = field(default_factory=list)

    @property
    def any(self) -> bool:
        return self.organic or self.vertic or self.ferralitic

    @property
    def label(self) -> str:
        return ", ".join(n for n, f in (("organic", self.organic), ("vertic", self.vertic),
                                        ("ferralitic", self.ferralitic)) if f) or "none"


def detect_difficult(clay, oc, cec, top_cm) -> Difficult:
    """Workbook "Sols difficiles" detection rules (marked 'à tester' there):
    organic   OC > 4.6 % (OM > 8 %) in the 0-30 cm layers
    vertic    clay > 50 % and CEC/clay high (> 50 cmol/kg clay), 30-100 cm
    ferralitic CEC/clay <= 16 cmol(+)/kg clay, 30-100 cm (B horizon, little OM)"""
    clay, oc, top = np.asarray(clay, float), np.asarray(oc, float), np.asarray(top_cm, float)
    d = Difficult()
    top30, sub = top < 30, (top >= 30) & (top < 100)
    if np.nanmax(oc[top30]) > 4.6:
        d.organic = True
        d.reasons.append(f"OC {np.nanmax(oc[top30]):.1f} % > 4.6 % in 0-30 cm")
    if cec is not None and np.isfinite(np.asarray(cec, float)[sub]).any():
        cec = np.asarray(cec, float)
        cec_clay = np.nanmean(cec[sub]) / max(np.nanmean(clay[sub]) / 100, 1e-3)
        clay_sub = np.nanmean(clay[sub])
        if clay_sub > 50 and cec_clay > 50:
            d.vertic = True
            d.reasons.append(f"clay {clay_sub:.0f} % > 50 % and CEC/clay {cec_clay:.0f} > 50 cmol/kg clay")
        if cec_clay <= 16:
            d.ferralitic = True
            d.reasons.append(f"CEC/clay {cec_clay:.0f} <= 16 cmol/kg clay (low-activity clay)")
    return d


DIFFICULT_AVOID = {   # workbook "Sols difficiles", column "À éviter seule"
    "organic": {"saxton_rawls_2006", "rosetta3"},
    "vertic": {"saxton_rawls_2006", "rosetta3"},
    "ferralitic": {"saxton_rawls_2006", "rosetta3"},
}


# --------------------------------------------------------------------- the plan for one soil
@dataclass
class PTFPlan:
    region: str
    primary: str                       # PTF id, or "ensemble_median"
    ensemble: list[str]
    dul_kpa: float
    reasons: list[str]
    first_choice: str                  # workbook 1st choice (name), executable or not
    confidence: str = ""

    def to_dict(self):
        return dict(region=self.region, primary=self.primary, ensemble=self.ensemble, dul_kpa=self.dul_kpa,
                    reasons=self.reasons, first_choice=self.first_choice, confidence=self.confidence)


FILLERS = ["saxton_rawls_2006", "rosetta3", "soilgrids_wv", "hypres_1999", "cosby_1984", "gupta_larson_1979",
           "rawls_brakensiek_1985"]
CONFIDENCE = {NA: "medium to high", EU: "high / KS low", SAT: "medium", SAM: "low", AFD: "low to medium",
              AFH: "low", MENA: "low to medium", SA: "low", EA: "low", OC: "medium"}


def plan(region: str, iso3: str | None = None, difficult: Difficult | None = None, *, dul_kpa: float = 33.0,
         dul_kpa_ferralitic: float = 10.0, ensemble_min: int = 3, forced_primary: str = "auto",
         has_wv: bool = True, workbook: str | None = None) -> PTFPlan:
    ranking = load_ranking(workbook).get(region, [])
    reasons: list[str] = []
    avoid = dict(AVOID.get(region, {}))
    if region == EU and iso3 not in CENTRAL_EAST_EU:
        avoid.pop("hypres_1999", None)
    difficult = difficult or Difficult()
    for fam in ("organic", "vertic", "ferralitic"):
        if getattr(difficult, fam):
            for pid in DIFFICULT_AVOID[fam]:
                avoid.setdefault(pid, f"{fam} soil: not alone (workbook 'Sols difficiles')")
    ok = lambda pid: (pid and ptfs.CATALOGUE[pid].executable and (pid != "soilgrids_wv" or has_wv))
    first = ranking[0].name if ranking else "-"
    ranked_ids = [r.ptf_id for r in ranking]
    for r in ranking:
        if not ok(r.ptf_id):
            why = "not in the tool" if r.ptf_id is None else ptfs.CATALOGUE[r.ptf_id].note or "not installed"
            reasons.append(f"{r.rank} '{r.name}' skipped: {why}")
    # ensemble: workbook order first, then fillers, never an 'avoid' PTF as primary
    fillers = FILLERS
    if region == EU and "hypres_1999" not in avoid:      # European PTF, Alsace primary: keep it in the ensemble
        fillers = ["hypres_1999"] + [f for f in FILLERS if f != "hypres_1999"]
    ens = [p for p in dict.fromkeys(ranked_ids + fillers) if ok(p)]
    if difficult.organic and ok("hypres_1999"):
        ens.remove("hypres_1999"), ens.insert(0, "hypres_1999")
        reasons.append("organic soil: HYPRES first (has an organic class, workbook 'à vérifier')")
    primary_pool = [p for p in ens if p not in avoid]
    if forced_primary not in ("auto", None, ""):
        primary = forced_primary
        reasons.append(f"primary forced by the user: {primary}")
    elif difficult.any and not any(p in ranked_ids for p in primary_pool[:1]):
        primary = "ensemble_median"
        reasons.append(f"{difficult.label} soil and no suitable workbook PTF executable: ensemble median")
    elif primary_pool:
        primary = primary_pool[0]
        if ranking and primary != ranking[0].ptf_id:
            reasons.append(f"primary = '{ptfs.CATALOGUE[primary].name}' (first executable in the ranking)")
    else:
        primary = "ensemble_median"
        reasons.append("no executable PTF outside the 'avoid' list: ensemble median")
    for pid, why in avoid.items():
        if pid in ens:
            reasons.append(f"{ptfs.CATALOGUE[pid].name}: ensemble only ({why})")
    ens = ens[:max(ensemble_min, len([p for p in ens if p in ranked_ids]) + (1 if region == EU else 0))]
    if primary not in ens and primary != "ensemble_median":
        ens.insert(0, primary)
    if ok("soilgrids_wv") and "soilgrids_wv" not in ens:      # apsimx default: always kept as a reference member
        ens.append("soilgrids_wv")
    dk = dul_kpa
    if difficult.ferralitic:
        dk = dul_kpa_ferralitic
        reasons.append(f"ferralitic soil: DUL at {dk:g} kPa (workbook 'Sols difficiles', inference)")
    if len(ens) < ensemble_min:
        reasons.append(f"only {len(ens)} executable PTF(s) for the ensemble (< {ensemble_min})")
    return PTFPlan(region, primary, ens, dk, reasons, first, CONFIDENCE.get(region, ""))


def ranking_table(workbook: str | None = None) -> list[dict]:
    rows = []
    for reg, items in load_ranking(workbook).items():
        for r in items:
            rows.append(dict(region=reg, rank=r.rank, ptf=r.name, score=r.score, remark=r.remark,
                             ptf_id=r.ptf_id, executable=r.executable))
    return rows


if __name__ == "__main__":
    print(json.dumps(ranking_table(), indent=1, ensure_ascii=False)[:3000])
