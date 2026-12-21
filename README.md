# APSIM soil builder 2.0: SoilGrids → regional PTF → APSIM NG soils, anywhere in the world

APSIM Soil Builder is part 1 ("soils") of the VeRCYe automation framework. It was developed by student team 15 of the engineering school Télécom Physique Strasbourg: Maximilian AIDJA, Zinédi UDDIN, Abderrahim RHAZOUANI KHALIFA, Mathias ZOCCOLAN and Noam SALHI.

Supervisors (NASA Harvest): **Rohan Sawahn** (GeoAI, pipeline engineering and operations), **Yuval Sadeh** (crop modelling and remote sensing; VeRCYe method, Sadeh et al. 2024) and **Josef Wagner** (remote sensing and machine learning).

## What to expect

### Video: the app in 2 minutes

From the place and crop to the APSIM simulations, the yield and the LAI (on-screen text in French). Click the image to
play it on GitHub, or download [`docs/video/apsim_soil_builder_demo.mp4`](docs/video/apsim_soil_builder_demo.mp4).

[![APSIM Soil Builder, the app in 2 minutes](docs/video/demo_poster.jpg)](docs/video/apsim_soil_builder_demo.mp4)

### Home screen

The app opens on your studies, like a file manager: folders and sub-folders (here *Wheat · France* /
*Bourgogne-Franche-Comté*), search, sort, *Recent* and *Pinned*, grid or list view. **+ New study** starts one.

![Home screen](docs/screenshots/home.png)

### First example: Alsace

Results of the Alsace example (`examples/alsace`, 4 small agricultural regions, soft wheat): one line per
retained soil with its crop area, weight in the region, PTF and plant-available water (PAW), then the profile of
each soil (LL15, DUL, SAT with the PTF ensemble range) and why each PTF was chosen. The regions and soils sit on
the background map (OpenStreetMap here, CARTO with a map key).

![Soils of the Alsace example](docs/screenshots/app_soils.png)

![Soil profile, night mode](docs/screenshots/app_profile_dark.png)

**Example result.** A build writes, per region, a ready-to-run `.apsimx` (with its NASA POWER `.met`), the
templates for vercye_ops and one APSIM NG Soil node per soil. The Alsace outputs are in
[`examples/alsace`](examples/alsace): `apsimx/*_template.apsimx`, `apsim/soils.json`, and
`apsim/apsim_layers.csv`, which holds the layers of every soil:

| soil_id | layer | top–bottom (mm) | BD | LL15 | DUL | SAT | KS (mm/d) | Carbon % | clay % | PAW (mm) |
|---|---|---|---|---|---|---|---|---|---|---|
| R1S1 | 1 | 0–50 | 1.28 | 0.161 | 0.353 | 0.454 | 199 | 2.16 | 29.4 | 9.6 |
| R1S1 | 2 | 50–150 | 1.34 | 0.162 | 0.345 | 0.441 | 143 | 2.16 | 30.1 | 18.3 |

To open the example in the app: copy the folder `examples/alsace` into `studies/`, start the app and pick
"Alsace (example)" in the study list at the top.

### Second example: Bourgogne-Franche-Comté, all wheat, 4 soil clusters

The whole region, crop mask from the RPG parcels (soft and durum wheat, IGN), then k = 4 soil clusters and the
Sentinel-2 LAI of one cluster. The two figures come from the **Figure (PNG)** buttons of the app.

Crop mask: 53,261 wheat fields, 344,332 ha, brought onto the SoilGrids 250 m grid without losing area.

![Wheat mask, Bourgogne-Franche-Comté](docs/screenshots/bfc_wheat_mask.png)

Soil clusters: k-means on clay and sand (0–30 and 30–100 cm); the 4 clusters hold 97 % of the wheat.

![Soil clusters, Bourgogne-Franche-Comté](docs/screenshots/bfc_soil_clusters.png)

The app in night mode: the clusters on the map (zoomed in around Besançon, where the 250 m cells are visible)
and, in the **LAI** tab, the observed Sentinel-2 LAI of cluster C1 over four seasons. **Fetch Sentinel-2 LAI** and
**Compare APSIM .db** are in that tab; add the APSIM `.db` to draw the simulated curve over it.

![Clusters and Sentinel-2 LAI in the app](docs/screenshots/bfc_app_clusters_lai_dark.png)

### Choosing the area from administrative units

Step 2 (Area) in "Admin" mode: with France chosen in step 1, the departments level and four departments ticked
(Doubs, Jura, Haute-Saône, Territoire de Belfort), which become the area drawn on the map.

![Area from administrative units](docs/screenshots/app_area_admin.png)

### Defaults tab and presets

The **Defaults** tab lists every value the soil builder does not take from the data (soil, management, PTF,
layers, simulation), with its APSIM field, unit, default and meaning; each one can be edited. A **preset** fills
them all at once: choose it (here *Winter wheat, France: Yuval Sadeh East*) and press **Apply**, change a value, then
**Save**, **Save as new preset** or **Delete** (built-in presets are read-only). **Auto**, the default preset,
makes the soil constants follow each soil. **Auto** and **Fixed** work for any crop; every other built-in preset is for **winter wheat** (its name starts with *Winter wheat, France*, and the crop is shown under the preset list). Build soils again to write the values into the `.apsimx`. Details in
[Defaults tab and presets](#defaults-tab-and-presets-1).

![Defaults tab with the preset bar](docs/screenshots/app_defaults.png)

### APSIM tab

Runs the simulations on your computer, without opening APSIM. **Needs** APSIM Next Generation installed
([apsim.info/download-apsim](https://www.apsim.info/download-apsim/), free; the files are written for 2025.11.7927, a
newer version opens them too). The app finds APSIM's engine on its own (`C:\Program Files\APSIM*\bin\Models.exe`
on Windows, `/Applications/APSIM*.app` on a Mac, newest version first), or takes the path you give in the tab
(setting `apsim_exe`; `docker` runs the `apsiminitiative/apsimng:7927` image). **Run APSIM** runs every `.apsimx`
of the last Build soils one after the other, APSIM writing `<Region>.db` next to each file; each `.db` is checked
(APSIM error, harvests in the Report table, with the simulated period when there is none), the ones with harvests
are loaded in the **Yield** tab, and the tab offers the `.db` (or `.apsimx` + `.met` + `.db`) as a .zip.

### Yield tab

After **Build soils**, click **Run APSIM** in the **APSIM** tab, or run the `.apsimx` files in APSIM NG yourself and
add the `.db` files it writes (all at once, or a .zip) in the **Yield** tab. Each cluster's (or region's) yield is its soils' yields weighted by their share, and the
area yield is the clusters' yields weighted by their crop area under the mask. The tab gives the yield and
production of the whole area, by year, region, cluster, soil and sowing date, plus biomass, harvest index, grain
protein, thousand-kernel weight, grains/m², grain N and harvest date. A CSV of observed yields
(`year, yield_t_ha [, region]`) adds bias, RMSE, MAPE and r.

