"""Observed yields (observed.py) and the 5-year mean comparison of the Yield tab, offline: every source is replaced
by a small file in the same format (SAA workbook, Eurostat JSON-stat, CY-Bench CSV + centroids, FAOSTAT CSV)."""
from __future__ import annotations

import json
import zipfile

import geopandas as gpd
import numpy as np
import pandas as pd
import pytest
from shapely.geometry import Point, box

from soilbuilder import observed as O
from soilbuilder import yields as Y


@pytest.fixture(autouse=True)
def cache(tmp_path, monkeypatch):
    monkeypatch.setattr(O, "CACHE", tmp_path / "cache")
    (tmp_path / "cache").mkdir()
    return tmp_path / "cache"


def saa_zip(cache):
    """Agreste SAA 'séries longues' in its own layout: 5 title rows, then LIB_REG2, LIB_DEP, LIB_SAA,
    STATUT_QUALITE, SURF_<y>..., REND_<y>..., PROD_<y>... (ha, q/ha, q)."""
    years = range(2015, 2026)
    rows = []
    for dep, base in (("067 - Bas-Rhin", 75), ("068 - Haut-Rhin", 80)):
        for lab, k in (("01 - Blé tendre d'hiver et épeautre", 1.0), ("03 - Total blé tendre", 1.0),
                       ("04 - Blé dur d'hiver", 0.8), ("06 - Total blé dur", 0.8)):
            r = {"LIB_REG2": "44 - Grand Est", "LIB_DEP": dep, "LIB_SAA": lab, "STATUT_QUALITE": "A"}
            area = 1000 if "dur" in lab else 30000
            for i, y in enumerate(years):
                q = base * k + (i % 3) * 5
                r[f"SURF_{y}"], r[f"REND_{y}"], r[f"PROD_{y}"] = area, q, area * q
            rows.append(r)
    df = pd.DataFrame(rows)
    x = cache / "SAA_donnees_departementales.xlsx"
    with pd.ExcelWriter(x) as w:
        pd.DataFrame([["Statistique agricole annuelle"], [""], ["Unités : ha, q/ha, q"], [""], [""]]).to_excel(
            w, sheet_name="COP", header=False, index=False)
        df.to_excel(w, sheet_name="COP", startrow=5, index=False)
    z = cache / "SAA-SeriesLongues-2010-2025_DonneesProvisoires-DepartementalesRegionales.zip"
    with zipfile.ZipFile(z, "w") as zz:
        zz.write(x, "SAA_2010-2025_donnees_departementales.xlsx")
    x.unlink()
    return z


def deps(country="FR", level=2):
    return gpd.GeoDataFrame(dict(name=["Bas-Rhin", "Haut-Rhin"]), crs=4326,
                            geometry=[box(7.0, 48.3, 8.2, 49.1), box(6.8, 47.4, 7.6, 48.3)])


def test_saa_reader_total_and_sum(cache):
    z = saa_zip(cache)
    d, notes = O.read_saa(z, "wheat")
    assert "Total blé tendre" in notes[0]
    bas = d[(d.unit == "67") & (d.year == 2015)].iloc[0]
    assert bas.yield_t_ha == pytest.approx(7.5) and bas.area_ha == 30000
    a, _ = O.read_saa(z, "wheat_all")                  # soft + durum: production / area of both
    b = a[(a.unit == "67") & (a.year == 2015)].iloc[0]
    assert b.area_ha == 31000 and b.yield_t_ha == pytest.approx((30000 * 75 + 1000 * 60) / 31000 / 10)


def test_fetch_agreste_regions_and_whole_area(cache, monkeypatch):
    saa_zip(cache)
    regs = gpd.GeoDataFrame(dict(region=["Bas-Rhin", "Haut-Rhin"]), crs=4326,
                            geometry=[box(7.2, 48.4, 8.0, 49.0), box(7.0, 47.5, 7.5, 48.2)])
    s, notes = O.fetch(regs, "wheat", "auto", admin_units=deps)
    assert set(s.source) == {O.LABEL["agreste"]} and len(s) == 2 * 11
    v = s[(s.region == "Haut-Rhin") & (s.year == 2016)].yield_t_ha.iloc[0]
    assert v == pytest.approx(8.5)
    z = O.whole_area(s, {"Bas-Rhin": 30000, "Haut-Rhin": 10000}, Y.ZONE)
    assert z[z.year == 2015].yield_t_ha.iloc[0] == pytest.approx((7.5 * 3 + 8.0) / 4)


