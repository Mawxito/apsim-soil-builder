"""Tests on real French regions, with the real data (SoilGrids, RPG through the IGN API, WorldCover, NASA POWER).

They need the internet and take a few minutes each.  Run:  pytest -q          (all)
                                                           pytest -q -k alsace  (one region)
A test is skipped, not failed, when ISRIC or IGN cannot be reached. Studies are written to tests/out/<name>
(kept after the run, to open them in the app: python -m soilbuilder serve --studies tests/out).

Regions:
  * Alsace, the 5 small regions of the RRP notice, with Mathias's 10 m wheat mask: must reproduce the
    pipeline-alsace-2 reference (wheat ha per region, main soils, HYPRES water capacity);
  * Alsace again with the RPG soft-wheat fields from the API instead of the mask;
  * Beauce (Chartres), Picardie (Santerre), Lorraine (Lunéville), Lauragais (durum wheat): RPG mask from
    the API, 250 m clusters, APSIM files, the expected soils of each region;
  * Baden (Germany, across the Rhine): no parcel API there, so WorldCereal winter cereals are used (and only
    the WorldCereal groups can be chosen); Kansas for maize and the winter-cultivar restriction.
"""
from __future__ import annotations

import json
import shutil
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from soilbuilder import parcels
from soilbuilder.pipeline import Study

DATA = Path(__file__).parent / "data"
OUT = Path(__file__).parent / "out"


def _reachable(url):
    import requests
    try:
        return requests.head(url, timeout=15, allow_redirects=True).status_code < 500
    except Exception:  # noqa: BLE001
        return False


@pytest.fixture(scope="session")
def online():
    if not _reachable("https://files.isric.org/soilgrids/latest/data/"):
        pytest.skip("ISRIC SoilGrids unreachable")
    return True


@pytest.fixture(scope="session")
def ign(online):
    if not _reachable("https://data.geopf.fr/wfs/ows?SERVICE=WFS&REQUEST=GetCapabilities"):
        pytest.skip("IGN Geoplateforme unreachable")
    return True


def study(name, box=None, regions=None, **settings) -> Study:
    """New study in tests/out/<name>: a lon/lat box (one region) or a regions file."""
    folder = OUT / name
    shutil.rmtree(folder, ignore_errors=True)
    st = Study.open(folder)
    if box:
        x0, y0, x1, y1 = box
        st.set_regions({"type": "FeatureCollection", "features": [{"type": "Feature", "properties": {"region": name},
                        "geometry": {"type": "Polygon", "coordinates": [[[x0, y0], [x1, y0], [x1, y1], [x0, y1],
                                                                         [x0, y0]]]}}]}, "region")
    else:
        st.set_regions(str(regions), "region")
    st.settings.update(settings)
    st.save()
    return st


def box_km2(box):
    x0, y0, x1, y1 = box
    return (x1 - x0) * 111.32 * np.cos(np.radians((y0 + y1) / 2)) * (y1 - y0) * 110.57


def checks_ok(st):
    rep = json.loads(st.p("apsim", "checks.json").read_text())
    assert rep and all(r["status"] != "ERROR" for r in rep), [r for r in rep if r["status"] == "ERROR"]


def paw(st):
    """Profile water capacity (mm) of each kept soil with its region and class, per PTF."""
    sel = pd.read_csv(st.p("soils_by_region.csv"))
    p = pd.read_csv(st.p("paw_by_ptf.csv"), index_col=0)
    return sel[sel.kept].merge(p, left_on="soil_id", right_index=True)


# ------------------------------------------------------------------ Alsace: reference reproduction
def test_alsace_reproduces_reference(online):
    """Same regions and wheat mask as pipeline-alsace-2: same wheat area, main soils and HYPRES PAW."""
    st = study("alsace_rrp", regions=DATA / "alsace_rrp_regions.geojson", country="FR")
    st.mask_file = str((DATA / "alsace_wheat_10m.tif").resolve())
    st.save()
    st.run(upto=9)
    ref = pd.read_csv(DATA / "alsace_reference_wheat_by_region.csv").set_index("region")
    got = pd.read_csv(st.p("crop_check.csv")).set_index("region")
    for reg, r in ref.iterrows():
        assert got.loc[reg, "crop_ha_soilgrid"] == pytest.approx(r.wheat_ha_soilgrid, rel=0.02, abs=2), reg
    # same dominant soil per region
    ref_s = pd.read_csv(DATA / "alsace_reference_soils.csv")
    sel = pd.read_csv(st.p("soils_by_region.csv"))
    for reg in ["Collines de loess", "Plaine de l'Ill et du Rhin", "Collines sous-vosgiennes"]:
        top_ref = ref_s[(ref_s.region == reg) & (ref_s["rank"] == 1)].soil_class.iloc[0]
        top = sel[sel.region == reg].sort_values("crop_ha", ascending=False).soil_class.iloc[0]
        assert top == top_ref, (reg, top, top_ref)
    # HYPRES profile PAW of the main soils within 15 mm of the reference
    ref_p = pd.read_csv(DATA / "alsace_reference_paw_mm.csv").merge(
        ref_s[["soil_id", "soil_class"]], on="soil_id")
    mine = paw(st)
    both = mine.merge(ref_p.rename(columns={"hypres": "hypres_ref"}), on=["region", "soil_class"])
    assert len(both) >= 5
    gap = (both.hypres_1999 - both.hypres_ref).abs()
    assert gap.max() <= 15, both[["region", "soil_class", "hypres_1999", "hypres_ref"]]
    assert "Massif vosgien" not in set(sel[sel.kept].region)
    checks_ok(st)