Example: Alsace (Bas-Rhin + Haut-Rhin, 5 soil clusters each, all wheat, 45,314 ha under the RPG mask), the 10
simulations run in APSIM NG 2026.9 over the 2023–2026 harvests: mean **6.67 t/ha** (sd 2.32, CV 35 %), best year
2024 at 9.86 t/ha, worst 2026 at 4.53 t/ha, **302,378 t per year** (1,209,510 t over the 4 harvests).

![Yield of the whole area](docs/screenshots/app_yield.png)

![Yield by harvest year](docs/screenshots/app_yield_chart.png)

### Methods tab

Every choice the tool makes (crop mask, SoilGrids, soil classes, clusters, PTF, DUL, weather, sowing, LAI…), why,
the sources and how far it can be trusted, with the study's own values. The `?` next to each sidebar step opens it.

![Methods tab](docs/screenshots/app_methods.png)

> [!IMPORTANT]
> **Before you start**
> - **No account and no API key needed.** SoilGrids (ISRIC), ESA WorldCereal (Terrascope), ESA WorldCover, Sentinel-2 (Microsoft Planetary Computer), IGN RPG parcels, geoBoundaries and NASA POWER are public and used without a key.
> - **Internet connection required**: the data are downloaded while the app runs.
> - **Map key optional**: the CARTO basemap needs a free key of your own ("Map key" button, kept in your browser); without it the map uses OpenStreetMap.
> - **R optional**: R + euptf2 gives euptfv2, the first-choice PTF in Europe; without R the app uses Rosetta3.
> - **Python 3.10+** on macOS, Windows or Linux; runs locally at http://127.0.0.1:8765.

## Install and run on your own computer

You need Python 3.10 or newer, git, and an internet connection (the app downloads SoilGrids, WorldCover,
RPG parcels, NASA POWER weather and Sentinel-2 while it runs). Nothing to pay and no account to create.

