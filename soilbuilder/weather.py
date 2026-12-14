"""Daily weather for stand-alone APSIM runs: NASA POWER (agroclimatology community, global, 1981 to a few days
ago, about 0.5 x 0.625 deg) written as an APSIM .met file. vercye brings its own weather; this is for opening the
exported .apsimx directly in APSIM and pressing Run."""
from __future__ import annotations

import datetime as dt
import json
import time
import urllib.parse
import urllib.request
from pathlib import Path

import numpy as np
import pandas as pd

POWER_URL = "https://power.larc.nasa.gov/api/temporal/daily/point"
PARAMS = {"ALLSKY_SFC_SW_DWN": "radn", "T2M_MAX": "maxt", "T2M_MIN": "mint", "PRECTOTCORR": "rain",
          "RH2M": "rh", "WS2M": "wind"}


def default_period(lat: float | None, start: str = "auto", end: str = "auto") -> tuple[str, str, str]:
    """(weather start, simulation start, end request). Auto start = 1 Sept 4 years ago in the north (sow in autumn,
    4 harvests), 1 March 3 years ago in the south; the weather starts a month earlier; end = today."""
    y = dt.date.today().year
    if start == "auto":
        start = f"{y - 4}-09-01" if (lat is None or lat >= 0) else f"{y - 3}-03-01"
    w0 = (pd.Timestamp(start) - pd.Timedelta(days=31)).strftime("%Y-%m-%d")
    e = dt.date.today().isoformat() if end == "auto" else end
    return w0, start, e


# Wheat calendar by climate. Zones from the coldest month's mean temperature (Tcold, from the weather):
#   cold        Tcold < -8 C   winters too harsh for winter wheat -> spring wheat sown after the thaw
#   temperate   -8..5 C        winter wheat sown in autumn (the Alsace case)
#   subtropical 5..15 C        no real winter -> spring-type wheat sown at the start of the cool season
#   tropical    >= 15 C        wheat only in the coolest months (Sahel, Indian rabi...), mostly irrigated
CALENDAR = {  # zone -> (north window, south window, cultivar)
    "cold": (("25-apr", "31-may"), ("15-oct", "30-nov"), "Hartog"),
    "temperate": (("10-oct", "15-nov"), ("1-may", "30-jun"), "Winter Quick"),
    "subtropical": (("1-nov", "15-dec"), ("1-may", "10-jul"), "Hartog"),
    "tropical": (("1-nov", "15-dec"), ("1-may", "30-jun"), "Hartog"),
}
MONTHS = ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"]


def climate(d: pd.DataFrame | None, lat: float | None) -> dict:
    """Climate of a weather point: monthly mean temperature and rain (climatology of the daily series), zone,
    and the rain falling in the 5 months after the sowing window opens. Without weather: zone from latitude
    (|lat| < 23.5 tropical, < 35 subtropical, else temperate)."""
    north = lat is None or lat >= 0
    if d is None or len(d) < 300:
        a = abs(lat) if lat is not None else 45
        zone = "tropical" if a < 23.5 else "subtropical" if a < 35 else "temperate"
        return dict(zone=zone, source="latitude", north=north, tcold=None, twarm=None, rain_year=None,
                    season_rain=None)
    t = ((d.maxt + d.mint) / 2).groupby(d.index.month).mean()
    years = max(len(d) / 365.25, 1)
    r = d.rain.groupby(d.index.month).sum() / years
    tcold = float(t.min())
    zone = "cold" if tcold < -8 else "temperate" if tcold < 5 else "subtropical" if tcold < 15 else "tropical"
    (wn, ws, _) = CALENDAR[zone]
    m0 = MONTHS.index((wn if north else ws)[0].split("-")[1]) + 1
    season = [((m0 - 1 + i) % 12) + 1 for i in range(5)]
    return dict(zone=zone, source="weather", north=north, tcold=round(tcold, 1), twarm=round(float(t.max()), 1),
                rain_year=round(float(r.sum())), season_rain=round(float(r.reindex(season).fillna(0).sum())))


