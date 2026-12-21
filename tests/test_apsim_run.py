"""Tab APSIM: run the .apsimx with APSIM's Models, check the .db, load them in Yield (offline: a fake Models)."""
from __future__ import annotations

import json
import os
import stat
import sys

import pandas as pd
import pytest

from soilbuilder import apsim_run
from soilbuilder.pipeline import Study

pytestmark = pytest.mark.skipif(sys.platform.startswith("win"), reason="fake Models is a shebang script")

FAKE = f"""#!{sys.executable}
import sqlite3, sys
from pathlib import Path
f = Path(sys.argv[1])
if f.stem == "Bad":
    print("Exception: something is wrong in Bad.apsimx"); sys.exit(1)
con = sqlite3.connect(f.with_suffix(".db"))
con.execute("CREATE TABLE _Simulations (ID INTEGER, Name TEXT, FolderName TEXT)")
con.execute("INSERT INTO _Simulations VALUES (1, ?, NULL)", (f.stem + "__S1",))
if f.stem != "Empty":
    con.execute('CREATE TABLE Report (CheckpointID INTEGER, SimulationID INTEGER, "Clock.Today" TEXT, Yield REAL)')
    con.executemany("INSERT INTO Report VALUES (1, 1, ?, ?)", [("2024-07-20 00:00:00", 7000), ("2025-07-18 00:00:00", 6000)])
con.commit()
"""


@pytest.fixture
def study(tmp_path):
    exe = tmp_path / "Models"
    exe.write_text(FAKE)
    exe.chmod(exe.stat().st_mode | stat.S_IEXEC)
    st = Study.open(tmp_path / "s")
    st.settings.apsim_exe = str(exe)
    d = st.p("apsimx", "simulations")
    d.mkdir(parents=True)
    rows = []
    for n in ("A", "Empty", "Bad"):
        (d / f"{n}.apsimx").write_text(json.dumps({"$type": "Models.Core.Simulations, Models", "Children": [
            {"$type": "Models.Clock, Models", "Start": "2023-01-01T00:00:00", "End": "2024-01-01T00:00:00"}]}))
        rows.append(dict(file=f"{n}.apsimx", simulation=f"{n}__S1", region=n, soil_id="S1", soil_class="loam",
                         weight_used=1.0, PAW_mm=200.0))
    pd.DataFrame(rows).to_csv(d / "legend.csv", index=False)
    return st


def test_find_models_setting(study, tmp_path):
    m = apsim_run.find_models(study.settings.apsim_exe)
    assert m["found"] and m["how"] == "setting apsim_exe"
    assert not apsim_run.find_models(str(tmp_path / "nowhere" / "Models.exe"))["found"]
    assert apsim_run._version(r"C:\Program Files\APSIM2025.11.7927.0\bin\Models.exe") == (2025, 11, 7927, 0)


def test_run_checks_each_db_and_loads_yield(study):
    info = study.run_apsim()
    st = {r["file"]: r for r in info["files"]}
    assert st["A.apsimx"]["status"] == "ok" and st["A.apsimx"]["harvests"] == 2
    assert st["A.apsimx"]["years"] == [2024, 2025]
    assert st["Empty.apsimx"]["status"] == "no_harvest"
    assert "2023-01-01 → 2024-01-01" in st["Empty.apsimx"]["message"]
    assert st["Bad.apsimx"]["status"] == "error" and "something is wrong" in st["Bad.apsimx"]["message"]
    assert [p.name for p in study.p("yield", "db").glob("*.db")] == ["A.db"]     # only the .db with harvests
    assert (study.p("yield", "yield_info.json")).exists()
    assert study.results()["apsim_run"]["n_ok"] == 1
    assert study.apsim_status()["dbs"] == ["A.db", "Empty.db"]


def test_no_harvest_anywhere_is_an_error(study):
    d = study.p("apsimx", "simulations")
    leg = pd.read_csv(d / "legend.csv")
    leg[leg.file != "A.apsimx"].to_csv(d / "legend.csv", index=False)
    with pytest.raises(ValueError, match="no .db holds a harvest"):
        study.run_apsim()


def test_cancel_kills_models(study):
    with pytest.raises(Exception) as e:
        study.run_apsim(stop=lambda: True)
    assert type(e.value).__name__ == "Cancelled"
