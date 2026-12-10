"""Core tests, offline (no SoilGrids access needed).  Run:  pytest -q"""
import json

import numpy as np
import pandas as pd
import pytest

from soilbuilder import apsim, checks, layers, profiles, ptf_regions as pr, ptfs
from soilbuilder.pipeline import Study
from soilbuilder.settings import DEPTHS, Settings

L1 = dict(clay=20.0, sand=40.0, silt=40.0, oc=2.5 / 1.724, bd=1.4323, topsoil=True)


# ---------------------------------------------------------------- PTFs
def test_saxton_rawls_reference_values():
    r = ptfs.run("saxton_rawls_2006", **L1)          # hand-computed: sand 40, clay 20, OM 2.5, normal density
    assert r["LL15"][0] == pytest.approx(0.1370, abs=5e-4)
    assert r["DUL"][0] == pytest.approx(0.2796, abs=1e-3)
    assert r["SAT"][0] == pytest.approx(0.4595, abs=1e-3)
    assert r["KS"][0] / 24 == pytest.approx(15.5, abs=0.6)


def test_saxton_density_adjustment_matches_porosity():
    r = ptfs.run("saxton_rawls_2006", **{**L1, "bd": 1.40})
    assert r["SAT"][0] == pytest.approx(1 - 1.40 / 2.65, abs=1e-6)


def test_hypres_reproduces_alsace():
    """R1S1 0-5 cm of pipeline-alsace-2 (resultats_reels/ptf_layers.csv, HYPRES row)."""
    r = ptfs.run("hypres_1999", clay=30.2, sand=27.0, silt=42.8, oc=1.51, bd=1.30, topsoil=True)
    assert 0.38 < r["SAT"][0] < 0.55 and 0.05 < r["LL15"][0] < r["DUL"][0] < r["SAT"][0]


@pytest.mark.parametrize("pid", [p for p in ptfs.executable_ids() if p not in ("soilgrids_wv", "euptfv2")])
def test_every_executable_ptf_is_physical(pid):
    clay = np.array([10, 25, 40, 55.0])
    sand = np.array([70, 40, 20, 15.0])
    r = ptfs.run(pid, clay=clay, sand=sand, silt=100 - clay - sand, oc=np.array([1, 1.5, .8, .5]),
                 bd=np.array([1.5, 1.4, 1.3, 1.35]), topsoil=np.array([True, True, False, False]))
    assert np.all(r["LL15"] > 0) and np.all(r["LL15"] < r["DUL"]) and np.all(r["DUL"] < r["SAT"] + 1e-9)
    assert np.all(r["KS"] > 0)


def test_soilgrids_wv_member():
    r = ptfs.run("soilgrids_wv", **L1, wv0010=np.array([.33]), wv0033=np.array([.28]), wv1500=np.array([.14]))
    assert r["DUL"][0] == pytest.approx(.28) and r["LL15"][0] == pytest.approx(.14)
    r = ptfs.run("soilgrids_wv", **L1, dul_kpa=10, wv0010=np.array([.33]), wv0033=np.array([.28]), wv1500=np.array([.14]))
    assert r["DUL"][0] == pytest.approx(.33)


# ---------------------------------------------------------------- workbook + regions
def test_workbook_ranking_loaded():
    R = pr.load_ranking()
    assert set(R) == set(pr.REGIONS)
    assert R[pr.EU][0].name == "euptfv2 (2021)" and R[pr.NA][0].ptf_id == "saxton_rawls_2006"


@pytest.mark.parametrize("lat,lon,region", [
    (48.6, 7.6, pr.EU), (40, -98, pr.NA), (-15, -50, pr.SAT), (-35, -60, pr.SAM), (13, 2, pr.AFD),
    (5, 12, pr.AFH), (33, 5, pr.MENA), (22, 78, pr.SA), (33, 113, pr.EA), (-30, 147, pr.OC), (35, 51, pr.MENA)])
def test_locate(lat, lon, region):
    assert pr.locate(lat, lon).ptf_region == region


