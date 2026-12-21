"""Settings of a soil study. Every default is visible here and can be overridden from the UI,
the CLI (``--set key=value``) or a ``study.json`` file.

Defaults come from the Alsace prototype (pipeline-alsace-2/config.py) unless stated otherwise.
"""
from __future__ import annotations

import json
from datetime import date
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path
from typing import Any

# SoilGrids 2.0 standard depth intervals (cm)
DEPTHS = ["0-5cm", "5-15cm", "15-30cm", "30-60cm", "60-100cm", "100-200cm"]
TOP_CM = [0, 5, 15, 30, 60, 100]
BOTTOM_CM = [5, 15, 30, 60, 100, 200]

# ISRIC SoilGrids FAQ: mapped integer -> conventional unit
FACTOR = {"clay": 10, "sand": 10, "silt": 10, "soc": 10, "bdod": 100, "cfvo": 10, "phh2o": 10,
          "cec": 10, "nitrogen": 100, "wv0010": 1000, "wv0033": 1000, "wv1500": 1000}
UNIT = {"clay": "%", "sand": "%", "silt": "%", "soc": "g/kg", "bdod": "g/cm3", "cfvo": "vol %",
        "phh2o": "pH", "cec": "cmol(+)/kg", "nitrogen": "g/kg", "wv0010": "m3/m3", "wv0033": "m3/m3",
        "wv1500": "m3/m3"}
CORE_PROPS = ["clay", "sand", "silt", "soc", "bdod"]          # required by every PTF
EXTRA_PROPS = ["cfvo", "phh2o", "cec", "nitrogen"]            # rocks, pH, difficult soils, soil C:N
WV_PROPS = ["wv0010", "wv0033", "wv1500"]                     # SoilGrids water-retention product


