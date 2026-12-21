"""Methods & choices: every choice the tool makes, why, where the data come from and how far it can be trusted.

Shown in the app's "Methods" tab (one card per choice, filterable) and served by /api/methods. Each entry names
the settings that control it, so the app can show the value of the open study next to the explanation.
Keep the wording plain: this is the notebook of the study, read by people who did not write the code.
"""
from __future__ import annotations

from .settings import Settings

# group order = order of the work, as in the sidebar
GROUPS = ["Place & area", "Crop mask", "Soil data", "Soils & clusters", "Hydraulic properties (PTF)",
          "APSIM soil", "Weather", "Simulation", "Sentinel-2 LAI", "Run APSIM", "Observed yields", "Map & app"]

ENTRIES: list[dict] = [
    # ------------------------------------------------------------------ place & area
    dict(id="admin", group="Place & area", title="Administrative boundaries",
         used="geoBoundaries (ADM1 regions / states, ADM2 departments / counties, ADM3 districts), whole world.",
         why="Open, one consistent source for every country, with the official unit names. A study area can be a "
             "file of your own regions, units picked from this list, a rectangle drawn on the map, or points.",
         source=[("geoBoundaries", "https://www.geoboundaries.org")],
         reliability="Boundaries are simplified official ones; fine for regional statistics. Their dates differ by "
                     "country, so a recently merged or renamed unit can show its older shape.",
         settings=["country", "region_column"]),
    dict(id="ptf_region", group="Place & area", title="Which PTF region a place belongs to",
         used="Country → one of the 10 regions of the workbook “PTF par région APSIM SoilGrids” (North America, "
              "Europe, tropical / temperate South America, dry / humid sub-Saharan Africa, North Africa & Middle East, "
              "South Asia, East & South-East Asia, Oceania).",
         why="The workbook ranks the pedotransfer functions region by region; the place decides which ranking is used.",
         source=[],
         reliability="A country sits in one region only: a large country spanning two climates (e.g. Brazil, "
                     "Argentina) takes the region of its main farmland. Force another region in the Defaults tab if needed.",
         settings=["ptf_region"]),

    # ------------------------------------------------------------------ crop mask
    dict(id="mask_fr", group="Crop mask", title="Crop mask in France: RPG parcels",
         used="Registre Parcellaire Graphique (farmers' CAP declarations, one polygon per field with its crop code), "
              "read from the IGN Géoplateforme WFS (RPG.LATEST), with IGN API Carto (2015-2024) as a second route. "
              "Soft wheat = codes BTH and BTP.",
         why="Real declared fields with their exact crop: the best crop mask available anywhere, free and without key.",
         source=[("IGN Géoplateforme WFS", "https://data.geopf.fr/wfs"),
                 ("RPG on data.gouv.fr", "https://www.data.gouv.fr/fr/datasets/registre-parcellaire-graphique-rpg-contours-des-parcelles-et-ilots-culturaux-et-leur-groupe-de-cultures-majoritaire/")],
         reliability="Very reliable (declarations checked by the CAP administration). It lags about one year behind "
                     "and misses the few fields outside the CAP. One year of fields is used for every simulated year.",
         settings=["crop_type", "rpg_year"]),
    dict(id="mask_world", group="Crop mask", title="Crop mask outside France: ESA WorldCereal",
         used="ESA WorldCereal 2021, 10 m: winter cereals, spring cereals, maize or all temporary crops, read through "
              "Terrascope's public TiTiler (no login). If WorldCereal cannot be reached: ESA WorldCover 10 m cropland "
              "(class 40, every crop).",
         why="The only open global crop-type map at field resolution. Only the four groups it maps can be chosen.",
         source=[("WorldCereal (Van Tricht et al. 2023, ESSD 15:5491)", "https://esa-worldcereal.org"),
                 ("What the WorldCereal masks can tell (annex)", "/annex/worldcereal")],
         reliability="Good for cropland, lower for crop types. “Winter cereals” mixes wheat, barley and rye, and the "
                     "map is for 2021 only. WorldCover cropland mixes every crop: a wheat study on it gives an LAI "
                     "curve that looks like maize (July peak). Prefer a national parcel map when one exists.",
         settings=["mask_fallback", "crop_type"]),
    dict(id="mask_grid", group="Crop mask", title="One grid for everything: SoilGrids 250 m",
         used="The fine crop mask is brought onto the native SoilGrids 250 m grid (crop hectares per soil cell); "
              "cells with less than 0.5 ha of crop are ignored; the area on the grid must match the mask within 2 %.",
         why="The soil grid is never resampled, so soil values stay the ISRIC ones, and the crop hectares are "
             "conserved exactly. Mask, clusters and soils share the same cells (Alsace pipeline, step 03).",
         source=[],
         reliability="Exact for areas. A 250 m cell that is half crop and half forest gets the soil of the whole cell.",
         settings=["min_crop_ha", "area_tolerance"]),

    # ------------------------------------------------------------------ soil data
    dict(id="soilgrids", group="Soil data", title="Soil properties: SoilGrids 2.0",
         used="ISRIC SoilGrids 2.0, mean prediction, 250 m, 6 standard depths (0-5 … 100-200 cm): clay, sand, silt, "
              "organic carbon, bulk density, coarse fragments, pH, CEC (+ water contents wv0010/0033/1500). Read as "
              "cloud-optimised GeoTIFFs (only the needed window), WCS as a second route.",
         why="The only open, consistent soil map of the whole world at this resolution, with standard depths that "
             "match APSIM layers. The same grid everywhere (equal-area Homolosine), so studies are comparable.",
         source=[("SoilGrids (Poggio et al. 2021, SOIL 7:217)", "https://soilgrids.org"),
                 ("ISRIC data access", "https://files.isric.org/soilgrids/latest/data/")],
         reliability="A machine-learning prediction from about 240 000 profiles: moderate for texture, weaker for "
                     "organic carbon and bulk density, and weaker in deep layers and where few profiles exist (much of "
                     "Africa and Asia). Good for regional patterns; check against a local soil map when one exists.",
         settings=["source", "resolution_m", "margin_km", "use_wv_layers"]),

    # ------------------------------------------------------------------ soils & clusters
    dict(id="soil_classes", group="Soils & clusters", title="Main soils of a region",
         used="Each 250 m cell gets a USDA texture class for 0-30 cm and for 30-100 cm. Kept: the smallest set of "
              "classes covering 80 % of the crop area, at most 5, none under 5 %; weights renormalised to 1. Each "
              "kept soil's profile = crop-weighted median of its cells, depth by depth.",
         why="Same rule as the Alsace pipeline (script 04): a few soils hold most of the crop, and APSIM is run once "
             "per soil, then weighted by crop area.",
         source=[],
         reliability="Texture classes discriminate poorly in some areas (Alsace: most soils come out as clay loam). "
                     "The k-means classifier can be used there instead.",
         settings=["classifier", "min_cover", "max_soils", "min_share"]),
    dict(id="clusters", group="Soils & clusters", title="Soil clusters (sub-regions)",
         used="k-means on the crop cells, weighted by crop area, on clay and sand of 0-30 and 30-100 cm; k is the "
              "number of clusters over the whole mask (k colours on the map). The clusters must hold at least 70 % of "
              "the crop mask; a cluster under 5 % of a region's crop is merged.",
         why="Chosen on 2026-12-10 over groups of communes: soil-homogeneous sub-regions, as planned in the PI15 R2 "
             "review (“regional clustering”).",
         source=[],
         reliability="The result depends on k and on the variables used. Clusters follow soils, not administrative "
                     "units; compare a few values of k before choosing.",
         settings=["subregions", "subregion_k", "subregion_scope", "subregion_vars", "subregion_horizons",
                   "subregion_min_share"]),

    # ------------------------------------------------------------------ PTF
    dict(id="ptf_choice", group="Hydraulic properties (PTF)", title="Which pedotransfer function",
         used="For each soil: the first PTF of the workbook ranking of its region that the tool can compute, its "
              "“À éviter” PTFs skipped, plus an ensemble of at least 3 PTFs shown in the PTF tab. In Europe the first "
              "choice is euptfv2 (computed by R package euptf2); without R, Rosetta3 is used instead.",
         why="Workbook ranking (criteria weighted in Excel: re-weighting and saving it changes the choice here). "
             "euptfv2 in Europe was asked on 2026-12-09.",
         source=[("euptfv2 (Szabó et al. 2021)", "https://doi.org/10.5194/gmd-14-151-2021"),
                 ("Rosetta3 (Zhang & Schaap 2017)", "https://doi.org/10.1016/j.jhydrol.2017.01.004")],
         reliability="Water contents from a PTF typically carry ±0.04-0.06 m³/m³; the spread between PTFs is often "
                     "larger than that. In Alsace Rosetta3 gave about 30 % more plant-available water than HYPRES. "
                     "Look at the ensemble before trusting one value.",
         settings=["ptf_region", "ptf_primary", "ptf_ensemble_min"]),
    dict(id="dul", group="Hydraulic properties (PTF)", title="Field capacity (DUL) and wilting point (LL15)",
         used="DUL = water content at -33 kPa, LL15 at -1500 kPa; -10 kPa for ferralitic soils. Organic carbon → "
              "organic matter × 1.724. 0-30 cm organic carbon averaged over the ploughed layer. No coarse-fragment "
              "correction by default.",
         why="-33 kPa is the usual field-capacity convention of the PTFs; the workbook sheet “Sols difficiles” "
             "recommends -10 kPa for low-activity (ferralitic) clays, which drain at a higher water content.",
         source=[],
         reliability="Field capacity is a convention, not a measured constant: -10 vs -33 kPa changes DUL by several "
                     "points of water content. Stony soils hold less water than shown unless the correction is on.",
         settings=["dul_kpa", "dul_kpa_ferralitic", "oc_to_om", "plough_mix_soc", "cf_correction"]),
    dict(id="difficult", group="Hydraulic properties (PTF)", title="Difficult soils",
         used="Organic: organic carbon > 4.6 % in 0-30 cm. Vertic: clay > 50 % and CEC/clay > 50 cmol/kg clay in "
              "30-100 cm. Ferralitic: CEC/clay ≤ 16 cmol/kg clay in 30-100 cm. Saxton & Rawls and Rosetta3 are not "
              "used alone on them.",
         why="Workbook sheet “Sols difficiles”: these soils are outside the range most PTFs were fitted on.",
         source=[],
         reliability="The thresholds are marked “à tester” in the workbook, and they rest on SoilGrids CEC, which is "
                     "itself uncertain.",
         settings=["detect_difficult"]),

    # ------------------------------------------------------------------ APSIM soil
    dict(id="apsim_layers", group="APSIM soil", title="APSIM layers and the other soil parameters",
         used="The 6 SoilGrids layers (0-2000 mm). KL, XF, FBiom, FInert, CN2Bare, Salb, U, Cona come from the APSIM "
              "Wheat example, interpolated by depth; soil C/N 12; crop lower limit = LL15.",
         why="SoilGrids says nothing about root uptake or runoff: generic APSIM values keep the files runnable.",
         source=[("APSIM Next Gen", "https://www.apsim.info")],
         reliability="These parameters are assumptions to calibrate, flagged in the APSIM inputs tab. Every check of "
                     "APSIM's Soil.Check is run (Checks tab); a soil with an error is not exported.",
         settings=["layers_mm", "soil_cn_ratio", "crop_ll"]),
    dict(id="soil_params", group="APSIM soil", title="Soil constants that follow each soil (preset Auto)",
         used="With soil_params = auto (the default, preset “Auto”): SWCON by the USDA texture class of each layer "
              "(0.25 clay to 0.75 sand); Salb (0.12-0.19), CN2Bare (73, 68 for sands) and DiffusConst/DiffusSlope "
              "(40/16 clays, 88/35 loams, 250/22 sands) by the top layer's class; soil C:N by layer = SoilGrids "
              "soc / nitrogen (kept within 6-25; 12 when the nitrogen layer is missing). With soil_params = fixed "
              "(preset “Fixed”) every soil gets the same values. A value typed in the Defaults tab always wins.",
         why="Yuval Sadeh's France soils (NASA Harvest) change SWCON, Diffus, Salb and C:N from soil to soil; the "
             "soil builder makes every soil it builds do the same, from its own SoilGrids data. His exact values for "
             "his 5 soils are kept in the winter-wheat presets “Winter wheat, France: Yuval Sadeh West / South / Center / North / East”.",
         source=[("APSIM SoilWat documentation", "https://www.apsim.info"),
                 ("SoilGrids 2.0 (nitrogen, soc)", "https://www.isric.org/explore/soilgrids")],
         reliability="Class values are APSIM rules of thumb, not measurements; SoilGrids nitrogen is uncertain, so "
                     "the C:N is too. Calibrate drainage (SWCON) where drainage data exist.",
         settings=["soil_params", "soil_cn_ratio", "preset"]),

    # ------------------------------------------------------------------ weather
    dict(id="weather", group="Weather", title="Weather: NASA POWER",
         used="Daily NASA POWER, agroclimatology community: radiation, Tmax, Tmin, corrected rain, humidity, wind, "
              "at the crop-weighted centre of each region, one .met per region. Short gaps filled (rain 0, others "
              "interpolated). tav and amp computed from the series.",
         why="Global, free, no key, from 1981 to a few days ago: every exported .apsimx opens and runs as it is. "
             "vercye brings its own weather; this one is for running the files directly.",
         source=[("NASA POWER", "https://power.larc.nasa.gov")],
         reliability="About 0.5° × 0.625° (≈ 50 km). Good for temperature and radiation; rain is the weak point "
                     "(coarse grid, misses local storms). For calibration against yields, prefer station data.",
         settings=["weather"]),

    # ------------------------------------------------------------------ simulation
    dict(id="sim_period", group="Simulation", title="Simulation period",
         used="Auto: from 1 September four years ago (north) or 1 March three years ago (south) to the last weather "
              "day, i.e. about four seasons; the weather starts one month earlier. Dates can be set in step 5.",
         why="Enough seasons to see the year-to-year spread, and the same period as the Sentinel-2 LAI.",
         source=[],
         reliability="Four seasons do not make a climatology; extend the period for long-term statistics. A period "
                     "that holds no full sowing-to-harvest season (e.g. 1 Jan to 1 Jan with autumn-sown wheat) "
                     "gives no yield: Build soils warns about it.",
         settings=["sim_start", "sim_end"]),
    dict(id="sim_files", group="Simulation", title="Simulation files of a new build and their graph",
         used="Each Build soils writes fresh <Region>.apsimx / .met files; the previous build's files move to "
              "apsimx/simulations/old_builds/<date>/ and are left out of the downloads. With sowing windows, the "
              "template graph draws one coloured line per SowingDate level.",
         why="Old files (e.g. the <Region>_C1.. clusters of an earlier build) mixed with new ones let a stale "
             "period or management be opened by mistake. Without a factor to vary, APSIM joins the runs of every "
             "sowing window into one zigzag line.",
         source=[],
         reliability="Exact: only the files listed in legend.csv belong to the current build.",
         settings=["sowing_dates"]),
    dict(id="sowing", group="Simulation", title="Sowing window and cultivar from the climate",
         used="Climate zone from the coldest month's mean temperature in the weather: cold (< -8 °C) spring wheat "
              "sown 25 Apr-31 May, Hartog; temperate (-8 to 5 °C) winter wheat 10 Oct-15 Nov, Winter Quick; "
              "subtropical (5 to 15 °C) and tropical (≥ 15 °C) 1 Nov-15 Dec, Hartog (southern hemisphere: shifted "
              "windows). WorldCereal winter / spring cereals override the habit. Sown on the first day of the window "
              "(fixed date, as in Alsace).",
         why="Decided on 2026-12-10: by climate, not by hemisphere. Warnings are added for a tropical climate or a "
             "dry season (< 150 mm in the 5 months after sowing).",
         source=[],
         reliability="Winter Quick and Hartog are generic APSIM cultivars: calibrate the cultivar (and the window) "
                     "against local phenology before trusting yields.",
         settings=["sow_start", "sow_end", "sow_min_esw", "sow_min_rain", "cultivar"]),
    dict(id="management", group="Simulation", title="Management and presets",
         used="250 plants/m², rows 150 mm, sown at 30 mm, 160 kg N/ha at sowing (Alsace defaults). A preset sets "
              "cultivar, nitrogen, sowing dates and soil options in one go; every value stays editable in Defaults.",
         why="Simple, documented defaults that run everywhere; the presets keep known local practice.",
         source=[],
         reliability="Generic: nitrogen splits and density differ a lot between farms and countries.",
         settings=["population", "row_spacing", "sowing_depth", "n_at_sowing", "n_tillering", "tillering_date", "n_z31",
                   "n_z39", "n_z40", "preset"]),
    dict(id="apsim_version", group="Simulation", title="APSIM version and vercye",
         used="Files written for APSIM NG 2025.11.7927 (file version 206), the version validated by vercye_ops; "
              "one <region>_template.apsimx per region, plus a daily “DailyLAI” report.",
         why="vercye reads the soil from <region>_template.apsimx; the same files open directly in APSIM.",
         source=[("APSIM releases", "https://registration.apsim.info")],
         reliability="An older APSIM may refuse the files; a newer one upgrades them when opening.",
         settings=["apsim_version_note", "lai_daily_report"]),

    # ------------------------------------------------------------------ LAI
    dict(id="lai_source", group="Sentinel-2 LAI", title="Where the LAI images come from",
         used="Sentinel-2 L2A (collection sentinel-2-l2a) from Microsoft Planetary Computer, with a temporary access "
              "token renewed automatically. No ready-made LAI is downloaded: the LAI is computed here.",
         why="Official ESA images, already corrected for the atmosphere, free and searchable by place and date.",
         source=[("Planetary Computer: Sentinel-2 L2A", "https://planetarycomputer.microsoft.com/dataset/sentinel-2-l2a")],
         reliability="The source is safe (ESA data redistributed as they are). The usual problem is the token "
                     "expiring during long downloads, which the app handles.",
         settings=["lai_max_cloud", "lai_workers"]),
    dict(id="lai_method", group="Sentinel-2 LAI", title="How the LAI is computed, and how far to trust it",
         used="SNAP / S2ToolBox neural network (20 m model, as vercye), bands B3-B12; only clear pixels (scene "
              "classes 4 vegetation and 5 bare soil) of the crop mask of the region or cluster; a date is kept when "
              "at least 50 % of the crop pixels are clear; median, mean, p25 and p75 per date.",
         why="ESA's reference method and the one vercye uses, so the curves compare directly.",
         source=[("S2ToolBox ATBD (Weiss & Baret 2016)", "https://step.esa.int/docs/extra/ATBD_S2ToolBox_L2B_V1.1.pdf")],
         reliability="Error about 1 m²/m², and it underestimates high LAI (above 4-5, near heading in wheat). "
                     "Reliable for the shape of the curve and the date of the peak, much less for the peak value. "
                     "In practice the crop mask and leftover clouds weigh most: with WorldCover the curve looked like "
                     "maize; for wheat use RPG or WorldCereal.",
         settings=["lai_resolution", "lai_min_valid", "lai_crop_adjust", "lai_start", "lai_end"]),

    # ------------------------------------------------------------------ run APSIM
    dict(id="apsim_run", group="Run APSIM", title="Running the simulations on this computer",
         used="Button Run APSIM (tab APSIM): APSIM Next Generation's command-line engine (Models.exe on Windows, "
              "Models on Mac / Linux) runs each <Region>.apsimx of the last Build soils, one file after the other; "
              "APSIM writes <Region>.db next to it. APSIM is found in the install folders (newest version first), "
              "or at the path given in apsim_exe. Each .db is then checked (exit code, Report table, harvests) and "
              "the ones with harvests are loaded in the Yield tab.",
         why="The same engine as the Run button of the APSIM window, so the same .db, without opening each file by "
             "hand. Checking the harvests at once tells why a .db is empty (APSIM error, a period with no full "
             "season) instead of an empty Yield tab.",
         source=[("APSIM Next Generation download", "https://www.apsim.info/download-apsim/")],
         reliability="Results are APSIM's own. The files are written for APSIM 2025.11.7927 (file version 206); a "
                     "newer APSIM converts them when it opens them and may give slightly different yields.",
         settings=["apsim_exe"]),

    # ------------------------------------------------------------------ observed yields
    dict(id="observed_yields", group="Observed yields", title="Real-life yields compared with APSIM",
         used="Button Fetch observed yields (tab Yield). France: Agreste Statistique agricole annuelle, séries longues "
              "départementales (2010 to last year, the last one provisional). EU: Eurostat apro_cpshr by NUTS 2 "
              "region. Elsewhere: CY-Bench subnational statistics (wheat, maize), then FAOSTAT national yields. Each "
              "region takes the administrative units under it, weighted by overlap and by their crop area; the whole "
              "area takes the regions weighted by their crop area under the mask. The 5-year mean is the mean of the "
              "5 previous observed years (Agreste's moyenne quinquennale).",
         why="Official statistics are the only yields known everywhere and every year. The 5-year mean is the naive "
             "forecast that a crop model has to beat to say something about the year.",
         source=[("Agreste SAA séries longues", "https://agreste.agriculture.gouv.fr/agreste-web/disaron/SAA-SeriesLongues/detail/"),
                 ("Eurostat apro_cpshr", "https://ec.europa.eu/eurostat/databrowser/view/apro_cpshr/default/table"),
                 ("CY-Bench (Zenodo)", "https://zenodo.org/records/17279151"),
                 ("FAOSTAT crops (QCL)", "https://www.fao.org/faostat/en/#data/QCL")],
         reliability="Statistics, not measurements: built from surveys and administrative data, often rounded to the "
                     "quintal, revised the year after. They cover the whole département or region, not only the "
                     "fields of the crop mask, and the farms' real practice (varieties, N, protection). APSIM "
                     "simulates neither diseases, lodging nor waterlogging, so a wet year like 2024 in France comes "
                     "out too high. CY-Bench stops around 2020-2023 depending on the country.",
         settings=["observed_source"]),

    # ------------------------------------------------------------------ map & app
    dict(id="basemap", group="Map & app", title="Background map",
         used="CARTO light / dark tiles when a free CARTO key is set (Map key button), else OpenStreetMap (softly "
              "inverted in night mode). SoilGrids layers on the map come from the ISRIC WMS, as on soilgrids.org.",
         why="CARTO asks for a free key since September 2026; OpenStreetMap needs none.",
         source=[("CARTO basemaps key", "https://carto.com/basemaps/apikey")],
         reliability="Display only: the background map is never used in a computation.",
         settings=[]),
]


def entries(settings: Settings | None = None) -> dict:
    """The groups and entries; with a study's settings, the current value of each entry's settings."""
    out = []
    s = settings.to_dict() if settings else None
    for e in ENTRIES:
        d = dict(e, source=[dict(label=a, url=b) for a, b in e["source"]])
        if s is not None:
            d["values"] = {k: s[k] for k in e["settings"] if k in s}
        out.append(d)
    return dict(groups=GROUPS, entries=out)