def test_plan_rules():
    p = pr.plan(pr.NA)
    assert p.primary == "saxton_rawls_2006" and len(p.ensemble) >= 3
    eu_west = pr.plan(pr.EU, "FRA")
    assert "hypres_1999" in eu_west.ensemble
    eu_east = pr.plan(pr.EU, "POL")
    assert eu_east.primary != "hypres_1999"
    d = pr.Difficult(ferralitic=True)
    p = pr.plan(pr.SAT, "BRA", d)
    assert p.dul_kpa == 10 and p.primary not in ("saxton_rawls_2006", "rosetta3")
    assert pr.plan(pr.NA, forced_primary="cosby_1984").primary == "cosby_1984"


def test_difficult_detection():
    top = [0, 5, 15, 30, 60, 100]
    assert pr.detect_difficult([20] * 6, [6, 5, 5, 1, 1, 1], None, top).organic
    v = pr.detect_difficult([55] * 6, [1] * 6, [40] * 6, top)
    assert v.vertic and not v.ferralitic
    f = pr.detect_difficult([45] * 6, [1] * 6, [5] * 6, top)
    assert f.ferralitic and not f.vertic


# ---------------------------------------------------------------- soils, layers, APSIM
def test_usda_classes_cover_triangle():
    s, c = np.meshgrid(np.arange(0, 101), np.arange(0, 101))
    ok = s + c <= 100
    assert (profiles.usda_class(s[ok], 100 - s[ok] - c[ok], c[ok]) != "").all()


def test_selection_rule():
    px = pd.DataFrame(dict(region="A", soil_class=list("abcdefg"), crop_ha=[50, 20, 12, 8, 6, 3, 1.0]))
    sel = profiles.select(px, {"A": 1}, pd.Series(dtype=float))
    assert sel[sel.kept].soil_class.tolist() == list("abc")
    assert sel[sel.kept].weight.sum() == pytest.approx(1, abs=1e-3)
    top = profiles.select(px, {"A": 1}, pd.Series(dtype=float), mode="top_n", top_n=2)
    assert top.kept.sum() == 2
    assert profiles.select(px, {"A": 1}, pd.Series(dtype=float), mode="all").kept.all()


def test_layer_fit_harmonic_ks():
    src = pd.DataFrame(dict(top_cm=[0, 5, 15], bottom_cm=[5, 15, 30], DUL=[.3, .3, .2], KS=[100, 100, 10.0]))
    f = layers.fit(src, [[0, 150], [150, 300]], ["DUL", "KS"])
    assert f.DUL.tolist() == pytest.approx([.3, .2]) and f.KS.tolist() == pytest.approx([100, 10])
    with pytest.raises(ValueError):
        layers.fit(src, [[0, 100], [150, 300]], ["DUL"])


def _prim(ll=.15, dul=.30, sat=.45, bd=1.35):
    return pd.DataFrame(dict(top_cm=[0, 5, 15, 30, 60, 100], bottom_cm=[5, 15, 30, 60, 100, 200], bd=bd, LL15=ll,
                             DUL=dul, SAT=sat, KS=200.0, clay=25.0, sand=35.0, silt=40.0, oc_pct=1.2, ph=6.5, cfvo=5.0, cec=15.0))


def test_apsim_node_and_checks():
    s = Settings(extra_crops=["Maize"])
    node, rep, rows = apsim.build_soil(_prim(), dict(primary_used="saxton_rawls_2006", region=pr.NA, dul_kpa=33,
                                                     ensemble_used=["saxton_rawls_2006"], difficult="none"),
                                       dict(soil_id="R1S1", region="X", lat=-20.0, lon=30.0), s)
    assert rep.status == "OK", rep.errors
    phys = next(c for c in node["Children"] if c["$type"].startswith("Models.Soils.Physical"))
    assert [c["Name"] for c in phys["Children"]] == ["WheatSoil", "MaizeSoil"]
    assert phys["Thickness"] == [50, 100, 150, 300, 400, 1000]
    wb = next(c for c in node["Children"] if c["$type"].startswith("Models.WaterModel"))
    assert wb["SummerDate"] == "1-Nov"                # southern hemisphere
    _, rep2, _ = apsim.build_soil(_prim(sat=.60), dict(primary_used="x", dul_kpa=33), dict(soil_id="B"), s)
    assert any("SAT" in f for f in rep2.fixes) and rep2.status == "OK"


