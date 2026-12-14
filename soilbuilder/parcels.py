"""Where to find a crop mask, by country / continent and crop.

The user picks a country (or a continent) and a crop. The best open source for that pair is used:
  * France: the Registre Parcellaire Graphique (RPG, farmers' CAP declarations, one polygon per field with its
    crop code) through the free IGN Geoplateforme WFS (``data.geopf.fr/wfs``, layers RPG.LATEST / RPG.<year>
    :parcelles_graphiques, GeoJSON, no key, several codes per request, 5000 fields per page), with IGN API Carto
    (``apicarto.ign.fr/api/rpg/v2``, 2015-2024, one code per request, 1000 per page) as a second route. Fields of the chosen crop's codes are saved as a GeoPackage and used as
    a parcel mask (column code_cultu), exactly like a downloaded RPG file in the Alsace pipeline.
  * Anywhere else: ESA WorldCereal 10 m 2021 (worldcereal.py), which isolates only four crop groups: winter
    cereals (wheat + barley + rye together), spring cereals (some northern zones only), maize and all temporary
    crops. Only those groups can be chosen there (see WORLDCEREAL_CROPS and the annex data/worldcereal_annex.md).
  * If WorldCereal is unreachable: ESA WorldCover 10 m cropland (class 40, all crops) from Microsoft Planetary
    Computer.
Whatever the source, step 03 brings the mask onto the native SoilGrids 250 m grid (crop hectares per soil
pixel), and the clusters of step 04 are made of those same 250 m pixels: one resolution for everything.
"""
from __future__ import annotations

import datetime as dt
import json
import math
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Callable

APICARTO_RPG = "https://apicarto.ign.fr/api/rpg/v2"
GEOPF_WFS = "https://data.geopf.fr/wfs/ows"
RPG_WFS_LAYER = "RPG.{year}:parcelles_graphiques"   # year = LATEST or 2015..2024
WFS_PAGE = 5000
PAGE = 1000            # API Carto page size
TILE_DEG = 0.05        # query tiles (~4 x 5 km): API Carto answers small geometries fast

# crop key -> (label, APSIM crop model, RPG crop codes (code_cultu, PAC nomenclature))
CROPS = {
    "wheat": ("Soft wheat (blé tendre)", "Wheat", ["BTH", "BTP"]),
    "durum": ("Durum wheat (blé dur)", "Wheat", ["BDH", "BDP"]),
    "wheat_all": ("All wheat (soft + durum)", "Wheat", ["BTH", "BTP", "BDH", "BDP"]),
    "barley": ("Barley (orge)", "Barley", ["ORH", "ORP"]),
    "maize": ("Maize (maïs grain + ensilage)", "Maize", ["MIS"]),
    "rapeseed": ("Rapeseed (colza)", "Canola", ["CZH", "CZP"]),
    "sunflower": ("Sunflower (tournesol)", "Sunflower", ["TRN"]),
    "soybean": ("Soybean (soja)", "Soybean", ["SOJ"]),
    "potato": ("Potato (pomme de terre)", "Potato", ["PTC", "PTF"]),
    "oats": ("Oats (avoine)", "Oats", ["AVH", "AVP"]),
    "cropland": ("All crops (cropland)", "Wheat", []),
    # WorldCereal groups (outside France): the maps cannot tell wheat from barley or rye
    "winter_cereals": ("Winter cereals (wheat, barley, rye)", "Wheat", []),
    "spring_cereals": ("Spring cereals (wheat, barley, rye)", "Wheat", []),
}

# crop key -> WorldCereal 2021 product (season, product) that isolates it. Only these keys can be chosen where
# the mask comes from WorldCereal; spring cereals only where the agro-ecological zone has that product.
WORLDCEREAL_CROPS = {
    "winter_cereals": ("tc-wintercereals", "wintercereals"),
    "spring_cereals": ("tc-springcereals", "springcereals"),
    "maize": ("tc-maize-main", "maize"),
    "cropland": ("tc-annual", "temporarycrops"),
}
# a crop chosen elsewhere (France, or an older study) -> the WorldCereal group that holds it
WORLDCEREAL_EQUIV = {"wheat": "winter_cereals", "durum": "winter_cereals", "wheat_all": "winter_cereals",
                     "barley": "winter_cereals", "maize": "maize"}
