"""Yield tab: area-weighted yield and production from APSIM .db files (offline, synthetic APSIM DataStore)."""
from __future__ import annotations

import sqlite3

import pandas as pd
import pytest

from soilbuilder import yields as Y


def make_db(path, rows):
    """rows: (simulation, sowing level, date, yield kg/ha, biomass g/m2). Same tables and columns as APSIM NG."""
    names = list(dict.fromkeys(r[0] for r in rows))
    con = sqlite3.connect(path)
    con.execute("CREATE TABLE _Simulations (ID INTEGER, Name TEXT, FolderName TEXT)")
    con.executemany("INSERT INTO _Simulations VALUES (?,?,NULL)", [(i + 1, n) for i, n in enumerate(names)])
    con.execute('CREATE TABLE Report (CheckpointID INTEGER, SimulationID INTEGER, SowingDate TEXT, '
                '"Clock.Today" TEXT, Yield REAL, "Wheat.AboveGround.Wt" REAL, "Wheat.Grain.Size" REAL)')
    con.executemany("INSERT INTO Report VALUES (1,?,?,?,?,?,0.04)",
                    [(names.index(s) + 1, lvl, f"{d} 00:00:00", y, b) for s, lvl, d, y, b in rows])
    con.commit()
    con.close()


def legend():
    rows = []
    for reg, parent, soils in (("A_C1", "A", [("S1", .75), ("S2", .25)]), ("A_C2", "A", [("S3", 1.0)]),
                               ("B_C1", "B", [("S4", 1.0)])):
        for sid, w in soils:
            for lvl in ("Early", "Late"):
                rows.append(dict(file=f"{reg}.apsimx", simulation=f"{reg}__{sid}SowingDate{lvl}", region=reg, soil_id=sid,
                                 soil_class="loam", weight_used=w, sowing_level=lvl, parent_region=parent,
                                 start="2020-09-01", end="2022-12-31", PAW_mm=200.0))
    return pd.DataFrame(rows)


SUB = pd.DataFrame(dict(region=["A_C1", "A_C2", "B_C1"], crop_ha=[100.0, 300.0, 600.0]))


@pytest.fixture
def dbs(tmp_path):
    y = {"S1": 8000, "S2": 4000, "S3": 6000, "S4": 5000}
    out = []
    for reg, soils in (("A_C1", ["S1", "S2"]), ("A_C2", ["S3"]), ("B_C1", ["S4"])):
        rows = []
        for s in soils:
            for lvl, k in (("Early", 1.0), ("Late", 0.9)):
                for yr, f in ((2021, 1.0), (2022, 1.2)):
                    if reg == "B_C1" and yr == 2022 and lvl == "Late":
                        continue                                    # no harvest that year
                    rows.append((f"{reg}__{s}SowingDate{lvl}", lvl, f"{yr}-07-20", y[s] * k * f, 1500))
        make_db(tmp_path / f"{reg}.db", rows)
        out.append(tmp_path / f"{reg}.db")
    return out


def test_area_weighted_yield_and_production(dbs):
    rep = pd.concat([Y.read_db(p) for p in dbs])
    leg = legend()
    r = Y.compute(rep, leg, Y.region_areas(leg, SUB, None))
    by = r["by_year"].set_index(["sowing_level", "zone", "harvest_year"])
    # A_C1 = 0.75*8 + 0.25*4 = 7 t/ha; A_C2 = 6; B_C1 = 5. Area: 100, 300, 600 ha
    z = by.loc[("Early", Y.ZONE, 2021)]
    assert z.yield_t_ha == pytest.approx((7 * 100 + 6 * 300 + 5 * 600) / 1000)
    assert z.production_t == pytest.approx(7 * 100 + 6 * 300 + 5 * 600)
    assert z.crop_ha == 1000
    assert by.loc[("Early", "A", 2021)].yield_t_ha == pytest.approx((7 * 100 + 6 * 300) / 400)
    # B_C1 has no Late harvest in 2022: the area is over A only, and it is said
    late22 = by.loc[("Late", Y.ZONE, 2022)]
    assert late22.n_regions == 2 and late22.crop_ha == 400
    assert any("part of the regions" in n for n in r["notes"])
    s = r["summary"].set_index(["sowing_level", "zone"]).loc[("Early", Y.ZONE)]
    assert s.yield_mean == pytest.approx((5.5 + 6.6) / 2)
    assert s.yield_year_max == 2022
    assert r["levels"] == ["Early", "Late"]
    assert list(r["sowing"].partial) == ["", "Late"]          # Late 2022 is over A only: not comparable
    reg = r["by_region"].set_index(["sowing_level", "region"])
    assert reg.loc[("Early", "A_C1")].yield_mean == pytest.approx(7 * 1.1)
    assert r["by_soil"].query("soil_id == 'S1' and sowing_level == 'Early'").yield_mean.iloc[0] == pytest.approx(8.8)
    assert r["summary"].harvest_index.notna().all() and r["summary"].tkw_g.iloc[0] == pytest.approx(40)


def test_observed_and_foreign_simulations(dbs, tmp_path):
    make_db(tmp_path / "old.db", [("Old__S9", "", "2021-07-20", 9000, 1500)])
    rep = pd.concat([Y.read_db(p) for p in dbs + [tmp_path / "old.db"]])
    obs = Y.read_observed(b"annee;rendement q/ha\n2021;60,5\n2022;66\n")
    assert list(obs.obs_t_ha) == [6.05, 6.6]
    leg = legend()
    r = Y.compute(rep, leg, Y.region_areas(leg, SUB, None), obs)
    assert any("not in this build" in n for n in r["notes"])
    m = r["observed_metrics"].set_index("sowing_level").loc["Early"]
    assert m.n_years == 2 and m.bias == pytest.approx(((5.5 - 6.05) + (6.6 - 6.6)) / 2)


def test_unpack_zip_and_errors(tmp_path, dbs):
    import io
    import zipfile
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for p in dbs:
            z.write(p, f"run/{p.name}")
    got = Y.unpack("out.zip", buf.getvalue(), tmp_path / "in")
    assert sorted(p.name for p in got) == sorted(p.name for p in dbs)
    with pytest.raises(ValueError):
        Y.unpack("x.txt", b"", tmp_path / "in")
    with pytest.raises(ValueError):
        Y.compute(pd.concat([Y.read_db(p) for p in dbs]), legend().assign(simulation="nope"),
                  Y.region_areas(legend(), SUB, None))