def test_region_over_two_departments_is_area_weighted():
    stats = pd.DataFrame(dict(unit=["A", "B"], unit_name=["A", "B"], year=[2020, 2020], yield_t_ha=[6.0, 9.0],
                              area_ha=[1000.0, 3000.0]))
    units = gpd.GeoDataFrame(dict(unit=["A", "B"]), crs=4326, geometry=[box(0, 0, 1, 1), box(1, 0, 2, 1)])
    reg = gpd.GeoDataFrame(dict(region=["R"]), crs=4326, geometry=[box(0.5, 0, 1.5, 1)])  # half of each
    w = O.overlap_weights(reg, units)
    assert sorted(w.share.round(2)) == [0.5, 0.5]
    r = O.regional_series(stats, w)
    assert r.yield_t_ha.iloc[0] == pytest.approx((6 * 500 + 9 * 1500) / 2000)
    pt = gpd.GeoDataFrame(dict(region=["P"]), crs=4326, geometry=[Point(1.7, 0.5)])      # point mode
    assert O.overlap_weights(pt, units).unit.tolist() == ["B"]


def test_eurostat_jsonstat(monkeypatch):
    """2025 codes: area (1000 ha) and production (1000 t) per crop, no yield at NUTS 2; all wheat = soft + durum."""
    js = {"id": ["freq", "crops", "strucpro", "geo", "time"], "size": [1, 2, 3, 2, 2],
          "dimension": {"freq": {"category": {"index": {"A": 0}}},
                        "crops": {"category": {"index": {"C1110": 0, "C1120": 1}}},
                        "strucpro": {"category": {"index": {"AR_THS_HA": 0, "HPRD_HUMD_EU_THS_T": 1, "HUMD_EU_PC": 2}}},
                        "geo": {"category": {"index": {"FRF1": 0, "DE13": 1}, "label": {"FRF1": "Alsace", "DE13": "Freiburg"}}},
                        "time": {"category": {"index": {"2024": 0, "2025": 1}}}}, "value": {}}
    def put(crop, sp, geo, t, v):
        idx = ((crop * 3 + sp) * 2 + geo) * 2 + t
        js["value"][str(idx)] = v
    put(0, 0, 0, 0, 47.0); put(0, 1, 0, 0, 310.2)        # soft wheat, Alsace 2024: 6.6 t/ha
    put(1, 0, 0, 0, 1.0); put(1, 1, 0, 0, 5.0)           # durum
    put(0, 0, 0, 1, 48.0); put(0, 1, 0, 1, 393.6)        # 2025 soft only: dropped for all wheat
    put(1, 0, 0, 1, 1.0); put(1, 1, 0, 1, 6.0)
    put(0, 2, 1, 0, 14.0)                                # Freiburg: humidity only -> no yield

    class R:
        status_code = 200
        def json(self):
            return js

    class Sess:
        def get(self, *a, **k):
            return R()
    monkeypatch.setattr(O, "_session", lambda: Sess())
    soft = O.read_eurostat("wheat", ["FRF1", "DE13"]).set_index(["unit", "year"])
    assert soft.loc[("FRF1", 2024)].yield_t_ha == pytest.approx(6.6) and soft.loc[("FRF1", 2024)].area_ha == 47000
    assert ("DE13", 2024) not in soft.index and soft.loc[("FRF1", 2024)].unit_name == "Alsace"
    allw = O.read_eurostat("wheat_all", ["FRF1"]).set_index(["unit", "year"])
    assert allw.loc[("FRF1", 2024)].yield_t_ha == pytest.approx(315.2 / 48)
    assert allw.loc[("FRF1", 2025)].yield_t_ha == pytest.approx(399.6 / 49)