def sowing(clim: dict, habit: str | None = None) -> dict:
    """Window and cultivar of the climate's zone, plus warnings (hot or dry growing season).
    habit: "winter" or "spring" when the crop mask already says it (WorldCereal winter / spring cereals).
    Winter cereals in a temperate or cold climate: autumn sowing + Winter Quick (also where the coldest month
    alone would say spring wheat). In a subtropical or tropical climate WorldCereal's "winter cereals" are the
    cool-season cereals (e.g. rabi wheat), spring types: the climate's window and cultivar are kept.
    Spring cereals: spring sowing + Hartog."""
    wn, ws, cv = CALENDAR[clim["zone"]]
    warn = []
    if habit == "winter" and clim["zone"] in ("temperate", "cold"):
        wn, ws, cv = CALENDAR["temperate"]
    elif habit == "spring":
        wn, ws, _ = CALENDAR["cold"]
        cv = "Hartog"
    (a, b) = wn if clim["north"] else ws
    if clim["zone"] == "tropical" and habit is None:
        warn.append("tropical climate: wheat only fits the coolest months and is usually irrigated or grown in "
                    "highlands; check the window, the cultivar and add irrigation to the template if needed")
    if clim.get("season_rain") is not None and clim["season_rain"] < 150:
        warn.append(f"dry growing season ({clim['season_rain']} mm in the 5 months after sowing): rainfed wheat "
                    "will fail; add irrigation to the template if the crop is irrigated")
    return dict(StartDate=a, EndDate=b, CultivarName=cv, warnings=warn)


def fetch_power(lat: float, lon: float, start: str, end: str, retries: int = 3) -> pd.DataFrame:
    """Daily radn (MJ/m2/d), maxt, mint (C), rain (mm), rh (%), wind (m/s) from NASA POWER, dates YYYY-MM-DD.
    Trailing days not yet published (-999) are cut off; inner gaps are filled (fill_gaps)."""
    q = dict(parameters=",".join(PARAMS), community="AG", longitude=f"{lon:.4f}", latitude=f"{lat:.4f}",
             start=start.replace("-", ""), end=end.replace("-", ""), format="JSON", **{"time-standard": "LST"})
    url = POWER_URL + "?" + urllib.parse.urlencode(q)
    err = None
    for i in range(retries):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "soilbuilder"}),
                                        timeout=180) as r:
                js = json.load(r)
            break
        except Exception as e:  # noqa: BLE001
            err = e
            time.sleep(2 * (i + 1))
    else:
        raise RuntimeError(f"NASA POWER unreachable ({err})")
    p = js["properties"]["parameter"]
    fill = js.get("header", {}).get("fill_value", -999)
    days = sorted(p["T2M_MAX"])
    d = pd.DataFrame({PARAMS[k]: [p[k].get(x, np.nan) for x in days] for k in PARAMS}, index=pd.to_datetime(days))
    d = d.replace(fill, np.nan).astype(float)
    core = d[["radn", "maxt", "mint", "rain"]].notna().all(axis=1)
    if not core.any():
        raise RuntimeError("NASA POWER returned no complete day")
    d = d.loc[:core[core].index.max()]
    return fill_gaps(d)


def fill_gaps(d: pd.DataFrame) -> pd.DataFrame:
    """Short gaps (the last days of POWER, rare missing values): rain 0, others linear then day-of-year mean."""
    d = d.copy()
    d["rain"] = d["rain"].fillna(0).clip(lower=0)
    for c in ("radn", "maxt", "mint", "rh", "wind"):
        d[c] = d[c].interpolate(limit=10, limit_direction="both")
        if d[c].isna().any():
            clim = d[c].groupby(d.index.dayofyear).transform("mean")
            d[c] = d[c].fillna(clim)
    d["radn"] = d["radn"].clip(lower=0.1)
    return d


def tav_amp(d: pd.DataFrame) -> tuple[float, float]:
    """APSIM tav (mean of monthly mean temperatures) and amp (mean yearly range of monthly means)."""
    t = (d.maxt + d.mint) / 2
    m = t.groupby([d.index.year, d.index.month]).mean()
    tav = float(m.groupby(level=1).mean().mean())
    amp = float(m.groupby(level=0).agg(lambda x: x.max() - x.min()).mean())
    return round(tav, 2), round(amp, 2)


def write_met(path, d: pd.DataFrame, lat: float, lon: float, note: str = "") -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tav, amp = tav_amp(d)
    lines = ["[weather.met.weather]", f"! {note}" if note else "! NASA POWER daily, community AG",
             f"latitude = {lat:.4f} (DECIMAL DEGREES)", f"longitude = {lon:.4f} (DECIMAL DEGREES)",
             f"tav = {tav} (oC) ! annual average ambient temperature",
             f"amp = {amp} (oC) ! annual amplitude in mean monthly temperature", "",
             "year  day  radn  maxt  mint  rain  rh  wind",
             "()  ()  (MJ/m^2)  (oC)  (oC)  (mm)  (%)  (m/s)"]
    for t, r in d.iterrows():
        lines.append(f"{t.year} {t.dayofyear:3d} {r.radn:6.2f} {r.maxt:6.2f} {r.mint:6.2f} {r.rain:6.2f} "
                     f"{r.rh:6.1f} {r.wind:5.2f}")
    path.write_text("\n".join(lines) + "\n")
    return path