def test_insert_into_template():
    tpl = json.loads((apsim.DATA / "Wheat_example.apsimx").read_text())
    node, _, _ = apsim.build_soil(_prim(), dict(dul_kpa=33), dict(soil_id="R9S1", lat=48, lon=7), Settings())
    doc = apsim.insert(tpl, node, "Region__R9S1")
    txt = json.dumps(doc)
    assert '"LocalName": "R9S1"' in txt and '"Name": "Region__R9S1"' in txt
    allx = apsim.all_soils(tpl, [node, {**node, "Name": "R9S2"}], "Region")
    assert len([c for c in allx["Children"] if c["$type"] == apsim.SIM_TYPE]) == 2


# ---------------------------------------------------------------- end to end, synthetic rasters
def _fake_soilgrids(folder, w=40, h=30, seed=1):
    import rasterio
    from rasterio.transform import from_origin
    from soilbuilder import soilgrids as sg
    from soilbuilder.settings import FACTOR
    b = sg.grid_for_bbox((7.0, 48.0, 7.4, 48.2), 1.0)
    w, h = int((b[2] - b[0]) / 250), int((b[3] - b[1]) / 250)
    rng = np.random.default_rng(seed)
    clay = np.where(np.arange(w)[None, :] < w // 2, 28.0, 15.0) + rng.normal(0, 1, (h, w))
    sand = np.where(np.arange(w)[None, :] < w // 2, 25.0, 50.0) + rng.normal(0, 1, (h, w))
    vals = dict(clay=clay, sand=sand, silt=100 - clay - sand, soc=np.full((h, w), 12.0), bdod=np.full((h, w), 1.4),
                cfvo=np.full((h, w), 8.0), phh2o=np.full((h, w), 6.8), cec=np.full((h, w), 18.0),
                wv0010=np.full((h, w), .33), wv0033=np.full((h, w), .28), wv1500=np.full((h, w), .15))
    folder.mkdir(parents=True, exist_ok=True)
    for p, v in vals.items():
        for d in DEPTHS:
            prof = dict(driver="GTiff", dtype="int16", count=1, width=w, height=h, crs=sg._crs(),
                        transform=from_origin(b[0], b[3], 250, 250), nodata=-32768)
            with rasterio.open(folder / f"{p}_{d}_mean.tif", "w", **prof) as dst:
                dst.write((v * FACTOR[p]).astype("int16"), 1)
    return b


def _fake_mask(path, b):
    import rasterio
    from rasterio.transform import from_origin
    from soilbuilder import soilgrids as sg
    w, h = int((b[2] - b[0]) / 10), int((b[3] - b[1]) / 10)
    a = np.zeros((h, w), "uint8")
    a[::3, :] = 1                                     # one third of the area is crop
    with rasterio.open(path, "w", driver="GTiff", dtype="uint8", count=1, width=w, height=h, crs=sg._crs(),
                       transform=from_origin(b[0], b[3], 10, 10)) as dst:
        dst.write(a, 1)


def _fake_weather(lat, lon, start, end):
    idx = pd.date_range(start, end, freq="D")
    doy = idx.dayofyear.to_numpy()
    t = 10 + 9 * np.sin(2 * np.pi * (doy - 110) / 365)
    return pd.DataFrame(dict(radn=12 + 8 * np.sin(2 * np.pi * (doy - 80) / 365), maxt=t + 5, mint=t - 5,
                             rain=np.where(doy % 4 == 0, 6.0, 0.0), rh=75.0, wind=2.5), index=idx)


def test_pipeline_end_to_end(tmp_path, monkeypatch):
    from soilbuilder import weather
    monkeypatch.setattr(weather, "fetch_power", _fake_weather)
    st = Study.open(tmp_path / "st")
    b = _fake_soilgrids(st.p("soilgrids"))
    _fake_mask(tmp_path / "mask.tif", b)
    gj = {"type": "FeatureCollection", "features": [
        {"type": "Feature", "properties": {"name": "west"}, "geometry": {"type": "Polygon", "coordinates": [[[7.02, 48.02], [7.18, 48.02], [7.18, 48.18], [7.02, 48.18], [7.02, 48.02]]]}},
        {"type": "Feature", "properties": {"name": "east"}, "geometry": {"type": "Polygon", "coordinates": [[[7.22, 48.02], [7.38, 48.02], [7.38, 48.18], [7.22, 48.18], [7.22, 48.02]]]}}]}
    st.set_regions(gj, "name")
    st.mask_file = str(tmp_path / "mask.tif")
    st.settings.margin_km = 0.0          # stay inside the fake rasters (no download)
    st.save()
    log = st.run()
    chk = pd.read_csv(st.p("crop_check.csv"))
    assert (chk.rel_error_pct.abs() < 0.5).all()
    sel = pd.read_csv(st.p("soils_by_region.csv"))
    assert sel[sel.kept].groupby("region").weight.sum().round(3).eq(1).all()
    plans = json.loads(st.p("ptf_plans.json").read_text())
    assert all(p["region"] == pr.EU for p in plans.values())
    assert "soilgrids_wv" in pd.read_csv(st.p("ptf_layers.csv")).ptf.unique()
    rep = json.loads(st.p("apsim", "checks.json").read_text())
    assert all(r["status"] != "ERROR" for r in rep)
    assert st.p("apsimx", "west_template.apsimx").exists() and st.p("apsimx", "vercye_template_paths.yaml").exists()
    # step 10: ready-to-run simulations, Alsace management in the northern hemisphere
    sim_dir = st.p("apsimx", "simulations")
    leg = pd.read_csv(sim_dir / "legend.csv")
    assert set(leg.file) == {"west.apsimx", "east.apsimx"} and (sim_dir / "west.met").exists()
    assert len(leg) == sel.kept.sum()
    doc = json.loads((sim_dir / "west.apsimx").read_text())
    sims = [c for c in doc["Children"] if c["$type"].startswith("Models.Core.Simulation")]
    assert len(sims) == (leg.file == "west.apsimx").sum()
    txt = json.dumps(sims[0])
    assert '"FileName": "west.met"' in txt and "Winter Quick" in txt and "10-oct" in txt
    met = (sim_dir / "west.met").read_text().splitlines()
    assert met[0] == "[weather.met.weather]" and any(l.startswith("tav =") for l in met)
    assert log["steps"]["10 weather + simulations"]["met"] == 2
    assert txt.count('"Name": "DailyLAI"') == 1 and "[Wheat].LAI" in txt
    # step 11: Sentinel-2 LAI at the place and over the period of each simulation (network faked)
    from soilbuilder import lai as lai_mod
    seen = []

    def fake_obs(geom, mask, start, end, s, cells=None, soil_grid=None, progress=None):
        seen.append((geom.bounds, mask[4], start, end))
        days = pd.date_range(start, end, freq="30D").strftime("%Y-%m-%d")
        return pd.DataFrame(dict(date=days, kept=True, lai_median=np.linspace(0, 5, len(days)),
                                 lai_p25=0.0, lai_p75=6.0, scenes=1))
    monkeypatch.setattr(lai_mod, "observed_lai", fake_obs)
    info = st.fetch_lai()
    assert info["regions"] == 2 and len(seen) == 2 and seen[0][1] == "study mask"
    assert seen[0][2] == leg.start.iloc[0]
    assert sorted(round(b[0][0], 2) for b in seen) == [7.02, 7.22]          # each region's own polygon
    obs = pd.read_csv(st.p("lai", "lai_obs.csv"))
    _fake_apsim_db(tmp_path / "out.db", leg, obs)
    res = st.compare_lai([tmp_path / "out.db"])
    assert res["pairs"] == len(obs) and all(m["rmse"] == 0.5 for m in res["metrics"])
    # LAI fetched at Build when asked; no DailyLAI report when switched off
    st.settings.update(dict(lai_at_build=True, lai_daily_report=False))
    log = st.run()
    assert log["steps"]["11 Sentinel-2 LAI"]["regions"] == 2
    assert "DailyLAI" not in (sim_dir / "west.apsimx").read_text()
    st.settings.update(dict(lai_at_build=False, lai_daily_report=True))
    # custom APSIM layers + k-means + forced primary
    st.settings.update(dict(layers_mm=[[0, 300], [300, 1000], [1000, 2000]], classifier="kmeans", kmeans_k=3,
                            ptf_primary="ensemble_median"))
    st.run()
    lay = pd.read_csv(st.p("apsim", "apsim_layers.csv"))
    assert sorted(lay.thickness_mm.unique()) == [300, 700, 1000]
    assert all(p["primary_used"] == "ensemble_median" for p in json.loads(st.p("ptf_plans.json").read_text()).values())


def _fake_apsim_db(path, leg, obs):
    """APSIM output with a DailyLAI report: simulated LAI = observed + 0.5 for every soil of the region."""
    import sqlite3
    con = sqlite3.connect(path)
    sims = pd.DataFrame(dict(ID=range(1, len(leg) + 1), Name=leg.simulation))
    sims.to_sql("_Simulations", con, index=False)
    rows = [dict(SimulationID=i, **{"Clock.Today": f"{o.date} 00:00:00", "Wheat.LAI": o.lai_median + 0.5})
            for i, r in zip(sims.ID, leg.itertuples()) for o in obs[obs.region == r.region].itertuples()]
    pd.DataFrame(rows).to_sql("DailyLAI", con, index=False)
    con.close()


def test_snap_lai_green_wheat_vs_bare_soil():
    from soilbuilder import lai
    green = np.array([0.06, 0.035, 0.09, 0.30, 0.40, 0.45, 0.20, 0.10])
    bare = np.array([0.10, 0.13, 0.15, 0.17, 0.18, 0.20, 0.28, 0.24])
    v = lai.snap_lai(np.c_[green, bare], np.cos(np.radians(5)), np.cos(np.radians(40)), np.cos(np.radians(100)))
    assert 2 < v[0] < 6 and v[1] < 0.8
    assert lai.crop_adjust(np.array([3.0]), "Wheat")[0] == pytest.approx(0.0482 * 9 + 0.9161 * 3 + 0.0026)


def test_pc_token_renewed_before_expiry(monkeypatch):
    import datetime as dt, requests
    from soilbuilder import lai
    calls = []

    class R:
        def __init__(self, exp): self.exp = exp
        def raise_for_status(self): pass
        def json(self): return {"token": f"t{len(calls)}", "msft:expiry": self.exp}
    now = dt.datetime.now(dt.timezone.utc)
    exps = [(now + dt.timedelta(minutes=1)).isoformat().replace("+00:00", "Z"),
            (now + dt.timedelta(minutes=15)).isoformat().replace("+00:00", "Z")]
    monkeypatch.setattr(requests, "get", lambda *a, **k: calls.append(1) or R(exps[len(calls) - 1]))
    monkeypatch.setattr(lai, "_tok", {"t": None, "exp": 0.0})
    assert lai._token() == "t1" and lai._token() == "t2" and lai._token() == "t2" and len(calls) == 2


def test_observed_lai_clouds_and_mask(tmp_path):
    from shapely.geometry import box
    from soilbuilder import lai
    s = Settings()
    geom = box(7.30, 48.10, 7.305, 48.104)          # ~370 x 450 m -> ~19 x 23 px at 20 m
    def item(day, scl, cloud):
        a = {b: {"href": f"{day}/{b}/{scl}"} for b in lai.BANDS + ["SCL"]}
        return {"assets": a, "properties": {"datetime": f"{day}T10:30:00Z", "eo:cloud_cover": cloud,
                                            "s2:processing_baseline": "05.00", "s2:mgrs_tile": "32ULU",
                                            "s2:mean_solar_zenith": 40.0, "s2:mean_solar_azimuth": 160.0}}
    items = [item("2024-04-01", 4, 5.0), item("2024-04-11", 9, 80.0)]
    dn = dict(zip(lai.BANDS, [600, 350, 900, 3000, 4000, 4500, 2000, 1000]))
    def factory(grid):
        crs, tr, w, h = grid
        def rd(href, res):
            day, band, scl = href.split("/")
            if band == "SCL":
                return np.full((h, w), int(scl), "uint8")
            return np.full((h, w), dn[band] + 1000, "uint16")   # baseline >= 4: offset 1000
        return rd
    d = lai.observed_lai(geom, (None, 1, None, (), "none"), "2024-03-01", "2024-07-31", s,
                         search_fn=lambda *a: items, reader_factory=factory).set_index("date")
    assert d.loc["2024-04-01"].kept and 2 < d.loc["2024-04-01"].lai_median < 6
    assert not d.loc["2024-04-11"].kept and d.loc["2024-04-11"].clear_frac == 0
    assert d.loc["2024-04-01"].n_crop_px > 300
    # no crop pixel under the mask: whole region, with a note
    from rasterio.transform import from_origin
    import rasterio
    with rasterio.open(tmp_path / "m.tif", "w", driver="GTiff", width=10, height=10, count=1, dtype="uint8",
                       crs="EPSG:4326", transform=from_origin(7.29, 48.11, 0.002, 0.002)) as dst:
        dst.write(np.zeros((1, 10, 10), "uint8"))
    d = lai.observed_lai(geom, (str(tmp_path / "m.tif"), 1, None, (), "study mask"), "2024-03-01", "2024-07-31",
                         s, search_fn=lambda *a: items, reader_factory=factory)
    assert "whole region" in d.attrs["note"] and d.kept.any()


def test_point_mode(tmp_path, monkeypatch):
    from soilbuilder import soilgrids as sg
    from soilbuilder.settings import BOTTOM_CM, TOP_CM

    def fake_many(points, props, **kw):
        return {p["name"]: dict(df=fake(p["lat"], p["lon"], props), shift_m=0 if p["name"] != "Iowa" else 300,
                                lat=p["lat"], lon=p["lon"]) for p in points}

    def fake(lat, lon, props):
        v = dict(clay=22, sand=40, silt=38, soc=10, bdod=1.45, cfvo=5, phh2o=6.0, cec=3.0, wv0010=.3, wv0033=.25, wv1500=.12)
        return pd.DataFrame([dict(depth=d, top_cm=TOP_CM[i], bottom_cm=BOTTOM_CM[i], property=p, value=v[p])
                             for p in props for i, d in enumerate(DEPTHS)])
    monkeypatch.setattr(sg, "point_profiles", fake_many)
    st = Study.open(tmp_path / "pts")
    st.set_points([dict(name="Manaus", lat=-3.1, lon=-60.0), dict(name="Iowa", lat=42.0, lon=-93.5)])
    st.run()
    plans = json.loads(st.p("ptf_plans.json").read_text())
    assert plans["P1S1"]["region"] == pr.SAT and plans["P1S1"]["difficult"] == "ferralitic"   # CEC/clay = 3 / 0.22 = 14 <= 16
    assert plans["P2S1"]["region"] == pr.NA
    log = json.loads(st.p("run_log.json").read_text())
    assert any("Iowa" in w and "300 m" in w for w in log["warnings"])


def test_web_api(tmp_path):
    from fastapi.testclient import TestClient
    from soilbuilder.web import create_app
    c = TestClient(create_app(tmp_path))
    assert c.get("/").status_code == 200
    m = c.get("/api/meta").json()
    assert len(m["ranking"]) > 20
    sid = c.post("/api/studies", json={"name": "Test A"}).json()["id"]
    assert c.post(f"/api/studies/{sid}/settings", json={"dul_kpa": 10}).json()["dul_kpa"] == 10
    assert c.post(f"/api/studies/{sid}/settings", json={"nope": 1}).status_code == 400
    r = c.get("/api/locate", params=dict(lat=48.6, lon=7.6)).json()
    assert r["plan"]["region"] == pr.EU
    assert c.get(f"/api/studies/{sid}").json()["settings"]["dul_kpa"] == 10


def test_web_uploads(tmp_path):
    from fastapi.testclient import TestClient
    from soilbuilder.web import create_app
    c = TestClient(create_app(tmp_path), raise_server_exceptions=False)
    sid = c.post("/api/studies", json={"name": "up"}).json()["id"]
    assert c.post(f"/api/studies/{sid}/template", files={"file": ("x.apsimx", b"{}")}).status_code == 400
    r = c.post(f"/api/studies/{sid}/apsim_db", files=[("files", ("a.db", b"x"))])
    assert r.status_code == 400 and "Sentinel-2" in r.text


def test_region_masks_raster_and_rpg_parcels(tmp_path):
    """One region uses a raster mask, the other its own RPG-like parcel file filtered on CODE_CULTU."""
    import geopandas as gpd
    from shapely.geometry import box
    st = Study.open(tmp_path / "rm")
    b = _fake_soilgrids(st.p("soilgrids"))
    _fake_mask(tmp_path / "mask.tif", b)
    parcels = gpd.GeoDataFrame(dict(CODE_CULTU=["BTH", "MIS", "BTP"]),
                               geometry=[box(7.25, 48.05, 7.30, 48.10), box(7.30, 48.05, 7.35, 48.10), box(7.25, 48.12, 7.28, 48.15)],
                               crs=4326)
    parcels.to_file(tmp_path / "rpg.gpkg")
    gj = {"type": "FeatureCollection", "features": [
        {"type": "Feature", "properties": {"name": "west"}, "geometry": {"type": "Polygon", "coordinates": [[[7.02, 48.02], [7.18, 48.02], [7.18, 48.18], [7.02, 48.18], [7.02, 48.02]]]}},
        {"type": "Feature", "properties": {"name": "east"}, "geometry": {"type": "Polygon", "coordinates": [[[7.22, 48.02], [7.38, 48.02], [7.38, 48.18], [7.22, 48.18], [7.22, 48.02]]]}}]}
    st.set_regions(gj, "name")
    st.mask_file = str(tmp_path / "mask.tif")
    st.region_masks = {"east": dict(path=str(tmp_path / "rpg.gpkg"), column="CODE_CULTU", codes=["BTH", "BTP"])}
    st.settings.margin_km = 0.0
    st.save()
    st.run(upto=4)
    chk = pd.read_csv(st.p("crop_check.csv")).set_index("region")
    assert chk.loc["west", "mask_origin"] == "study mask" and chk.loc["east", "mask_origin"] == "region mask"
    exact = parcels.iloc[[0, 2]].to_crs(3035).area.sum() / 1e4           # MIS parcel excluded
    assert chk.loc["east", "crop_ha_mask"] == pytest.approx(exact, rel=0.01)
    assert abs(chk.loc["east", "rel_error_pct"]) < 1.0


@pytest.mark.skipif(ptfs.euptf_status() != "ok", reason="R + euptf2 not installed")
def test_euptfv2_r():
    # euptf2 sample_data rows 801 and 810 (depth given in m here, sent to R in cm)
    r = ptfs.euptfv2(clay=[46.0, 16.4], sand=[1.0, 34.3], silt=[53.0, 49.3], oc=[1.69, 1.27], bd=[1.41, 1.57],
                     topsoil=[False, True], depth_m=[0.60, 0.10], ph=[7.9, 7.4], cec=[43.4, 30.9])
    assert ptfs.LAST_EUPTF == {"THS": "PTF03", "FC": "PTF07", "FC_2": "PTF12", "WP": "PTF07", "KS": "PTF02"}
    assert np.allclose(r["DUL"], [0.386, 0.318], atol=0.002)
    assert np.allclose(r["LL15"], [0.260, 0.135], atol=0.002)
    assert np.all(r["SAT"] > r["DUL"]) and np.all(r["DUL"] > r["LL15"])


def _series(mean, amp, wet_months=range(1, 13), rain=4.0, peak=200):
    idx = pd.date_range("2022-01-01", "2024-12-31", freq="D")
    t = mean + amp * np.sin(2 * np.pi * (idx.dayofyear.to_numpy() - peak + 91) / 365)
    return pd.DataFrame(dict(maxt=t + 6, mint=t - 6, rain=np.where(idx.month.isin(list(wet_months)), rain, 0.0)),
                        index=idx)


def test_climate_sowing_calendar():
    from soilbuilder import weather
    sahel = weather.climate(_series(29, 4, wet_months=(6, 7, 8, 9)), 13.5)
    assert sahel["zone"] == "tropical"
    so = weather.sowing(sahel)
    assert (so["StartDate"], so["CultivarName"]) == ("1-nov", "Hartog") and len(so["warnings"]) == 2
    alsace = weather.climate(_fake_weather(48, 7.4, "2022-01-01", "2024-12-31"), 48.1)
    assert alsace["zone"] == "temperate" and weather.sowing(alsace)["CultivarName"] == "Winter Quick"
    assert weather.sowing(alsace)["warnings"] == []
    prairie = weather.climate(_series(3, 16), 52)
    assert prairie["zone"] == "cold" and weather.sowing(prairie)["StartDate"] == "25-apr"
    south = weather.climate(_series(17, 6, peak=20), -34)
    assert south["zone"] == "subtropical" and weather.sowing(south)["StartDate"] == "1-may"
    assert weather.climate(None, 2.0)["zone"] == "tropical"


def test_subregion_clusters(tmp_path, monkeypatch):
    from soilbuilder import weather, apsim
    monkeypatch.setattr(weather, "fetch_power", _fake_weather)
    st = Study.open(tmp_path / "st")
    b = _fake_soilgrids(st.p("soilgrids"))
    _fake_mask(tmp_path / "mask.tif", b)
    gj = {"type": "FeatureCollection", "features": [
        {"type": "Feature", "properties": {"name": "west"}, "geometry": {"type": "Polygon", "coordinates": [[[7.02, 48.02], [7.18, 48.02], [7.18, 48.18], [7.02, 48.18], [7.02, 48.02]]]}}]}
    st.set_regions(gj, "name")
    st.mask_file = str(tmp_path / "mask.tif")
    st.settings.update(dict(margin_km=0.0, subregions="clusters", subregion_k=3, subregion_min_share=0.05))
    st.save()
    st.run()
    sub = pd.read_csv(st.p("subregions.csv"))
    assert 1 <= len(sub) <= 3 and set(sub.parent_region) == {"west"}
    assert abs(sub.parent_share.sum() - 1) < 1e-3 and (sub.parent_share >= 0.05).all()
    assert list(sub["clay_0-30_pct"]) == sorted(sub["clay_0-30_pct"])          # numbered by topsoil clay
    feats = json.loads(st.p("subregions.geojson").read_text())["features"]
    assert {f["properties"]["region"] for f in feats} == set(sub.region)
    sel = pd.read_csv(st.p("soils_by_region.csv"))
    assert set(sel.region) <= set(sub.region) and (sel.parent_region == "west").all()
    leg = pd.read_csv(st.p("apsimx", "simulations", "legend.csv"))
    assert set(leg.file) == {f"{r}.apsimx" for r in sel[sel.kept].region.unique()}
    assert (leg.parent_region == "west").all()
    # yield of the parent region = sub-region yields weighted by their crop share
    w = leg.rename(columns={"weight": "weight"})[["region", "soil_id", "weight", "parent_region", "parent_share"]]
    y = pd.DataFrame(dict(region=leg.region.unique()))
    y["yield_t_ha"] = np.arange(len(y)) + 5.0
    shares = w.drop_duplicates("region").set_index("region").parent_share
    expect = float((y.set_index("region").yield_t_ha * shares).sum() / shares.sum())
    import sqlite3
    db = tmp_path / "out.db"
    con = sqlite3.connect(db)
    pd.DataFrame(dict(ID=range(len(leg)), Name=leg.simulation)).to_sql("_Simulations", con, index=False)
    ymap = dict(zip(y.region, y.yield_t_ha))
    pd.DataFrame({"SimulationID": range(len(leg)), "Clock.Today": "2024-07-15",
                  "Yield": [ymap[r] * 1000 for r in leg.region]}).to_sql("Report", con, index=False)
    con.close()
    out = apsim.weighted_yield([db], w)
    assert abs(float(out[out.region == "west"].yield_t_ha.iloc[0]) - round(expect, 2)) < 0.011