# growth habit the mask implies, used for the sowing window and the cultivars offered (weather.sowing)
CROP_HABIT = {"winter_cereals": "winter", "spring_cereals": "spring"}

# Natural Earth 1:50m admin-0 countries (public domain), simplified to ~1 km: name, continent, outline
_COUNTRIES_FILE = Path(__file__).resolve().parent / "data" / "countries_50m.geojson.gz"
_cache: dict = {}


def countries():
    """GeoDataFrame iso, NAME, CONTINENT, geometry (lon/lat)."""
    if "g" not in _cache:
        import gzip
        import geopandas as gpd
        _cache["g"] = gpd.GeoDataFrame.from_features(json.loads(gzip.decompress(_COUNTRIES_FILE.read_bytes())),
                                                     crs=4326)
    return _cache["g"]


def country_table() -> dict:
    """iso -> {name, continent, bbox} for the country list of the app; continent -> bbox."""
    if "t" not in _cache:
        g = countries()
        g = g[~g.CONTINENT.isin(["Antarctica", "Seven seas (open ocean)"])]
        def main_box(geom):          # bounds of the largest part (France without overseas, US without Alaska)
            parts = list(getattr(geom, "geoms", [geom]))
            return [round(float(v), 2) for v in max(parts, key=lambda q: q.area).bounds]
        ctry = {r.iso: dict(name=r.NAME, continent=r.CONTINENT, bbox=main_box(r.geometry),
                            parcels=PARCEL_SOURCES.get(r.iso)) for r in g.itertuples()}
        cont = {"Europe": [-25.0, 34.0, 45.0, 71.5], "Africa": [-18.0, -35.0, 52.0, 37.5],
                "Asia": [25.0, -11.0, 150.0, 56.0], "North America": [-168.0, 7.0, -52.0, 72.0],
                "South America": [-82.0, -56.0, -34.0, 13.0], "Oceania": [110.0, -48.0, 180.0, 0.0]}
        _cache["t"] = (dict(sorted(ctry.items(), key=lambda kv: kv[1]["name"])), cont)
    return _cache["t"]


# countries with an open parcel API wired in (others: WorldCereal, then WorldCover)
PARCEL_SOURCES = {"FR": "rpg"}


def crop_info(crop_key: str) -> dict:
    label, model, codes = CROPS.get(crop_key, CROPS["wheat"])
    return dict(key=crop_key if crop_key in CROPS else "wheat", label=label, apsim=model, codes=codes)


def source_for(country: str | None, crop_key: str, geom4326=None) -> dict:
    """Which mask source the app will use for this country and crop, and which crops can be chosen there.
    France: RPG parcels (every crop of CROPS). Elsewhere: WorldCereal (WORLDCEREAL_CROPS only; spring cereals
    only if the area's agro-ecological zone has them), WorldCover if the crop has no WorldCereal layer."""
    c = crop_info(crop_key)
    if PARCEL_SOURCES.get((country or "").upper()) == "rpg":
        allowed = [k for k in CROPS if k not in ("winter_cereals", "spring_cereals")]
        if c["codes"]:
            return dict(kind="rpg", label=f"RPG parcels (IGN Géoplateforme), codes {', '.join(c['codes'])}",
                        crop_specific=True, allowed=allowed)
        return dict(kind="worldcover", label="ESA WorldCover 10 m cropland (all crops)", crop_specific=False,
                    allowed=allowed)
    from . import worldcereal
    allowed = list(WORLDCEREAL_CROPS)
    zones = worldcereal.zones(geom4326) if geom4326 is not None else None
    if zones is not None and not any(z["springcereals"] for z in zones):
        allowed.remove("spring_cereals")
    key = c["key"] if c["key"] in allowed else WORLDCEREAL_EQUIV.get(c["key"], "cropland")
    if key not in allowed:
        key = "cropland"
    season, product = WORLDCEREAL_CROPS[key]
    return dict(kind="worldcereal", label=f"ESA WorldCereal 2021 10 m, {product} ({season})",
                crop_specific=key != "cropland", allowed=allowed, crop_key=key, season=season, product=product,
                zones=[z["aez_id"] for z in zones] if zones is not None else None,
                replaced=c["key"] if key != c["key"] else None, annex="/annex/worldcereal")