def test_alsace_rpg_wheat_from_api(ign):
    """The RPG soft-wheat fields from the API give the same order of wheat area as Mathias's mask."""
    st = study("alsace_rpg", regions=DATA / "alsace_rrp_regions.geojson", country="FR", crop_type="wheat")
    info = st.generate_mask()
    assert info["source"]["kind"] == "rpg" and info["rpg"]["parcels"] > 1000, info
    assert not [w for w in info["warnings"] if "not conserved" in w]
    ref = pd.read_csv(DATA / "alsace_reference_wheat_by_region.csv").set_index("region")
    got = pd.read_csv(st.p("crop_check.csv")).set_index("region")
    for reg in ["Collines de loess", "Plaine de l'Ill et du Rhin", "Jura alsacien et Alsace Bossue"]:
        ratio = got.loc[reg, "crop_ha_soilgrid"] / ref.loc[reg, "wheat_ha_soilgrid"]
        assert 0.5 < ratio < 1.6, (reg, ratio)
    assert got.loc["Collines de loess", "crop_ha_soilgrid"] == got.crop_ha_soilgrid.max()   # the wheat belt
    assert got.loc["Massif vosgien", "crop_ha_soilgrid"] < 30


# ------------------------------------------------------------------ other French regions, RPG from the API
BEAUCE = (1.35, 48.30, 1.55, 48.42)        # south-east of Chartres, open field wheat
SANTERRE = (2.62, 49.78, 2.82, 49.90)      # Picardie, deep loess
LUNEVILLE = (6.45, 48.55, 6.55, 48.62)     # Lorraine, clay plateau
LAURAGAIS = (1.85, 43.25, 2.05, 43.38)     # Castelnaudary, durum wheat on clay "terreforts"


def test_beauce_wheat_mask_and_clusters(ign):
    st = study("beauce", BEAUCE, crop_type="wheat")
    assert st.mask_source()["country"] == "FR" and st.mask_source()["kind"] == "rpg"
    info = st.generate_mask()
    share = info["crop_ha"] / (box_km2(BEAUCE) * 100)
    assert 0.15 < share < 0.6, share                       # Beauce: a quarter to a half in wheat
    cells = st.crop_cells()
    assert len(cells["features"]) > 500 and 6.0 < cells["cell_ha"] < 6.6          # 250 m SoilGrids cells
    r = st.generate_clusters(3)
    assert len(r["clusters"]) == 3 and r["mask_share"] >= 0.70           # at least 70 % of the mask partitioned
    assert sum(c["crop_ha"] for c in r["clusters"]) == pytest.approx(info["crop_ha"], rel=0.05)
    gj = json.loads(st.p("subregions.geojson").read_text())
    assert {f["properties"]["region"] for f in gj["features"]} == {c["region"] for c in r["clusters"]}
    from soilbuilder import figures
    for png in (figures.mask_figure(st), figures.clusters_figure(st)):
        assert png[:8] == b"\x89PNG\r\n\x1a\n" and len(png) > 50_000
    st.run(upto=9)
    checks_ok(st)
    sel = pd.read_csv(st.p("soils_by_region.csv"))
    assert sel[sel.kept].soil_class.str.contains("silt|loam").all()                # limons de Beauce


def test_santerre_wheat_and_maize(ign):
    wheat = study("santerre_wheat", SANTERRE, crop_type="wheat").generate_mask()
    maize = study("santerre_maize", SANTERRE, crop_type="maize").generate_mask()
    assert wheat["crop_ha"] > 3 * maize["crop_ha"] > 0       # Picardie: far more wheat than maize
    assert maize["source"]["crop"]["apsim"] == "Maize"