@dataclass
class Settings:
    # ----------------------------------------------------------------- 01 request
    name: str = "study"
    country: str = ""                       # ISO code (FR, DE...) or "" = from the regions' location
    continent: str = ""                     # only to centre the map when no country is chosen
    crop_type: str = "wheat"                # parcels.CROPS key: which fields make the crop mask
    rpg_year: str = "latest"                # France: RPG year ("latest" = most recent the API serves)
    crop: str = "Wheat"                     # APSIM crop name for the SoilCrop node(s)
    extra_crops: list[str] = field(default_factory=list)   # more SoilCrop nodes (same LL/KL/XF)
    region_column: str = "region"           # column of the regions file holding the region name
    selection: str = "cover"                # "cover" (>= min_cover of crop area), "top_n", "all"
    top_n: int = 5
    # ----------------------------------------------------------------- 02 SoilGrids
    props: list[str] = field(default_factory=lambda: CORE_PROPS + EXTRA_PROPS)
    use_wv_layers: bool = True              # also fetch SoilGrids wv0010/0033/1500 (ensemble member)
    resolution_m: int = 250                 # 250 = native; 500/1000 for very large areas (overviews)
    margin_km: float = 5.0
    point_search_m: float = 2000.0        # point mode: max move to the nearest soil pixel (0 = exact point only)
    source: str = "vrt"                     # "vrt" (COG, any area, fast) or "wcs" (Alsace method)
    # ----------------------------------------------------------------- 03 crop mask
    crop_mask_value: int = 1                # value meaning "crop" in a raster mask
    mask_column: str | None = None          # parcel mask (e.g. RPG): column holding the crop code ...
    mask_codes: list[str] = field(default_factory=list)   # ... and the codes to keep (RPG soft wheat: BTH, BTP)
    mask_fallback: str = "worldcover"       # if no mask given: "worldcereal:<product>" (outside France, set from
                                            # the crop), "worldcover" (ESA, cropland=40) or "none"
    min_crop_ha: float = 0.5                # ignore soil pixels with less crop than this (edge noise)
    area_tolerance: float = 0.02            # crop area 10 m vs soil grid must match within 2 %
    # ----------------------------------------------------------------- 04 main soils
    classifier: str = "texture"             # "texture" (USDA 0-30 x 30-100 cm) or "kmeans"
    kmeans_k: int = 6
    min_cover: float = 0.80
    max_soils: int = 5
    min_share: float = 0.05
    subregions: str = "none"                # "none" or "clusters": split each region into k-means sub-regions
    subregion_k: int = 4                    #   number of soil clusters
    subregion_scope: str = "zone"           #   "zone": k clusters over the whole mask (k colours on the map);
                                            #   "region": k clusters inside each region
    subregion_vars: str = "clay,sand"       #   soil % used for the clusters: clay, sand, silt, soc, bdod
    subregion_horizons: str = "0-30,30-100" #   over which depths
    subregion_min_share: float = 0.05       #   a cluster with less of the region's crop is merged
    # ----------------------------------------------------------------- 05-06 PTF
    ptf_region: str = "auto"                # "auto" (from location) or a region name of the workbook
    ptf_primary: str = "auto"               # "auto" (workbook ranking) or a PTF id
    ptf_ensemble_min: int = 3
    dul_kpa: float = 33.0
    dul_kpa_ferralitic: float = 10.0        # workbook "Sols difficiles": DUL at -10 kPa candidate
    oc_to_om: float = 1.724
    plough_mix_soc: bool = True             # 0-30 cm SOC = thickness-weighted mean (ploughed land)
    cf_correction: bool = False             # scale water contents by (1 - coarse fragments)
    detect_difficult: bool = True
    # ----------------------------------------------------------------- 08 APSIM layers
    layers_mm: list[list[float]] | None = None   # None = the 6 SoilGrids layers (0-2000 mm)
    # ----------------------------------------------------------------- 09 APSIM
    # ----------------------------------------------------------------- 11 observed LAI (Sentinel-2)
    lai_start: str = "auto"                 # "auto" = the simulation period of each region
    lai_end: str = "auto"
    lai_max_cloud: float = 60.0             # skip scenes whose cloud cover is above this (%)
    lai_min_valid: float = 0.5              # keep a date if >= this share of crop pixels is clear (SCL 4-5)
    lai_resolution: int = 20                # m (the vercye default model)
    lai_crop_adjust: bool = False           # vercye wheat/maize LAI correction
    lai_workers: int = 6                    # dates read in parallel
    lai_daily_report: bool = True           # daily 'DailyLAI' report in the ready-to-run .apsimx
    lai_at_build: bool = False              # fetch the Sentinel-2 LAI at the end of Build soils (a few minutes)
    # ----------------------------------------------------------------- 12 observed yields (tab Yield)
    observed_source: str = "auto"           # "auto" (France: Agreste SAA by département; EU: Eurostat NUTS 2;
                                            # elsewhere CY-Bench subnational, then FAOSTAT national), or one of
                                            # "agreste", "eurostat", "cybench", "faostat"
    # ----------------------------------------------------------------- 13 run APSIM (tab APSIM)
    apsim_exe: str = "auto"                 # "auto" = newest APSIM found (Windows C:\Program Files\APSIM*\bin\Models.exe,
                                            # Mac /Applications/APSIM*.app), or the full path of Models(.exe),
                                            # or "docker" (image apsiminitiative/apsimng:7927)
    # ----------------------------------------------------------------- 10 ready-to-run simulations
    simulations: bool = True                # also write <Region>.apsimx + .met, ready to open and Run in APSIM
    weather: str = "nasa_power"             # "nasa_power" (one .met per region) or "template" (keep its weather)
    sim_start: str = "auto"                 # "auto" = 1 Sept 4 years ago (north) / 1 March 3 years ago (south)
    sim_end: str = "auto"                   # "auto" = last day of the weather
    management: str = "auto"                # "auto": built-in below unless an .apsimx template was given;
                                            # "builtin" always; "template" keep the template's sowing and N
    sow_start: str = "auto"                 # "auto" = 10-oct (north, Alsace) / 1-may (south, template)
    sow_end: str = "auto"                   # "auto" = 15-nov / 10-jul
    sow_min_esw: float = -1.0               # -1 / -1 = sown on sow_start every year (fixed date, Alsace)
    sow_min_rain: float = -1.0
    cultivar: str = "auto"                  # "auto" = Winter Quick (north, generic winter wheat) / Hartog (south)
    population: float = 250.0               # plants/m2
    row_spacing: float = 150.0              # mm
    sowing_depth: float = 30.0              # mm
    n_at_sowing: float = 160.0              # kg N/ha as NO3N at sowing
    n_tillering: float = 0.0                # kg N/ha as NO3N at the end of winter (tillering), on tillering_date;
                                            # a date, as APSIM Wheat has no Zadok 2x stages; 0 = no application
    tillering_date: str = "15-feb"          # d-mmm of the end-of-winter (tillering) N application
    n_z31: float = 0.0                      # kg N/ha as NO3N at Zadok 31 (first node); 0 = no application
    n_z39: float = 0.0                      # kg N/ha as NO3N at Zadok 39 (flag leaf); 0 = no application
    n_z40: float = 0.0                      # kg N/ha as NO3N at Zadok 40 (booting); 0 = no application
    sowing_dates: dict = field(default_factory=dict)   # {"Early": ["1-oct", "25-oct"], ...}: SowingDate factor
                                            # (one APSIM Experiment per soil, manager SowingRule); {} = one window
    crop_ll: str = "ll15"                   # crop lower limit: "ll15" (= LL15) or "depth" (rises with depth)
    indicators_report: bool = False         # daily 'Indicators' report (fAPAR, NDVI proxy, ET, PAW, GDD)
    preset: str = "auto"                    # id of the preset last applied or saved (see presets.py)
    dominant_only: bool = False             # one simulation per region (dominant soil) instead of one per soil
    apsim_version_note: str = "APSIM NG 2025.11.7927 (vercye_ops validated version)"
    soil_cn_ratio: float = 12.0             # soil C:N when soil_params = "fixed" or SoilGrids nitrogen is missing
    soil_params: str = "auto"               # "auto": SWCON, Salb, CN2Bare, Diffus, soil C:N follow each soil
                                            # (texture class, SoilGrids soc/nitrogen; soil_params.py);
                                            # "fixed": the same default for every soil (Defaults tab)
    apsim_defaults: dict = field(default_factory=dict)   # overrides of apsim.DEFAULTS (tab "Defaults")

    def update(self, values: dict[str, Any]) -> "Settings":
        known = {f.name: f for f in fields(self)}
        values = dict(values)
        if "preset" in values:                 # a preset first, so values sent with it win
            from . import presets
            presets.apply(self, values.pop("preset"))
        for k, v in values.items():
            if k not in known:
                raise KeyError(f"unknown setting '{k}'")
            cur = getattr(self, k)
            if isinstance(v, str) and not isinstance(cur, str) and cur is not None:
                v = json.loads(v) if not isinstance(cur, bool) else v.lower() in ("1", "true", "yes")
            if k in ("sim_start", "sim_end"):             # "auto" or a date (YYYY-MM-DD)
                v = (v or "auto").strip()
                if v != "auto":
                    try:
                        v = date.fromisoformat(v).isoformat()
                    except ValueError:
                        raise ValueError(f"{k}: a date YYYY-MM-DD or 'auto', not '{v}'") from None
                a = v if k == "sim_start" else str(values.get("sim_start") or self.sim_start)
                b = v if k == "sim_end" else str(values.get("sim_end") or self.sim_end)
                if "auto" not in (a, b) and a >= b:
                    raise ValueError(f"simulation start {a} must be before its end {b}")
            setattr(self, k, v)
        return self

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def load(cls, path: str | Path) -> "Settings":
        d = json.loads(Path(path).read_text(encoding="utf-8"))
        pid = d.pop("preset", "none")           # saved values as they are: the preset is not applied again
        s = cls().update(d)
        s.preset = pid
        return s

    def save(self, path: str | Path) -> None:
        Path(path).write_text(json.dumps(self.to_dict(), indent=2), encoding="utf-8")

    @property
    def all_props(self) -> list[str]:
        return list(dict.fromkeys(self.props + (WV_PROPS if self.use_wv_layers else [])))