def country_of(lon: float, lat: float) -> str | None:
    """ISO code of the country holding the point (Natural Earth 1:50m), or the nearest one within ~20 km."""
    from shapely.geometry import Point
    g, p = countries(), Point(lon, lat)
    hit = g[g.contains(p)]
    if len(hit):
        return hit.iso.iloc[0]
    d = g.distance(p)
    return g.iso.loc[d.idxmin()] if d.min() < 0.2 else None


# ------------------------------------------------------------------ France: RPG through API Carto / WFS
def _tiles(geom4326, step=TILE_DEG):
    from shapely.geometry import box
    x0, y0, x1, y1 = geom4326.bounds
    out = []
    for x in [x0 + i * step for i in range(max(1, math.ceil((x1 - x0) / step)))]:
        for y in [y0 + j * step for j in range(max(1, math.ceil((y1 - y0) / step)))]:
            t = box(x, y, min(x + step, x1), min(y + step, y1)).intersection(geom4326)
            if not t.is_empty and t.area > 0:
                out.append(t.envelope if t.geom_type != "Polygon" else t.simplify(1e-4))
    return out


def _get(url, params, tries=4, timeout=120):
    import requests
    err = None
    for k in range(tries):
        try:
            r = requests.get(url, params=params, timeout=timeout)
            if r.status_code == 200:
                return r.json()
            err = f"HTTP {r.status_code}: {r.text[:200]}"
            if r.status_code in (400, 404):
                break
        except Exception as e:  # noqa: BLE001
            err = str(e)
        time.sleep(2 * (k + 1))
    raise RuntimeError(err)


def _apicarto_tile(tile, year, code):
    from shapely.geometry import mapping
    feats, start = [], 0
    while True:
        js = _get(APICARTO_RPG, dict(annee=year, code_cultu=code, geom=json.dumps(mapping(tile)),
                                     _start=start, _limit=PAGE))
        page = js.get("features", [])
        feats += page
        total = js.get("totalFeatures") or js.get("numberMatched") or len(feats)
        start += PAGE
        if not page or start >= total:
            return feats


def rpg_years(today: dt.date | None = None) -> list[int]:
    y = min((today or dt.date.today()).year - 1, 2024)        # API Carto: 2015-2024 (probed 2026-12)
    return list(range(y, 2014, -1))


def fetch_rpg(geom4326, codes: list[str], out_path: Path, year="latest", progress: Callable | None = None) -> dict:
    """Fields of the given crop codes inside the geometry (lon/lat shapely), saved as a GeoPackage (column
    code_cultu). IGN WFS first (fast, all codes at once), API Carto if the WFS fails."""
    prog = progress or (lambda m, f: None)
    try:
        return _fetch_rpg_wfs(geom4326, codes, out_path, year, prog)
    except Exception as e:  # noqa: BLE001
        prog(f"RPG WFS failed ({str(e)[:80]}), trying API Carto", 0)
        return _fetch_rpg_apicarto(geom4326, codes, out_path, year, prog, why=e)


def _save(gdf, geom4326, out_path):
    import geopandas as gpd
    if len(gdf):
        gdf = gdf[gdf.intersects(geom4326)]
        key = next((c for c in ("id_parcel", "num_parcel") if c in gdf), None)
        gdf = gdf.drop_duplicates(key) if key else gdf[~gdf.geometry.to_wkb().duplicated()]
    else:
        gdf = gpd.GeoDataFrame({"code_cultu": []}, geometry=[], crs=4326)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    gdf.to_file(out_path, driver="GPKG")
    return gdf


def _fetch_rpg_wfs(geom4326, codes, out_path, year, prog):
    """IGN Geoplateforme WFS: BBOX in lon,lat order (EPSG:4326), CQL code_cultu IN (...), paged by 5000."""
    import geopandas as gpd
    layer = RPG_WFS_LAYER.format(year="LATEST" if str(year) == "latest" else int(year))
    x0, y0, x1, y1 = geom4326.bounds
    codes_sql = ",".join(f"'{c}'" for c in codes)
    feats, start = [], 0
    while True:
        js = _get(GEOPF_WFS, dict(SERVICE="WFS", VERSION="2.0.0", REQUEST="GetFeature", TYPENAMES=layer,
                                  OUTPUTFORMAT="application/json", SRSNAME="EPSG:4326", COUNT=WFS_PAGE,
                                  STARTINDEX=start, CQL_FILTER=f"code_cultu IN ({codes_sql}) AND "
                                                               f"BBOX(geom,{x0},{y0},{x1},{y1},'EPSG:4326')"))
        page = js.get("features", [])
        feats += page
        matched = js.get("numberMatched") or js.get("totalFeatures")
        prog(f"RPG {layer}: {len(feats)} fields" + (f" of {matched}" if matched else ""),
             len(feats) / matched if isinstance(matched, int) and matched else 0.5)
        if len(page) < WFS_PAGE:
            break
        start += WFS_PAGE
    gdf = gpd.GeoDataFrame.from_features(feats, crs=4326) if feats else gpd.GeoDataFrame(geometry=[], crs=4326)
    gdf = _save(gdf, geom4326, out_path)
    return dict(source=f"IGN Geoplateforme WFS {layer}", year=str(year), codes=codes, parcels=int(len(gdf)),
                path=str(out_path))