def test_luneville_full_build(ign):
    """Small Lorraine area, every step to the ready-to-run .apsimx with its weather and DailyLAI report."""
    st = study("luneville", LUNEVILLE, crop_type="wheat")
    st.generate_mask()
    log = st.run()
    checks_ok(st)
    sim = st.p("apsimx", "simulations")
    leg = pd.read_csv(sim / "legend.csv")
    assert len(leg) >= 1 and (sim / "luneville.met").exists()
    doc = (sim / "luneville.apsimx").read_text()
    assert "DailyLAI" in doc and "Winter Quick" in doc                   # temperate: winter wheat
    assert log["steps"]["10 weather + simulations"]["met"] == 1
    # every input of the .apsimx is either deduced from the data or a (editable) default
    inp = st.apsim_inputs()
    deduced = {r["parameter"] for r in inp["rows"] if r["group"] == "deduced"}
    assert {"LL15", "DUL", "SAT", "KS", "BD", "Carbon", "FileName", "StartDate"} <= deduced
    assert {"KL", "SWCON", "CN2Bare"} <= {r["parameter"] for r in inp["rows"] if r["group"] == "default"}
    st.set_defaults({"SWCON": 0.45, "population": 220})
    st.run()
    doc = (sim / "luneville.apsimx").read_text()
    import re
    assert re.search(r'"SWCON": \[\s*0\.45', doc) and re.search(r'"Population",\s*"Value": "220\.0"', doc)
    st.set_defaults(reset=True)

def test_lauragais_durum_on_clay(ign):
    st = study("lauragais", LAURAGAIS, crop_type="durum")
    info = st.generate_mask()
    assert info["rpg"]["parcels"] > 20 and info["source"]["crop"]["codes"] == ["BDH", "BDP"]
    st.run(upto=4)
    prof = pd.read_csv(st.p("soil_profiles.csv"))
    top = prof[prof.depth.isin(["0-5cm", "5-15cm", "15-30cm"]) & (prof.property == "clay")]
    assert top["median"].mean() > 25                                          # terreforts: clay soils


def test_jura_department_as_area(ign):
    """Area = an administrative unit picked by name (geoBoundaries ADM2 = French departments)."""
    names = set(parcels.admin_units("FR", 2).name)
    assert {"Jura", "Doubs", "Bas-Rhin", "Haut-Rhin"} <= names
    a = parcels.admin_units("FR", 2)
    shutil.rmtree(OUT / "jura", ignore_errors=True)
    st = Study.open(OUT / "jura")
    st.set_regions(json.loads(a[a.name == "Jura"].rename(columns={"name": "region"}).to_json()), "region")
    st.settings.update(dict(crop_type="wheat", margin_km=1.0))
    st.save()
    info = st.generate_mask()
    assert info["source"]["kind"] == "rpg" and info["crop_ha"] > 1000      # Jura: wheat in the Bresse/plain


# ------------------------------------------------------------------ outside France: WorldCereal
@pytest.fixture(scope="session")
def terrascope(online):
    if not _reachable("https://stac.terrascope.be/collections"):
        pytest.skip("Terrascope (WorldCereal) unreachable")
    return True


def test_baden_uses_worldcereal(terrascope):
    box = (7.70, 48.00, 7.85, 48.10)                                     # Germany, east of the Rhine
    st = study("baden", box, crop_type="wheat")
    src = st.mask_source()
    assert src["country"] == "DE" and src["kind"] == "worldcereal" and src["product"] == "wintercereals"
    assert src["replaced"] == "wheat" and set(src["allowed"]) <= set(parcels.WORLDCEREAL_CROPS)
    assert list(src["cultivars"]) == ["winter"]                         # winter cereals at 48 N: winter types only
    info = st.generate_mask()
    assert st.settings.crop_type == "winter_cereals"
    assert info["crop_ha"] > 100
    assert not [w for w in info["warnings"] if "WorldCereal unavailable" in w], info["warnings"]
    chk = pd.read_csv(st.p("crop_check.csv"))
    assert chk.mask_origin.iloc[0] == "worldcereal:wintercereals"
    assert abs(chk.rel_error_pct.iloc[0]) < 1


def test_rhine_border_two_zones(terrascope):
    """A box across the Rhine touches two WorldCereal zones (46172 Alsace, 22190 Baden): both are read."""
    from shapely.geometry import box
    from soilbuilder import worldcereal
    z = worldcereal.zones(box(7.5, 48.2, 7.9, 48.5))
    assert z and len(z) >= 2 and all(x["wintercereals"] and x["maize"] for x in z)


def test_kansas_maize_worldcereal(terrascope):
    box = (-97.60, 38.00, -97.50, 38.08)                                 # Kansas: maize and winter wheat
    st = study("kansas_maize", box, crop_type="maize")
    src = st.mask_source()
    assert src["kind"] == "worldcereal" and src["product"] == "maize" and not src["cultivars"]
    assert "spring_cereals" in src["allowed"]                            # zone 46173 has spring cereals
    info = st.generate_mask()
    assert info["crop_ha"] > 10, info


def test_country_detection():
    """Country from the location, on the Natural Earth borders (Colmar is in France, Freiburg in Germany)."""
    assert parcels.country_of(7.36, 48.08) == "FR" and parcels.country_of(7.85, 48.0) == "DE"
    assert parcels.source_for("FR", "wheat")["kind"] == "rpg"
    assert parcels.source_for("FR", "cropland")["kind"] == "worldcover"
    assert parcels.source_for("US", "wheat")["kind"] == "worldcereal"
    assert parcels.source_for("US", "rapeseed")["crop_key"] == "cropland"     # no WorldCereal rapeseed layer