**Windows in one double-click.** Download the code (green *Code* button, *Download ZIP*, then extract it, or
`git clone` as below), and double-click **`start_windows.bat`**. The first run creates the Python environment in
`.venv` and installs the packages (a few minutes), then every run starts the app and opens
http://127.0.0.1:8765 in your browser. Close the black window to stop it. `setup_r_windows.bat` installs euptf2 once
R is installed (optional, step 3), and `update_windows.bat` updates a git clone. You need Python 3.10 to 3.13
(https://www.python.org/downloads/windows/, tick "Add python.exe to PATH", or `winget install Python.Python.3.12`).

**1. Get the code**

```bash
git clone https://github.com/Mawxito/apsim-soil-builder.git
cd apsim-soil-builder
```

**2. Create a virtual environment and install the packages**

macOS / Linux:

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install --upgrade pip
pip install -r requirements.txt
```

Windows (PowerShell):

```powershell
py -m venv .venv
.venv\Scripts\Activate.ps1      # if refused: Set-ExecutionPolicy -Scope CurrentUser RemoteSigned
python -m pip install --upgrade pip
pip install -r requirements.txt
```

**3. Optional: R + euptf2 (euptfv2, the first-choice PTF in Europe)**

Without R, Europe falls back to Rosetta3 and everything else works. To get euptfv2, install R, then run the setup
once (about 10 min, it downloads 170 MB):

- macOS: `brew install r` (or the installer from https://cloud.r-project.org/bin/macosx/)
- Windows: the installer from https://cloud.r-project.org/bin/windows/base/
- Linux (Debian/Ubuntu): `sudo apt install r-base build-essential`

```bash
python -m soilbuilder setup-r
```

**4. Start the app**

```bash
python -m soilbuilder serve       # then open http://127.0.0.1:8765
```

Stop it with Ctrl+C. Next time, only activate the environment (`source .venv/bin/activate`, or
`.venv\Scripts\Activate.ps1` on Windows) and run step 4. Studies are saved in `./studies`. To update the code:
`git pull` then `pip install -r requirements.txt`.

**Keys and accounts.** All the data services are public and used without a key: SoilGrids (ISRIC), ESA WorldCover
and Sentinel-2 (Microsoft Planetary Computer, anonymous token fetched by the app), IGN RPG, geoBoundaries,
NASA POWER. The only optional key is the CARTO basemap key (free, see "Background map" below); each user gets
their own, and it stays in their browser. Never put a key or token in this repository.

## 1. The 12 steps, and where each lives

```mermaid
flowchart LR
    subgraph P["01–04 · Prepare the data"]
        direction TB
        S1["01 Define the request<br/><i>regions · drawn area · points</i>"] --> S2["02 Retrieve soil data<br/><i>SoilGrids 2.0, 250 m</i>"]
        S2 --> S3["03 Overlay crop mask<br/><i>RPG · own mask · WorldCereal · WorldCover</i>"]
        S3 --> S4["04 Profiles and areas<br/><i>USDA classes or clusters, 80 % cover</i>"]
    end
    subgraph E["05–08 · Estimate and check"]
        direction TB
        S5["05 Choose the PTF<br/><i>workbook ranking by region</i>"] --> S6["06 Hydraulic properties<br/><i>LL15 · DUL · SAT · KS + ensemble</i>"]
        S6 --> S7["07 Check<br/><i>APSIM Soil.Check rules</i>"]
        S7 --> S8["08 Fit to APSIM layers"]
    end
    subgraph R["09–12 · Simulate and report"]
        direction TB
        S9["09 APSIM configuration<br/><i>Soil nodes, vercye templates</i>"] --> S10["10 Run simulation sets<br/><i>NASA POWER .met + ready .apsimx</i>"]
        S10 --> S11["11 Weight by crop area + compare<br/><i>region yield, Sentinel-2 LAI vs simulated</i>"]
        S11 --> S12["12 Record and report<br/><i>logs, traceability</i>"]
    end
    P --> E --> R
    classDef partial stroke-dasharray: 5 5
    class S11,S12 partial
```

Solid boxes are done by **Build soils** in one click. Dashed boxes are partly covered: step 11 fetches the observed Sentinel-2 LAI of each simulation (button **Fetch Sentinel-2 LAI**) and, once APSIM has run, weights the yields and compares simulated with observed LAI (upload the `.db`), step 12 keeps `run_log.json`, `checks.json` and `traceability.json` but writes no report.

| Step (slide "Automating APSIM soils") | Module | What it does |
|---|---|---|
| 01 Define the request | `pipeline.Study`, `settings.py` | Defines the area as a regions file, an area drawn on the map, or points. Also sets the crop, the selection (classes covering X %, top N, all) and every threshold. |
| 02 Retrieve soil data | `soilgrids.py` | Downloads SoilGrids 2.0 (clay, sand, silt, SOC, BD, coarse fragments, pH, CEC, plus wv0010/0033/1500) on the native 250 m Homolosine grid. Reads cloud-optimised files (only the window is transferred) with parallel downloads and a cache. WCS (the Alsace method) is still available. 500 m and 1 km options cover very large areas. |
| 03 Overlay crop mask | `cropmask.py` | Brings the crop mask (any CRS or resolution, read block by block) onto the soil grid region by region, conserving the area exactly and checking it. Without a mask it uses ESA WorldCereal 2021 (outside France, `worldcereal.py`), then ESA WorldCover cropland (Planetary Computer), or the whole region. |
| 03b Mask per region | `Study.region_masks`, `cropmask.crop_from_vector` | Each region can have its own mask, raster or parcels. For parcels such as the French RPG, you give a column and the crop codes (e.g. `CODE_CULTU` ∈ {BTH, BTP} for soft wheat). Parcels are rasterised at 10 m and counted onto the soil grid, and the area is checked against the exact parcel area. The order is the region's own mask, then the study mask, then the fallback. |
| 04 Profiles and areas | `profiles.py` | Classes are USDA texture 0–30 × 30–100 cm, or k-means. It keeps the classes covering 80 % of the crop (max 5, each ≥ 5 %) with renormalised weights. Each profile is the crop-weighted median, with p10 and p90. The crop area falling on SoilGrids no-data is reported. |
| 05 Choose the PTF | `ptf_regions.py` | Finds the PTF region from the location (country, plus a latitude or country list). Reads the ranking from the workbook. Detects difficult soils (organic, vertic, ferralitic) and avoids the PTFs the workbook marks "à éviter". The ensemble always has at least 3 members. |
| 06 Hydraulic properties | `hydraulics.py`, `ptfs.py` | Computes LL15, DUL, SAT and KS for every ensemble member. The primary values go to APSIM; the spread is the soil uncertainty. |
| 07 Check | `checks.py` | Checks inputs and units, applies the minimal fixes APSIM needs (logged), then runs the APSIM NG `Soil.Check` rules. |
| 08 Fit to APSIM layers | `layers.py` | Keeps the 6 SoilGrids layers, or fits custom layers (thickness-weighted mean, harmonic mean for KS). |
| 09 APSIM configuration | `apsim.py` | Writes Soil nodes (ApsimX Wheat template v168), SoilCrop nodes for several crops, and dates by hemisphere. Produces the vercye files (options 1 and 2) and the full traceability. |
| 10 Run simulation sets | `weather.py`, `apsim.build_simulations` | NASA POWER weather per region (`.met`), then one ready-to-run `.apsimx` per region or cluster, one simulation per soil, sowing by climate (Alsace steps 08–09). You open it in APSIM and press Run. |
| 11 Weight by crop area | `apsim.weighted_yield` | After APSIM runs, gives the crop-weighted yield per region and year, and per parent region for clusters (Alsace step 10). |
| 12 Record and report | `run_log.json`, `checks.json`, `traceability.json` | Logs every step, check and source; no written report yet. |

vercye_ops can still run the weather and APSIM itself from the step 09 templates.

## 2. Which PTF where

The tool can run Saxton & Rawls 2006, Rosetta3 (H3), HYPRES, Cosby 1984, Rawls & Brakensiek 1985, Gupta & Larson 1979, and the SoilGrids wv layers. euptfv2 runs through R: install R (https://cloud.r-project.org), then `python -m soilbuilder setup-r` installs the `euptf2` package. For each target (THS, FC, FC_2, WP, KS) the package's own `which_PTF()` picks the euptf2 model that fits the SoilGrids inputs (sand, silt, clay, depth, OC, BD, pH, CEC), and the model numbers are written in `ptf_plans.json` (`euptf2_models`). For each soil, the primary PTF is the first one in the workbook ranking for its region that the tool can execute and that is not on the "à éviter" list. Every skipped choice is written with its reason in `ptf_plans.json` and shown in the app.

Workbook PTFs that cannot run from SoilGrids alone:
- Tomasella 2000 needs fine and coarse sand.
- HYBRAS, Hodnett & Tomasella, Adhikary, Patil and Padarian have no retrieved equations.
- Dai, EU-SoilHydroGrids and S-map are gridded products or need external inputs.

Supplying their coefficients would let them run.

| Region | Workbook 1st choice | Primary used today |
|---|---|---|
| North America | Saxton & Rawls | Saxton & Rawls |
| Europe | euptfv2 (R) | euptfv2 if R is installed, else Rosetta3 (HYPRES kept in the ensemble outside Central/Eastern Europe) |
| Tropical South America, humid sub-Saharan Africa | Tomasella, Hodnett & Tomasella | Saxton & Rawls (alternative). Ferralitic soils: ensemble median, DUL at 10 kPa |
| Other regions | see the Ranking tab | first executable PTF in the ranking |

## 3. Validation on Alsace (real data from pipeline-alsace-2)

The new code ran on the same inputs as the Alsace pipeline: the SoilGrids rasters, the regions and the 10 m wheat mask.
Both work on the SoilGrids 250 m grid, never at 10 m: the 10 m mask is brought onto each 250 m soil pixel as a crop
area (the share of the pixel in wheat × 6.25 ha), and SoilGrids is never resampled. Alsace did it with a warp with
average resampling; the app counts the 10 m wheat pixels whose centre falls in each soil pixel, which conserves the
area exactly (same result within 0.3 %). Results:
- It finds the same 12 soils with the same classes and weights (within 0.5 %).
- HYPRES and Saxton & Rawls PAW match the Alsace values to the millimetre.
- Crop area is conserved within 0.001 % (Alsace: 0.33 %).
- All soils pass the APSIM checks.
- The run takes 4.6 s (Alsace step 03 alone took about 45 s).

With R and euptf2 installed, the Alsace primary is euptfv2: PAW 175–262 mm per soil, close to HYPRES (208–255 mm), while Rosetta3 gives 297–332 mm. Without R, Europe falls back to Rosetta3.

## 4. Tests

`pytest -q` runs tests on real French regions with the real data (SoilGrids, RPG through the IGN API, WorldCover, NASA POWER). They need the internet, take a few minutes each, and are skipped when ISRIC or IGN cannot be reached. Studies are kept in `tests/out/` (open them with `python -m soilbuilder serve --studies tests/out`).

| Test | Region | What it checks |
|---|---|---|
| `alsace_reproduces_reference` | Alsace, 5 RRP small regions, Mathias's 10 m wheat mask | wheat ha per region within 2 % of pipeline-alsace-2, same dominant soil, HYPRES profile PAW within 15 mm, no APSIM check error |
| `alsace_rpg_wheat_from_api` | same regions, RPG soft wheat from the API | wheat ha of the same order as the mask (0.5–1.6×), the loess hills carry the most wheat, almost none in the Vosges |
| `beauce_wheat_mask_and_clusters` | Beauce (Chartres) | 15–60 % of the area in wheat, 250 m cells, 3 clusters adding up to the wheat area, silty/loamy soils, APSIM files |
| `santerre_wheat_and_maize` | Picardie (Santerre) | far more wheat than maize, maize mapped to APSIM Maize |
| `luneville_full_build` | Lorraine (Lunéville) | every step to the ready-to-run .apsimx, .met and DailyLAI report, winter wheat |
| `lauragais_durum_on_clay` | Lauragais (Castelnaudary) | durum wheat fields (BDH/BDP), clay topsoils |
| `baden_uses_worldcereal` | Baden (Germany) | no parcel API there: WorldCereal winter cereals, crop list limited to the WorldCereal groups, winter cultivars only |
| `rhine_border_two_zones` | box across the Rhine | two WorldCereal zones (Alsace 46172, Baden 22190) are both read |
| `kansas_maize_worldcereal` | Kansas (USA) | WorldCereal maize layer, spring cereals offered there |
| `country_detection` | – | country from the location (Natural Earth borders) and mask source |

## 5. Command line

```bash
python -m soilbuilder init studies/alsace --regions regions.gpkg --layer regions --mask ble_10m.tif
python -m soilbuilder run studies/alsace --set dul_kpa=10 selection=top_n
python -m soilbuilder ptf --lat 13.5 --lon 2.1          # PTF plan for a place, no download
python -m soilbuilder init studies/pts --point Niamey 13.5 2.1 --point Iowa 42 -93.5
python -m soilbuilder mask studies/beauce --crop wheat    # RPG (France) or WorldCover, 250 m grid
python -m soilbuilder clusters studies/beauce -k 3
python -m soilbuilder lai studies/alsace                 # step 11: Sentinel-2 LAI of every simulation
python -m soilbuilder compare-lai studies/alsace --db Alsace.db
```

## Home screen, Methods tab and layout

- **Home screen.** The app opens on the list of studies, like a file manager: grid or list view, search (`/`),
  sort (last modified, created, name, country), *Recent* and *Pinned*. Folders and sub-folders hold studies; drag a
  study (or a selection) or a folder onto a folder to move it. Each study's ⋯ menu (or right-click): open, rename,
  description, duplicate, move, pin, delete. Deleting a folder never deletes studies: what it held moves up one
  level. Folders, pins and descriptions are kept in `<studies>/library.json`; the study folders stay flat on disk.
  In a study, the breadcrumb at the top goes back to its folder, and a click on the study name renames it.
- **Methods tab.** Every choice the tool makes (crop mask, SoilGrids, soil classes, clusters, PTF, DUL, weather,
  sowing, LAI…) with what is used, why, the sources and how far it can be trusted, plus the study's values of the
  settings behind it. The `?` next to each step opens it at the right card. Content: `soilbuilder/methods.py`.
- **Layout.** The sidebar, the map and the results are separated by splitters: drag them (double-click the side
  one to fold the sidebar, the map one to reset its height). The *Layers* panel on the map folds (chevron) and
  moves (drag its bar; double-click puts it back in the corner); its SoilGrids part folds on its own. The result
  tabs move by drag and drop, close with × (or middle click) and come back with ＋. All of this is remembered in
  the browser.

## Place, crop mask and clusters (sidebar steps 1, 3 and 4)

1. **Place & crop**: pick a continent and a country (the map moves there; "auto" takes the country of the area) and the crop: in France soft wheat, durum wheat, all wheat, barley, maize, rapeseed, sunflower, soybean, potato, oats, or all crops; elsewhere only the WorldCereal groups (winter cereals, spring cereals, maize, all crops). The line under it says which mask will be used. This step does not set the area.
2. **Generate crop mask** fetches the mask for that place and crop and computes the crop hectares on each SoilGrids 250 m cell (steps 01–03), shown on the map:
   - France: the RPG fields of the crop (codes in `parcels.CROPS`, e.g. BTH/BTP for soft wheat) from the free IGN Géoplateforme WFS (`RPG.LATEST:parcelles_graphiques`, or `rpg_year` 2015–2024), with IGN API Carto as a second route. Saved as `inputs/rpg_<crop>.gpkg`.
   - Elsewhere: ESA WorldCereal 2021 at 10 m, read through Terrascope's public catalogue and tile service (no account). WorldCereal only isolates **winter cereals** (wheat, barley and rye together), **spring cereals** (21 of its 106 zones), **maize** (main season) and **all temporary crops**, so outside France the crop list only offers these four. Spring cereals are hidden where the area has none. With winter cereals above 35° latitude only winter-type cultivars are offered, and with spring cereals only spring types. Read the [WorldCereal annex](soilbuilder/data/worldcereal_annex.md) (also linked from the app, at `/annex/worldcereal`): no wheat-only layer, a single year (2021), cereal fields missed about 1 time in 4–5, weaker in Africa and on small fields.
   - If WorldCereal or the RPG API does not answer: ESA WorldCover 10 m cropland (all crops, not only the chosen one; the app says so).
   - Your own raster or parcel file can still be given under "Use my own mask instead".
3. **Generate clusters** partitions the whole crop mask into k soil clusters (k-means on clay and sand %, 0–30 and 30–100 cm) made of the same 250 m cells: the map shows exactly k colours, and each cluster can be hidden. Each region is then cut by these clusters into sub-regions `<region>_C<i>`, one simulation each. "Build with: the clusters" makes Build soils use them.

Mask, clusters and soils share one grid, the native SoilGrids 250 m grid, so the crop hectares, the clusters and the soil profiles always refer to the same pixels. Step 03 is reused when nothing it depends on changed (`crop_signature.json`). Only France has a parcel API wired in so far; the country list marks it "parcels".

## Administrative units, figures, map layers, APSIM inputs and defaults

- **Admin units** (step 2, Area, mode "Admin"): with the country chosen in step 1, pick the level (regions/states ADM1, departments/counties ADM2, districts ADM3), filter by name and select one or several units (e.g. Jura and Doubs): they become the area. Boundaries come from geoBoundaries (open, CC-BY 4.0, every country), cached in `~/.cache/soilbuilder`. In France ADM1 are the 13 régions (Alsace is part of Grand Est; take Bas-Rhin + Haut-Rhin at ADM2 for Alsace).
- **Mask figure (PNG)**: the crop share of every 250 m cell, a zoom on the real 10 m mask (RPG fields, raster or WorldCover) where the crop is densest, and the key figures (fields, declared area, area from the mask and on the grid, difference, crop share, cells).
- **Clusters figure (PNG)**: the same two maps coloured by soil cluster (colour-blind friendly palette), and for each cluster its USDA texture, sand/silt/clay 0–30 and 30–100 cm with the clay p10–p90, crop ha and share. The clusters must hold at least 70 % of the crop mask (`MIN_PARTITION`): if small crop patches left out by `min_crop_ha` bring it below, they are taken back in; what remains outside is crop on SoilGrids no-data (towns, water), reported as a warning.
- **Map layers** (panel on the left of the map): Mask, Clusters, Regions, Soils, and **Disable map** (hides the background map and keeps the layers).
- **APSIM inputs** tab: every input value of a generated simulation (.apsimx), in two groups: *deduced or calculated from the data* (SoilGrids, PTF, crop mask, weather, climate) and *defaults* (with a link to edit those the soil builder sets; the others are fixed by the APSIM template).
- **Defaults** tab: the soil defaults (KL, XF, AirDry factors, SWCON, CN2Bare, CNRed, CNCov, Salb, U/Cona, diffusivity, SoilCNRatio, FOMCNRatio, FBiom, FInert, FOM, initial water, NO3, NH4; depth profiles as 7 values at 7.5–165 cm) and management (population, row spacing, sowing depth, N at sowing, MinESW, MinRain). Changes are saved in the study (`apsim_defaults`) and written by the next Build soils.
- **LAI tab**: both curves drawn in the app (Sentinel-2 points with p25–p75, APSIM line), overlaid or side by side, for a region and a period you choose; download as PNG (overlaid, side by side, Sentinel-2 only, APSIM only, both apart in a .zip) or the points of both curves as CSV (`date, s2_lai_median, s2_lai_p25, s2_lai_p75, ..., apsim_lai`).
- **Yield tab** (after Run in APSIM): add every `<Region>.db` APSIM wrote next to the `.apsimx` of the last Build soils (or a .zip of them; drag and drop works). The tab gives the yield of the **whole selected area**: each cluster's (or region's) yield is its soils' yields weighted by `legend.csv`, then the area yield is the clusters' yields weighted by their crop area under the mask, and the production (t) is Σ yield × crop area. Per sowing date and zone (whole area, each of your regions): mean yield, sd, CV, best and worst year, P10–P90, trend, production per year; crop indicators (biomass, harvest index, protein, thousand-kernel weight, grains/m², grain N, harvest date); tables by year, by cluster (with its share of area and production), cluster × year, by soil, sowing dates compared. **Fetch observed yields** gets the real yields of your regions from the public statistics (see [Observed yields](#observed-yields-tab-yield)); you can also give your own CSV (`year, yield_t_ha` in t/ha, q/ha or kg/ha, optional `region`). Both add bias, RMSE, MAPE and r, and the comparison with the observed 5-year mean. Everything is saved under `yield/` as CSV. Simulations of another build and regions without a harvest a year are reported, not silently mixed.

## The app's sidebar

The sidebar keeps only what is needed to build APSIM files anywhere: 1 Place & crop, 2 Area (file, admin units, drawn box or points), 3 Crop mask (button), 4 Soil clusters (k and button), 5 Simulation (start/end, optional .apsimx template), then **Build soils**. Everything else (PTF choice, DUL, classes, APSIM layers, management, LAI options, per-region masks) is chosen automatically and can still be changed with `python -m soilbuilder run STUDY --set key=value` or the API.

## Background map

Since September 2026 the CARTO light/dark basemaps need a free key (https://www.carto.com/basemaps/apikey/, no account; free up to 5 M tiles/month for non-commercial use, 1 M for commercial). Click **Map key** in the header and paste it: it is kept in this browser only. Without a key the map uses the OpenStreetMap tiles (darkened in night mode).

## Ready-to-run APSIM simulations (step 10)

Build soils also writes `apsimx/simulations/`, as steps 08–09 of the Alsace pipeline: one `<Region>.apsimx` per region with one simulation per kept soil, and its `<Region>.met` (NASA POWER daily, community AG, at the crop-weighted centroid of the region's soils). Clock: 1 Sept four years ago to the last weather day. Management: 250 plants/m², 150 mm rows, 160 kg N/ha at sowing, fixed sowing date; the sowing window and cultivar follow the climate of the weather point (coldest-month mean temperature Tcold, from the NASA POWER series):

| Zone | Tcold | North window | South window | Cultivar |
|---|---|---|---|---|
| cold | < -8 °C | 25-apr..31-may (spring wheat) | 15-oct..30-nov | Hartog |
| temperate | -8..5 °C | 10-oct..15-nov (winter wheat, Alsace) | 1-may..30-jun | Winter Quick |
| subtropical | 5..15 °C | 1-nov..15-dec | 1-may..10-jul | Hartog |
| tropical | ≥ 15 °C | 1-nov..15-dec (coolest months) | 1-may..30-jun | Hartog |

Tropical points and growing seasons with less than 150 mm of rain get a warning (wheat there is usually irrigated: add irrigation to the template). Without weather the zone comes from the latitude. `weather_points.csv` gives each region's zone, Tcold, Twarm and rain. All of it is automatic; the app shows only the start and end dates (step 4), other values can be set with `run --set` (e.g. `sow_start`, `cultivar`, `n_at_sowing`). `legend.csv` says which simulation is which soil and its weight; `apsim.weighted_yield` gives the region's yield after the run. Download the folder with "Download APSIM simulations (.zip)", unzip, open a `.apsimx` in APSIM and press Run.

### Defaults tab and presets

The **Defaults** tab lists every value the soil builder does not take from the data, each editable: the soil defaults (KL, SWCON, initial water...), the management (density, N at sowing, at the end of winter and at Zadok 31/39/40, sowing rule) and all the other settings, step by step (selection of the main soils, PTF, APSIM layers, simulations, Sentinel-2...). Changed values are highlighted; Build soils writes them into the files.

A **preset** is a named set of the model settings: soil defaults, management, PTF, layers and simulations (not the area, the crop mask, the clusters or the Sentinel-2 options). At the top of the Defaults tab: choose a preset and **Apply** (the model settings go back to the defaults, then take the preset's values), **Save as new preset** (the current settings under a new name), **Save** (over the selected preset, when it is yours) and **Delete**. The tab says when the settings no longer match their preset. Built-in presets are read-only; your presets are kept in `presets.json` in the studies folder, so every study there can use them. A preset can also be chosen in step 5 of the sidebar, or with `run STUDY --set preset=<id>`.

**Auto** (the default preset) changes no model setting, but makes the soil constants follow each soil (`soil_params = "auto"`): SWCON by the USDA texture class of each layer (0.25 clay to 0.75 sand); Salb (0.12 to 0.19), CN2Bare (73, 68 for sands) and DiffusConst/DiffusSlope (40/16 clays, 88/35 loams, 250/22 sands) by the top layer's class (APSIM SoilWat guidance); soil C:N by layer = SoilGrids `soc / nitrogen` (kept within 6 to 25; 12 when the nitrogen layer is missing, e.g. a study built before this version). **Fixed** (`soil_params = "fixed"`) gives every soil the same values. A value typed in the Defaults tab always wins over the auto value.

**Winter wheat, France: Yuval Sadeh West / South / Center / North / East** (winter wheat): one preset per soil of Yuval Sadeh's file (Brittany, Toulouse area, Beauce, Hauts-de-France, Burgundy). Each one takes his soil constants for that soil, fixed (SWCON by depth, DiffusConst/DiffusSlope, Salb, soil C:N, FInert, FOM, FBiom, plus U/Cona 6 in summer and 2 in winter and CNCov 0, common to his soils), and the management of his plan that gave the best yield at that site: N 150 at sowing + 100 at Z31 + 50 at Z40 everywhere; Cesario, Early window, 300 plants/m² (West, North), Cesario, Early, 180 (Center), Dekan, Late, 180 (East), Dekan, Mid, 180 (South). For a study close to one of his sites.

**Winter wheat, France: Yuval Sadeh (NASA Harvest)** (winter wheat) keeps the best level of each factor of the France winter-wheat plan made by Yuval Sadeh (NASA Harvest). His whole plan (cultivar × N at sowing × N at Z31 × N at Z40 × sowing window × density, 1 080 simulations) was run in APSIM 2025.11.7927 on his 5 SoilGrids soils (West, South, Center, North, East of France), each with its own NASA POWER weather, over 11 seasons (2014-15 to 2024-25); the best combination gives 8.3 t/ha on average (7.7 to 9.2 t/ha depending on the site):

| Setting | Value | Default without preset |
|---|---|---|
| `cultivar` | Dekan: about as high as Cesario (8.28 vs 8.33 t/ha) but steadier (worst 10 % of seasons 6.4 vs 6.0 t/ha); Accroc has the same APSIM parameters as Cesario | from the climate (Winter Quick) |
| `n_at_sowing`, `n_z31`, `n_z40` | 150 kg N/ha at sowing, 100 at Zadok 31, 50 at Zadok 40 (managers `FertiliseZadokStage31/40`): the top level of each, as yield still rose with N in his plan. 150 kg at sowing is not French practice: see the next preset | 160 at sowing |
| `population` | 300 plants/m² (same yield as 180, slightly steadier) | 250 |
| `sowing_dates` | SowingDate factor with the Early window only (1-oct..25-oct, best of his three): each soil is an APSIM Experiment, runs named `<Region>__<soil>SowingDateEarly`, sowing manager `SowingRule` (the vercye structure) | one window |
| `crop_ll` | `depth`: crop LL = LL15 down to 40 cm, then LL15 + (mid-depth − 40) / 150 × (DUL − LL15), the rule of all Yuval Sadeh's soils | `ll15` |
| `apsim_defaults.KL`, `layers_mm` | his KL (0.06 down to 0.012 at 165 cm) and his 10 layers (4 × 150, 4 × 200, 2 × 300 mm) | APSIM Wheat example KL, 6 SoilGrids layers |
| `indicators_report` | daily `Indicators` report: fAPAR, NDVI proxy, transpiration, soil evaporation, potential ET, PAW, root-zone FASW, degree-days | off |

It also takes the soil constants common to his 5 soils (U/Cona 6 in summer, 2 in winter; CNCov 0); the others follow each soil (Auto). Not taken from his file: one weather file for every region, soils starting at LL15 with no mineral N, the run ending on 30 July.

**Winter wheat, France: French practice (3 N splits)** (winter wheat) follows French winter-wheat practice for any French region: no N at sowing (Nitrates directive), 250 plants/m², and three N splits. The amounts were chosen on the same 5 soils, weathers and seasons (end-of-winter date 15-feb / 1-mar / 15-mar × Z31 80 / 100 / 120 × Z39 40 / 60 × three windows): about 7.0 to 7.2 t/ha on average, close to the French mean yield.

| Setting | Value |
|---|---|
| `n_at_sowing` | 0 |
| `n_tillering`, `tillering_date` | 50 kg N/ha on 15 February (manager `FertiliseTillering`). Given by date, because APSIM Wheat jumps from Zadok ~19 to 30+ in spring (no Zadok 2x stages): a Zadok 25 trigger would fire together with Z31. 15-feb gave the steadiest yields |
| `n_z31`, `n_z39` | 120 at Zadok 31 (first node) and 60 at Zadok 39 (flag leaf), the best levels tested (230 kg N/ha in all) |
| `sowing_dates` | Early 5-oct, Mid 20-oct, Late 5-nov |
| others | cultivar Dekan and the same soil options as the preset above (`crop_ll` depth, his KL and layers, Indicators report) |

`legend.csv` gets a `sowing_level` column and `apsim.weighted_yield` gives one yield per region, year and sowing level. Both presets were built and run in APSIM 2025.11.7927 (the vercye version): sowing dates, dated and Zadok N applications and the Indicators report run.

## SoilGrids on the map

The map panel (left) shows a SoilGrids layer from the ISRIC WMS (property and depth to choose, as on soilgrids.org) and the 250 m Homolosine pixel grid (from zoom 11), each switched on or off.

## Sub-regions as soil clusters (step 3 of the app, "Sub-regions")

With `subregions = "clusters"`, the 250 m soil pixels under the crop are grouped by crop-weighted k-means on their soil % (`subregion_vars`, default clay and sand, over `subregion_horizons`, default 0–30 and 30–100 cm) before the main soils are chosen. With `subregion_scope = "zone"` (default) there are `subregion_k` clusters over the whole mask (k colours), and each region is cut by them into sub-regions; a piece with less than `subregion_min_share` of its region's crop joins the nearest cluster present in that region. With `subregion_scope = "region"`, each region gets its own `subregion_k` clusters and a small cluster is merged into the nearest one. Sub-regions are numbered by increasing topsoil clay (`<region>_C1`, `_C2`…), are not contiguous, and then go through the usual steps: main soils (80 % cover rule), PTF, APSIM nodes, one `.apsimx` and `.met` each. `subregions.csv` gives each one's dominant texture, clay/sand/silt %, crop ha and share of its region (as on the R2 review slide 14); `subregions.geojson` draws them on the map. `legend.csv` carries `parent_region` and `parent_share`, and `apsim.weighted_yield` adds the parent region's yield, weighted by the sub-regions' crop shares.

## Observed LAI from Sentinel-2 (step 11)

**Fetch Sentinel-2 LAI** (in the LAI tab or the box under Build soils, or `python -m soilbuilder lai STUDY`) gets the real LAI curve of every simulated region or cluster, at the same place, between the Start and End of step 5 (`sim_start` / `sim_end`; `lai_start` / `lai_end` win when set; the simulation period when all are auto). The LAI chart opens on that period too, so that it can be compared with the simulated LAI. The method is the one of vercye_ops (LAI, STAC option B):

1. Sentinel-2 L2A scenes are searched on the Microsoft Planetary Computer STAC (`sentinel-2-l2a`) over the region, from the simulation's start to its end (`legend.csv`), with scene cloud cover ≤ `lai_max_cloud` (60 %). Reading is anonymous, signed with a Planetary Computer SAS token.
2. A 20 m UTM grid covers the region. The crop mask of the region is redrawn on it: the region's own mask, the study mask or the RPG parcels, or WorldCover cropland, as in step 03. Only pixels inside the region polygon are kept. For a soil cluster, only pixels on that cluster's 250 m soil cells are kept. For a point, a 50 m buffer is used. The LAI therefore comes from the same fields as the soils.
3. For each day, B3, B4, B5, B6, B7, B8A, B11, B12 and the scene classification (SCL) are read on that grid. Scenes of the same day are mosaicked. A pixel counts when SCL is 4 or 5 (clear vegetation or bare soil). A date is kept when at least `lai_min_valid` (50 %) of the crop pixels are clear.
4. The LAI comes from the SNAP S2ToolBox / LEAF neural network (Weiss & Baret 2016, 20 m model, as in vercye). It uses the reflectances plus the view, sun and relative azimuth angles. Baseline ≥ 04.00 offset is applied. `lai_crop_adjust` optionally applies the vercye wheat or maize correction.
5. Outputs in `lai/`:
   - `lai_obs.csv`: kept dates, with median, mean, p25 and p75 of the crop pixels.
   - `lai_dates.csv`: every date, with clear fraction, tiles and cloud.
   - `lai_log.json`.

The `.apsimx` of step 10 carry a daily report **DailyLAI** (`[Clock].Today`, `[Wheat].LAI`, Zadok stage). After running them in APSIM, use **Compare with APSIM output (.db)** to upload the `.db` files, or run `compare-lai STUDY --db …`. The simulated LAI is weighted by each soil's crop share (`weight_used`) to give one curve per region, matched to the observed dates. This writes `lai_sim.csv`, `lai_compare.csv` and `lai_metrics.csv` (RMSE, bias, r, observed and simulated peak). The **LAI** tab draws both curves, with the observed p25–p75 range. Settings, with `run --set`: `lai_start`, `lai_end` (`auto` uses the simulation period), `lai_max_cloud`, `lai_min_valid`, `lai_resolution`, `lai_crop_adjust`, `lai_workers`, `lai_daily_report` (DailyLAI report in the `.apsimx`, on by default) and `lai_at_build` (fetch the LAI at the end of Build soils, off by default because it adds a few minutes). A region with no crop pixel under the mask (for example WorldCover missing the fields) uses the whole region, and one with fewer than 25 crop pixels gets a warning. For wheat alone, give the RPG wheat parcels as the mask: WorldCover keeps every crop, so near Colmar the mean curve peaks with maize in July. Expect about 40 Sentinel-2 dates per year per region. Measured on a MacBook: 4 clusters near Colmar over 4 seasons (576 dates) took 42 min, and 4 points took 22 min. Narrow `lai_start`/`lai_end` to go faster. The Planetary Computer token is renewed before it expires (about 15 min), and dates that cannot be read are reported as a warning. Contains modified Copernicus Sentinel data.

## Observed yields (tab Yield)

**Fetch observed yields** (tab Yield, once the `.db` files are in) compares APSIM with real life. The source depends on where the regions are (setting `observed_source`, `auto` by default):

| Where | Source | Unit | Years |
|---|---|---|---|
| France | Agreste, Statistique agricole annuelle, séries longues départementales | département | 2010 → last year (last one provisional) |
| EU / EFTA | Eurostat `apro_cpshr` (GISCO NUTS 2021 polygons) | NUTS 2 region | to the last year published |
| Elsewhere, wheat and maize | CY-Bench (Zenodo 17279151): national statistics offices harmonised (US NASS, Brazil, India, China, Argentina, Australia, Mexico, Africa via FEWS NET…) | subnational unit | depends on the country, up to about 2020-2023 |
| Anywhere | FAOSTAT QCL | country | 1961 → about two years ago |

`auto` takes, for each region, the first source of the list that has it. A region's observed yield is the yield of the administrative units under it, weighted by the share of each unit inside the region and by the unit's crop area that year (a point takes the unit that holds it). CY-Bench units are found by their centroid (inside the region, else the nearest one within 150 km). The whole area is the regions weighted by their crop area under the mask. For "All wheat", soft and durum wheat are added (production / area). The series go to `yield/observed_input.csv`, with a `source` column.

The **5-year mean** of a year is the mean of the 5 previous observed years of the same zone (Agreste's *moyenne quinquennale*). The tab shows, for each year, observed and simulated against it, and for each zone: RMSE of the 5-year mean used as a forecast, **skill vs 5-yr** = 1 − RMSE(APSIM) / RMSE(5-year mean) (above 0, APSIM tells more about the year than the 5-year mean) and **same direction** (years that APSIM puts on the same side of the 5-year mean as reality). On the chart, observed yields are black dots and the 5-year mean a dashed tick.

Downloads are cached in `~/.cache/soilbuilder/observed` and shared by every study: the Agreste zip (7 MB), the NUTS 2 polygons, the CY-Bench centroids (0.3 MB) and only the yield CSV of the country from the 6 GB CY-Bench archive (read with HTTP range requests), the FAOSTAT crops file (about 35 MB, once). The Agreste server does not send its intermediate certificate: the public HARICA "GEANT TLS RSA 1" certificate is shipped in `soilbuilder/data/` and checked by its SHA-256 fingerprint before use. If Agreste refuses the automatic download, download the zip from [the SAA séries longues page](https://agreste.agriculture.gouv.fr/agreste-web/disaron/SAA-SeriesLongues/detail/) and drop it on the Yield tab.

## Licence, data and citations

The code is released under the [MIT licence](LICENSE): anyone may use, copy, modify and redistribute it, keeping the copyright notice. The data the app downloads keep their own terms:

| Data | Provider | Terms |
|---|---|---|
| SoilGrids 2.0 (250 m soil properties) | ISRIC – World Soil Information | CC-BY 4.0: cite Poggio et al. (2021), *SOIL* 7, 217–240 |
| Natural Earth 1:50m countries (country detection) | Natural Earth | public domain |
| RPG (Registre Parcellaire Graphique), IGN Géoplateforme / API Carto | IGN, ASP | Licence Ouverte Etalab 2.0: cite "IGN – RPG" |
| ESA WorldCereal 10 m 2021 v100 (crop mask outside France), read through Terrascope (STAC + TiTiler) | ESA WorldCereal consortium | CC-BY 4.0: cite Van Tricht et al. (2023), ESSD 15, 5491–5515, doi:10.5194/essd-15-5491-2023 |
| ESA WorldCover 10 m (crop mask fallback), read through Microsoft Planetary Computer | ESA | CC-BY 4.0: cite "© ESA WorldCover project / contains modified Copernicus Sentinel data" |
| NASA POWER daily weather | NASA Langley Research Center | Free use; acknowledge the NASA POWER project |
| euptf2 R package (euptfv2 PTFs) | Szabó et al. (2021), *Geosci. Model Dev.* 14, 151–175 | See the package's own licence |
| ApsimX Wheat example (default template) | APSIM Initiative | APSIM licence terms |
| Agreste, Statistique agricole annuelle (observed yields, France) | Ministère de l'Agriculture, SSP | Licence Ouverte 2.0: cite "Source : Agreste" |
| Eurostat apro_cpshr, GISCO NUTS polygons (observed yields, EU) | Eurostat | CC BY 4.0: cite "Source: Eurostat"; "© EuroGeographics for the administrative boundaries" |
| CY-Bench (observed yields, world) | AgML / WUR, Zenodo 17279151 | CC BY 4.0: cite Paudel et al., ESSD 18, 3997 (2026) |
| FAOSTAT crops and livestock products (observed yields, national) | FAO | CC BY 4.0: cite "FAO. FAOSTAT" |