def test_cybench_from_cache_and_centroids(cache):
    pd.DataFrame(dict(crop_name="winter_wheat", country_code="US", adm_id=["US-20-001", "US-20-003"],
                      harvest_year=[2020, 2020], **{"yield": [3.0, 4.0]}, harvest_area=[100.0, 300.0])) \
        .to_csv(cache / "cybench_yield_wheat_US.csv", index=False)
    c = gpd.GeoDataFrame(dict(adm_id=["US-20-001", "US-20-003", "US-20-005"]), crs=4326,
                         geometry=[Point(-98.2, 38.2), Point(-98.4, 38.6), Point(-90, 40)])
    shp = cache / "shp"
    shp.mkdir()
    c.to_file(shp / "US.shp")
    with zipfile.ZipFile(cache / "cybench_centroids.zip", "w") as z:
        for f in shp.iterdir():
            z.write(f, f"centroids/US/{f.name}")
    regs = gpd.GeoDataFrame(dict(region=["Kansas", "Far"]), crs=4326,
                            geometry=[box(-99, 38, -98, 39), box(-80, 30, -79.9, 30.1)])
    s, notes = O.fetch(regs, "wheat", "cybench")
    assert s.region.tolist() == ["Kansas"] and s.yield_t_ha.iloc[0] == pytest.approx(3.75)
    assert any("Far" in n for n in notes)


def test_faostat_from_cache(cache):
    pd.DataFrame({"Area Code (M49)": ["'032", "'032", "'250"], "Area": ["Argentina", "Argentina", "France"],
                  "Element Code": ["5412", "5312", "5412"], "Year": ["2022", "2022", "2022"],
                  "Unit": ["kg/ha", "ha", "kg/ha"], "Value": ["2850", "5000000", "7400"]}) \
        .to_csv(cache / "faostat_item15.csv", index=False)
    regs = gpd.GeoDataFrame(dict(region=["Pampa"]), crs=4326, geometry=[box(-62, -36, -61, -35)])
    s, notes = O.fetch(regs, "wheat", "faostat")
    assert s.yield_t_ha.iloc[0] == pytest.approx(2.85) and "national" in notes[0]


def test_five_year_mean_and_skill():
    leg = pd.DataFrame([dict(file="A.apsimx", simulation="A__S1", region="A", soil_id="S1", soil_class="loam",
                             weight_used=1.0, start="2015-09-01", end="2025-12-31")])
    rep = pd.DataFrame(dict(simulation="A__S1", date=pd.to_datetime(["2023-07-20", "2024-07-20", "2025-07-20"]),
                            yield_t_ha=[7.0, 9.9, 6.8]))
    obs = pd.DataFrame(dict(region=Y.ZONE, harvest_year=range(2018, 2026),
                            obs_t_ha=[7.5, 7.5, 7.5, 7.5, 7.5, 7.5, 6.7, 8.2]))
    areas = Y.region_areas(leg, None, None)
    r = Y.compute(rep, leg, areas, obs)
    o = r["observed"].set_index("harvest_year")
    assert o.loc[2023].obs_5y_mean == pytest.approx(7.5) and o.loc[2025].obs_5y_mean == pytest.approx((7.5 * 4 + 6.7) / 5)
    assert o.loc[2024].obs_vs_5y_pct == pytest.approx(100 * (6.7 / 7.5 - 1))
    m = r["observed_metrics"].iloc[0]
    assert m.n_years_5y == 3 and m.same_direction == 0          # 2024 inverted, 2025 inverted
    assert m.skill_vs_5y < 0


def test_read_observed_keeps_source():
    o = Y.read_observed(b"region,harvest_year,yield_t_ha,source,units\nWhole area,2024,6.7,Agreste SAA,\n")
    assert o.source.iloc[0] == "Agreste SAA" and o.obs_t_ha.iloc[0] == 6.7