def _fetch_rpg_apicarto(geom4326, codes, out_path, year="latest", prog=None, why=None, workers: int = 4) -> dict:
    """API Carto RPG v2 (2015-2024), one code and one ~5 km tile per request, paged by 1000."""
    import geopandas as gpd
    from shapely.geometry import mapping
    tiles = _tiles(geom4326)
    years = rpg_years() if str(year) == "latest" else [int(year)]
    last_err = why
    for y in years:
        try:            # does the API know this year? (one small request; it serves 2015-2024)
            _get(APICARTO_RPG, dict(annee=y, code_cultu=codes[0], geom=json.dumps(mapping(tiles[0])), _limit=1),
                 tries=2)
        except RuntimeError as e:
            last_err = e
            continue
        jobs = [(t, c) for t in tiles for c in codes]
        done, feats = [0], []

        def one(tc):
            f = _apicarto_tile(tc[0], y, tc[1])
            done[0] += 1
            prog(f"RPG {y} (API Carto): {done[0]}/{len(jobs)} requests", done[0] / len(jobs))
            return f
        with ThreadPoolExecutor(workers) as ex:
            for f in ex.map(one, jobs):
                feats += f
        gdf = gpd.GeoDataFrame.from_features(feats, crs=4326) if feats else gpd.GeoDataFrame(geometry=[], crs=4326)
        gdf = _save(gdf, geom4326, out_path)
        return dict(source="IGN API Carto RPG v2", year=y, codes=codes, parcels=int(len(gdf)),
                    requests=len(jobs), path=str(out_path))
    raise RuntimeError(f"RPG unavailable (WFS: {why}; API Carto: {last_err})")


# ------------------------------------------------------------------ administrative units, whole world
GEOBOUNDARIES = "https://www.geoboundaries.org/api/current/gbOpen/{iso3}/ADM{level}/"
ADMIN_LEVELS = {1: "Regions / states / provinces (ADM1)", 2: "Departments / counties / districts (ADM2)",
                3: "Sub-districts (ADM3)"}
CACHE = Path.home() / ".cache" / "soilbuilder" / "geoboundaries"


def admin_units(country: str, level: int = 1):
    """GeoDataFrame (name, geometry lon/lat) of a country's administrative units from geoBoundaries (open,
    CC-BY 4.0, whole world; France ADM1 = régions, ADM2 = départements). Cached on disk after the first call."""
    import geopandas as gpd
    import requests
    g = countries()
    row = g[g.iso == country.upper()]
    if row.empty:
        raise ValueError(f"unknown country '{country}'")
    iso3 = row.iso3.iloc[0]
    f = CACHE / f"{iso3}_ADM{int(level)}.geojson"
    if not f.exists():
        meta = requests.get(GEOBOUNDARIES.format(iso3=iso3, level=int(level)), timeout=60)
        if meta.status_code != 200:
            raise ValueError(f"no ADM{level} boundaries for {row.NAME.iloc[0]} on geoBoundaries")
        js = meta.json()
        js = js[0] if isinstance(js, list) else js
        url = js.get("simplifiedGeometryGeoJSON") or js["gjDownloadURL"]
        r = requests.get(url, timeout=300)
        r.raise_for_status()
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_bytes(r.content)
    a = gpd.read_file(f).to_crs(4326)
    name = next(c for c in ("shapeName", "name", "NAME") if c in a)
    a = a.rename(columns={name: "name"})[["name", "geometry"]]
    a["geometry"] = a.geometry.make_valid()
    return a.dissolve("name", as_index=False).sort_values("name").reset_index(drop=True)