def test_study_fetch_observed_end_to_end(cache, tmp_path, monkeypatch):
    """Study.fetch_observed: regions of the study -> observed_input.csv (regions + whole area) -> Yield tab tables."""
    from soilbuilder import parcels
    from soilbuilder.pipeline import Study
    from test_yields import make_db
    saa_zip(cache)
    monkeypatch.setattr(parcels, "admin_units", deps)
    st = Study.open(tmp_path / "st")
    st.set_regions({"type": "FeatureCollection", "features": [
        {"type": "Feature", "properties": {"region": n}, "geometry": json.loads(gpd.GeoSeries([g]).to_json())["features"][0]["geometry"]}
        for n, g in (("Bas-Rhin", box(7.2, 48.4, 8.0, 49.0)), ("Haut-Rhin", box(7.0, 47.5, 7.5, 48.2)))]})
    st.settings.crop_type = "wheat_all"
    sims = st.p("apsimx", "simulations")
    sims.mkdir(parents=True)
    pd.DataFrame([dict(file=f"{r}.apsimx", simulation=f"{r}__S1", region=r, soil_id="S1", soil_class="loam",
                       weight_used=1.0, start="2022-09-01", end="2025-12-31") for r in ("Bas-Rhin", "Haut-Rhin")]) \
        .to_csv(sims / "legend.csv", index=False)
    pd.DataFrame(dict(region=["Bas-Rhin", "Haut-Rhin"], crop_ha_soilgrid=[30000.0, 17000.0])).to_csv(st.p("crop_check.csv"), index=False)
    (st.p("yield", "db")).mkdir(parents=True)
    for r, y in (("Bas-Rhin", 9000), ("Haut-Rhin", 8000)):
        make_db(st.p("yield", "db", f"{r}.db"), [(f"{r}__S1", "", f"{yr}-07-20", y, 1500) for yr in (2023, 2024, 2025)])
    info = st.fetch_observed()
    o = pd.read_csv(st.p("yield", "observed_input.csv"))
    assert set(o.region) == {"Bas-Rhin", "Haut-Rhin", Y.ZONE} and o.harvest_year.max() == 2025
    m = pd.read_csv(st.p("yield", "observed_metrics.csv"))
    assert set(m.region) == {"Bas-Rhin", "Haut-Rhin", Y.ZONE} and m.n_years_5y.min() == 3
    assert any("Agreste SAA crop" in n for n in info["notes"])


def test_one_region_in_clusters_gets_both_zones(cache, tmp_path, monkeypatch):
    """One user region split in clusters: the tab shows 'Whole area' and the region, both get the observed series."""
    from soilbuilder import parcels
    from soilbuilder.pipeline import Study
    from test_yields import make_db
    saa_zip(cache)
    monkeypatch.setattr(parcels, "admin_units", deps)
    st = Study.open(tmp_path / "st")
    st.set_regions({"type": "FeatureCollection", "features": [{"type": "Feature", "properties": {"region": "Bas-Rhin"},
        "geometry": json.loads(gpd.GeoSeries([box(7.2, 48.4, 8.0, 49.0)]).to_json())["features"][0]["geometry"]}]})
    st.settings.crop_type = "wheat"
    sims = st.p("apsimx", "simulations")
    sims.mkdir(parents=True)
    pd.DataFrame([dict(file=f"{c}.apsimx", simulation=f"{c}__S1", region=c, parent_region="Bas-Rhin", soil_id="S1",
                       soil_class="loam", weight_used=1.0, start="2022-09-01", end="2025-12-31") for c in ("BR_C1", "BR_C2")]) \
        .to_csv(sims / "legend.csv", index=False)
    pd.DataFrame(dict(region=["BR_C1", "BR_C2"], crop_ha=[100.0, 300.0])).to_csv(st.p("subregions.csv"), index=False)
    st.p("yield", "db").mkdir(parents=True)
    for c in ("BR_C1", "BR_C2"):
        make_db(st.p("yield", "db", f"{c}.db"), [(f"{c}__S1", "", f"{yr}-07-20", 8000, 1500) for yr in (2023, 2024, 2025)])
    st.fetch_observed()
    o = pd.read_csv(st.p("yield", "observed.csv"))
    assert set(o.region) == {"Bas-Rhin", Y.ZONE} and len(o) == 6
