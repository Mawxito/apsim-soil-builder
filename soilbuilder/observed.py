"""Observed (real-life) crop yields of the study's regions, to compare with the APSIM yields (tab Yield).

One button fetches them from the best public source for the place, then the Yield tab compares year by year:

  France        Agreste, Statistique agricole annuelle (SAA), séries longues départementales (2010 -> last year,
                the last one provisional). Yield, area and production per département and crop. Licence Ouverte.
  EU / EFTA     Eurostat apro_cpshr: yield and area per NUTS 2 region (GISCO NUTS 2021 polygons). CC BY 4.0.
  whole world   CY-Bench (Paudel et al., ESSD 2026, Zenodo 17279151): harmonised subnational yields of wheat and
                maize from the national statistics offices (EU via JRC, US NASS, Brazil, India, China, Argentina,
                Australia, Mexico, Africa via FEWS NET...). Only the yield CSV of the country is read from the
                6 GB archive (HTTP range requests). CC BY 4.0.
  fallback      FAOSTAT QCL: national yield of every country (FAO, CC BY 4.0), when nothing finer exists.

"auto" tries them in that order and keeps, for each region, the finest source that has years.

How a region gets its observed yield: the administrative units (départements, NUTS 2, CY-Bench units) that
overlap the region polygon (or hold the point), weighted by  overlap share x the unit's crop area that year;
a CY-Bench unit (centroids only, no download of the 105 MB polygons) counts when its centroid falls inside the
region, else the nearest one (<= 150 km). The whole area = the regions weighted by their crop area under the mask.
Everything downloaded is kept in ~/.cache/soilbuilder/observed (re-used by every study).
"""
from __future__ import annotations

import hashlib
import io
import json
import re
import unicodedata
import zipfile
from pathlib import Path
from typing import Callable

import numpy as np
import pandas as pd

CACHE = Path.home() / ".cache" / "soilbuilder" / "observed"
DATA = Path(__file__).resolve().parent / "data"
UA = {"User-Agent": "Mozilla/5.0 (soilbuilder; APSIM soil builder, research use)"}

# Agreste publishes the 'séries longues' as one zip; the name changes with the last year and its status.
SAA_PAGE = "https://agreste.agriculture.gouv.fr/agreste-web/disaron/SAA-SeriesLongues/detail/"
SAA_URL = ("https://agreste.agriculture.gouv.fr/agreste-web/download/publication/publie/SAA-SeriesLongues/"
           "SAA-SeriesLongues-2010-{y}_Donnees{status}-DepartementalesRegionales.zip")
# Agreste does not send its intermediate certificate: it is added (public, fingerprint checked) to the CA bundle
AGRESTE_PEM = DATA / "agreste_intermediate.pem"
AGRESTE_PEM_SHA256 = "5b678dc44095a52895b63b31f27227f4b36c3e347491bf2bfa691837a5fb8c79"

EUROSTAT = "https://ec.europa.eu/eurostat/api/dissemination/statistics/1.0/data/apro_cpshr"
NUTS2 = "https://gisco-services.ec.europa.eu/distribution/v2/nuts/geojson/NUTS_RG_20M_2021_4326_LEVL_2.geojson"
CYBENCH = "https://zenodo.org/records/17279151/files/{f}?download=1"
FAOSTAT = "https://bulks-faostat.fao.org/production/Production_Crops_Livestock_E_All_Data_(Normalized).zip"

# Eurostat codes (+ Greece EL, the UK until 2019): countries with NUTS crop statistics
EU = {"AT", "BE", "BG", "CY", "CZ", "DE", "DK", "EE", "EL", "GR", "ES", "FI", "FR", "HR", "HU", "IE", "IT", "LT",
      "LU", "LV", "MT", "NL", "PL", "PT", "RO", "SE", "SI", "SK", "NO", "CH", "IS", "UK", "GB", "ME", "MK", "RS", "AL"}

# crop key of the study (parcels.CROPS) -> the name of that crop in each source
#   saa: label keywords (accents dropped, lower case) of the SAA 'COP' sheet; several = summed
#   eurostat: apro_cpshr 'crops' codes (production and area summed); cybench: folder; fao: FAOSTAT item code
CROPS = {
    "wheat": dict(saa=[["ble tendre"]], eurostat=["C1110"], cybench="wheat", fao=15),
    "durum": dict(saa=[["ble dur"]], eurostat=["C1120"], cybench=None, fao=15),
    "wheat_all": dict(saa=[["ble tendre"], ["ble dur"]], eurostat=["C1110", "C1120"], cybench="wheat", fao=15),
    "winter_cereals": dict(saa=[["ble tendre"], ["ble dur"]], eurostat=["C1110", "C1120"], cybench="wheat", fao=15),
    "spring_cereals": dict(saa=[["ble tendre"]], eurostat=["C1110"], cybench="wheat", fao=15),
    "barley": dict(saa=[["orge"]], eurostat=["C1300"], cybench=None, fao=44),
    "maize": dict(saa=[["mais grain"]], eurostat=["C1500"], cybench="maize", fao=56),
    "oats": dict(saa=[["avoine"]], eurostat=["C1410"], cybench=None, fao=75),
    "rapeseed": dict(saa=[["colza"]], eurostat=["I1110"], cybench=None, fao=270),
    "sunflower": dict(saa=[["tournesol"]], eurostat=["I1120"], cybench=None, fao=267),
    "soybean": dict(saa=[["soja"]], eurostat=["I1130"], cybench=None, fao=236),
    "potato": dict(saa=[["pomme de terre"]], eurostat=["R1000"], cybench=None, fao=116),
}
CROP_OF_APSIM = {"Wheat": "wheat_all", "Maize": "maize", "Barley": "barley", "Oats": "oats", "Canola": "rapeseed",
                 "Sunflower": "sunflower", "Soybean": "soybean", "Potato": "potato"}
SOURCES = ("auto", "agreste", "eurostat", "cybench", "faostat")
LABEL = dict(agreste="Agreste SAA (département)", eurostat="Eurostat apro_cpshr (NUTS 2)",
             cybench="CY-Bench (subnational statistics)", faostat="FAOSTAT (national)")


class SourceError(Exception):
    """A source cannot give this place or crop (said in the notes, the next source is tried)."""


def norm(s) -> str:
    s = unicodedata.normalize("NFKD", str(s)).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", " ", s).strip()


# ------------------------------------------------------------------ downloads (cached)
def _session():
    import requests
    s = requests.Session()
    s.headers.update(UA)
    return s


def _agreste_verify() -> str | bool:
    """CA bundle = certifi + the Agreste intermediate (fingerprint checked), or True if certifi is missing."""
    try:
        import certifi
    except ImportError:
        return True
    import ssl
    pem = AGRESTE_PEM.read_text()
    if hashlib.sha256(ssl.PEM_cert_to_DER_cert(pem)).hexdigest() != AGRESTE_PEM_SHA256:
        raise RuntimeError("unexpected Agreste intermediate certificate")
    f = CACHE / "ca_agreste.pem"
    if not f.exists():
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(Path(certifi.where()).read_text() + "\n" + pem)
    return str(f)


def _download(url: str, dest: Path, verify=True, timeout=600, say=None) -> Path:
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_suffix(dest.suffix + ".part")
    with _session().get(url, stream=True, timeout=timeout, verify=verify) as r:
        if r.status_code != 200:
            raise SourceError(f"{url.split('/')[2]} answered {r.status_code}")
        if "html" in r.headers.get("Content-Type", "") and not url.endswith((".json", ".geojson")):
            raise SourceError(f"{url.split('/')[2]} sent a web page instead of the file (access refused?)")
        n, tot = 0, int(r.headers.get("Content-Length") or 0)
        with open(tmp, "wb") as f:
            for b in r.iter_content(1 << 20):
                f.write(b)
                n += len(b)
                if say and tot:
                    say(f"downloading {dest.name} · {n / 1e6:.0f}/{tot / 1e6:.0f} MB")
    tmp.replace(dest)
    return dest


class _HttpFile(io.RawIOBase):
    """Read-only, seekable view of a remote file through HTTP range requests (to read a few members of a big zip)."""

    def __init__(self, url):
        self.s = _session()
        r = self.s.head(url, allow_redirects=True, timeout=60)
        if r.status_code != 200 or "bytes" not in r.headers.get("Accept-Ranges", "bytes"):
            raise SourceError(f"{url.split('/')[2]}: no range requests ({r.status_code})")
        self.url, self.size, self.pos = r.url, int(r.headers["Content-Length"]), 0

    def seekable(self):
        return True

    def readable(self):
        return True

    def tell(self):
        return self.pos

    def seek(self, off, whence=0):
        self.pos = {0: off, 1: self.pos + off, 2: self.size + off}[whence]
        return self.pos

    def readinto(self, b):
        if self.pos >= self.size or not len(b):
            return 0
        end = min(self.size, self.pos + len(b)) - 1
        r = self.s.get(self.url, headers={"Range": f"bytes={self.pos}-{end}"}, timeout=120)
        if r.status_code != 206:
            raise SourceError(f"{self.url.split('/')[2]}: range request refused ({r.status_code})")
        n = len(r.content)
        b[:n] = r.content
        self.pos += n
        return n


# ------------------------------------------------------------------ sources -> long tables
# every reader returns: unit, unit_name, year, yield_t_ha, area_ha (crop area that year, NaN if unknown)

def saa_file() -> Path | None:
    """The newest SAA 'séries longues' zip (or xlsx) in the cache, downloaded or given by the user."""
    fs = sorted(CACHE.glob("SAA-SeriesLongues*.zip")) + sorted(CACHE.glob("*departementales*.xlsx"))
    return max(fs, key=lambda p: p.stat().st_mtime) if fs else None


def _is_dep_xlsx(n: str) -> bool:
    n = n.lower()
    return n.endswith(".xlsx") and "departementales" in n and not Path(n).name.startswith(".")


def _saa_name(name: str) -> str:
    """Cache name of an SAA file, whatever Agreste called it ('SériesLongues_2010-2025_DonneesDefintives-...zip')."""
    n = unicodedata.normalize("NFKD", Path(name).name).encode("ascii", "ignore").decode()
    return "SAA-SeriesLongues_" + re.sub(r"^.*?SeriesLongues[-_]*", "", n, flags=re.I)


def is_saa(name: str) -> bool:
    """A file the user dropped that is the Agreste SAA (zip or départemental xlsx), not APSIM output."""
    n = norm(name)
    return n.endswith(" xlsx") or (n.endswith(" zip") and ("serieslongues" in n.replace(" ", "") or "saa" in n.split()))


def save_saa(name: str, data: bytes) -> Path:
    """The SAA zip (or its départemental .xlsx) the user downloaded from the Agreste page: kept in the cache."""
    name = Path(name).name
    CACHE.mkdir(parents=True, exist_ok=True)
    if name.lower().endswith(".zip"):
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            if not any(_is_dep_xlsx(n) for n in z.namelist()):
                raise ValueError(f"{name}: no '..._donnees_departementales.xlsx' inside (Agreste SAA séries longues)")
        name = _saa_name(name)
    (CACHE / name).write_bytes(data)
    return CACHE / name


def fetch_saa(say=None) -> Path:
    f = saa_file()
    if f is not None:
        return f
    import datetime as dt
    from urllib.parse import quote, unquote, urljoin
    tried, urls = [], []
    try:                                             # the file name changes with each release (even its spelling):
        say and say("Agreste SAA · reading the download page")   # read it on the page
        page = _session().get(SAA_PAGE, timeout=60, verify=_agreste_verify())
        for h in re.findall(r'href="([^"]+\.zip)"', page.text):
            if "SAA-SeriesLongues" in h:
                urls.append(urljoin(SAA_PAGE, quote(unquote(h), safe="/:")))
    except Exception as e:  # noqa: BLE001
        tried.append(f"page: {str(e)[:100]}")
    y0 = dt.date.today().year
    urls += [SAA_URL.format(y=y, status=st) for y in (y0, y0 - 1) for st in ("Definitives", "Provisoires")]
    for url in urls:
        name = _saa_name(unquote(url.rsplit("/", 1)[1]))
        try:
            if say:
                say(f"Agreste SAA · {name}")
            return _download(url, CACHE / name, verify=_agreste_verify())
        except SourceError as e:
            tried.append(str(e))
        except Exception as e:  # noqa: BLE001  SSL, network
            tried.append(str(e)[:120])
            break
    raise SourceError("Agreste SAA could not be downloaded (" + "; ".join(tried[-2:]) + "). Download the "
                      f"'séries longues départementales' zip from {SAA_PAGE} and drop it on the Yield tab")


def read_saa(path: Path, crop: str) -> tuple[pd.DataFrame, list[str]]:
    """Départemental yields of the SAA (sheet COP, wide SURF_/REND_/PROD_<year>) for one crop key."""
    notes = []
    if path.suffix.lower() == ".zip":
        with zipfile.ZipFile(path) as z:
            n = next((n for n in z.namelist() if _is_dep_xlsx(n)), None)
            if n is None:
                raise SourceError(f"{path.name}: no départemental workbook inside ({', '.join(z.namelist()[:3])})")
            raw = io.BytesIO(z.read(n))
    else:
        raw = path
    head = pd.read_excel(raw, sheet_name="COP", header=None, nrows=15, dtype=str)
    hr = next(i for i in range(len(head)) if head.iloc[i].astype(str).str.contains("LIB_DEP").any())
    if hasattr(raw, "seek"):
        raw.seek(0)
    w = pd.read_excel(raw, sheet_name="COP", header=hr, dtype=str).dropna(subset=["LIB_DEP"])
    lab = w.LIB_SAA.astype(str)
    names = {l: norm(l.split(" - ", 1)[-1]) for l in lab.unique()}
    parts = []
    for keys in CROPS[crop]["saa"]:
        hit = [l for l, n in names.items() if all(k in n for k in keys) and "semence" not in n
               and "irrig" not in n and "fourrag" not in n and "ensil" not in n]
        if not hit:
            raise SourceError(f"Agreste SAA: no crop matching '{' '.join(keys)}' in sheet COP")
        tot = [l for l in hit if "total" in names[l]]
        pick = tot[0] if tot else min(hit, key=len)
        notes.append(f"Agreste SAA crop: {pick.split(' - ', 1)[-1]}")
        parts.append(w[lab == pick])
    rows = []
    for p in parts:
        for _, r in p.iterrows():
            code = r.LIB_DEP.split(" - ", 1)[0].strip().lstrip("0") or "0"
            for c in p.columns:
                m = re.fullmatch(r"(SURF|PROD)_(\d{4})", str(c))
                if m:
                    rows.append((code, r.LIB_DEP.split(" - ", 1)[-1].strip(), int(m[2]), m[1], pd.to_numeric(r[c], errors="coerce")))
    d = pd.DataFrame(rows, columns=["unit", "unit_name", "year", "what", "v"])
    d = d.pivot_table(index=["unit", "unit_name", "year"], columns="what", values="v", aggfunc="sum").reset_index()
    d = d[(d.get("SURF", 0) > 0) & (d.get("PROD", 0) > 0)]
    out = pd.DataFrame(dict(unit=d.unit, unit_name=d.unit_name, year=d.year,
                            yield_t_ha=d.PROD / d.SURF / 10, area_ha=d.SURF))     # q -> t
    return out.reset_index(drop=True), notes


def read_eurostat(crop: str, geos: list[str]) -> pd.DataFrame:
    """Yield per NUTS 2 region from the Eurostat API (JSON-stat): harvested production (EU standard humidity) / area,
    summed over the crop's codes (soft + durum wheat for all wheat); the yield column itself where it is given.
    The structure codes were renamed in 2025 (YI_HU_EU -> YLD_HUMD_EU_T_HA ...): both are read."""
    codes = CROPS[crop]["eurostat"]
    params = [("format", "JSON"), ("lang", "EN")] + [("crops", c) for c in codes] + [("geo", g) for g in geos]
    r = _session().get(EUROSTAT, params=params, timeout=120)
    if r.status_code != 200:
        raise SourceError(f"Eurostat answered {r.status_code}")
    js = r.json()
    ids, size = js["id"], js["size"]
    inv = {k: {i: v for v, i in js["dimension"][k]["category"]["index"].items()} for k in ids}
    rows = []
    for flat, v in js.get("value", {}).items():
        flat, coord = int(flat), {}
        for k, n in zip(reversed(ids), reversed(size)):
            coord[k] = inv[k][flat % n]
            flat //= n
        rows.append((coord["geo"], coord["crops"], int(coord["time"][:4]), coord["strucpro"], float(v)))
    d = pd.DataFrame(rows, columns=["unit", "crop", "year", "what", "v"])
    alias = {"YI_HU_EU": "Y", "YLD_HUMD_EU_T_HA": "Y", "AR": "A", "AR_THS_HA": "A", "PR_HU_EU": "P", "HPRD_HUMD_EU_THS_T": "P"}
    d = d[d.what.isin(alias) & d.crop.isin(codes)].assign(what=lambda x: x.what.map(alias))
    if d.empty:
        raise SourceError(f"Eurostat: no {'+'.join(codes)} data for {', '.join(geos)}")
    w = d.pivot_table(index=["unit", "crop", "year"], columns="what", values="v").reset_index()
    for c in "YAP":
        if c not in w:
            w[c] = np.nan
    w["P"] = w.P.fillna(w.Y * w.A)                        # 1000 t; a yield given alone keeps its area
    w = w[(w.A > 0) & (w.P > 0)]
    g = w.groupby(["unit", "year"]).agg(P=("P", "sum"), A=("A", "sum"), n=("crop", "nunique")).reset_index()
    if len(codes) > 1:                                  # all wheat: the soft wheat alone is not all wheat
        g = g[g.n == g.groupby("unit").n.transform("max")]
    if g.empty:
        raise SourceError(f"Eurostat: no yield for {'+'.join(codes)} in {', '.join(geos)}")
    names = js["dimension"]["geo"]["category"].get("label", {})
    return pd.DataFrame(dict(unit=g.unit, unit_name=g.unit.map(names).fillna(g.unit), year=g.year,
                             yield_t_ha=g.P / g.A, area_ha=g.A * 1000))


def cybench_centroids(country: str, say=None):
    """Centroids (adm_id, point) of a country's CY-Bench units (centroids.zip: centroids/<CC>/<CC>.shp)."""
    import geopandas as gpd
    f = CACHE / "cybench_centroids.zip"
    if not f.exists():
        _download(CYBENCH.format(f="centroids.zip"), f, say=say)
    with zipfile.ZipFile(f) as z:
        shps = [n for n in z.namelist() if n.lower().endswith(".shp") and Path(n).stem.upper() == country.upper()]
    if not shps:
        raise SourceError(f"CY-Bench has no units for {country}")
    g = gpd.read_file(f"zip://{f}!{shps[0]}")
    g = g.set_crs(4326) if g.crs is None else g.to_crs(4326)
    col = next((c for c in g.columns if c.lower() == "adm_id"), None)
    if col is None:
        raise SourceError(f"CY-Bench centroids of {country}: no adm_id column")
    return g.rename(columns={col: "adm_id"})[["adm_id", "geometry"]]


def read_cybench(crop: str, country: str, say=None) -> pd.DataFrame:
    """The country's yield CSV of CY-Bench (columns crop_name, country_code, adm_id, harvest_year, yield, harvest_area)."""
    folder = CROPS[crop]["cybench"]
    if not folder:
        raise SourceError("CY-Bench has wheat and maize only")
    f = CACHE / f"cybench_yield_{folder}_{country}.csv"
    if not f.exists():
        if say:
            say(f"CY-Bench {folder} {country} · reading the archive index")
        zf = zipfile.ZipFile(io.BufferedReader(_HttpFile(CYBENCH.format(f="cybench-data.zip")), 1 << 20))
        want = f"yield_{folder}_{country}.csv"
        n = next((m for m in zf.namelist() if m.endswith("/" + want) or m == want), None)
        if n is None:
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_text("")                               # remembered: not in CY-Bench
        else:
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_bytes(zf.read(n))
    if f.stat().st_size == 0:
        raise SourceError(f"CY-Bench has no {folder} statistics for {country}")
    d = pd.read_csv(f)
    return pd.DataFrame(dict(unit=d.adm_id.astype(str), unit_name=d.adm_id.astype(str), year=d.harvest_year.astype(int),
                             yield_t_ha=pd.to_numeric(d["yield"], errors="coerce"),
                             area_ha=pd.to_numeric(d.get("harvest_area", np.nan), errors="coerce"))).dropna(subset=["yield_t_ha"])


def read_faostat(crop: str, iso3: str, say=None) -> pd.DataFrame:
    item = CROPS[crop]["fao"]
    f = CACHE / f"faostat_item{item}.csv"
    if not f.exists():
        z = CACHE / "faostat_qcl.zip"
        if not z.exists():
            _download(FAOSTAT, z, say=say)
        if say:
            say("FAOSTAT · reading the national yields")
        with zipfile.ZipFile(z) as zz:
            n = next(m for m in zz.namelist() if m.lower().endswith(".csv") and "all_data" in m.lower())
            keep = []
            for ch in pd.read_csv(zz.open(n), encoding="latin-1", chunksize=500_000, dtype=str):
                ch = ch[(ch["Item Code"] == str(item)) & ch["Element Code"].isin(["5412", "5312"])]
                keep.append(ch[["Area Code (M49)", "Area", "Element Code", "Year", "Unit", "Value"]])
        pd.concat(keep).to_csv(f, index=False)
    d = pd.read_csv(f, dtype=str)
    m49 = pd.read_csv(DATA / "iso3_m49.csv").set_index("iso3").m49.get(iso3)
    if m49 is None:
        raise SourceError(f"FAOSTAT: unknown country {iso3}")
    d = d[d["Area Code (M49)"].str.strip("'").astype(int) == int(m49)]
    if d.empty:
        raise SourceError(f"FAOSTAT: no data for {iso3}")
    v = pd.to_numeric(d.Value, errors="coerce")
    unit = d.Unit.str.lower()
    v = np.where(unit.str.contains("kg/ha"), v / 1000, np.where(unit.str.contains("100 g|hg"), v / 10000, v))
    d = d.assign(v=v, year=d.Year.astype(int))
    p = d.pivot_table(index="year", columns="Element Code", values="v").reset_index()
    if "5412" not in p:
        raise SourceError(f"FAOSTAT: no yield for {iso3}")
    return pd.DataFrame(dict(unit=iso3, unit_name=d.Area.iloc[0], year=p.year, yield_t_ha=p["5412"],
                             area_ha=p.get("5312", np.nan))).dropna(subset=["yield_t_ha"])


# ------------------------------------------------------------------ units -> regions
def overlap_weights(regions, units, id_col="unit") -> pd.DataFrame:
    """region, unit, share: the share of each unit's polygon that lies in the region (equal-area CRS).
    A region that is a point (point mode) gets its containing unit with share 1."""
    import geopandas as gpd
    eq = "+proj=cea"
    r = regions.to_crs(eq)
    u = units[[id_col, "geometry"]].to_crs(eq)
    u["u_area"] = u.area
    rows = []
    for _, g in r.iterrows():
        geom = g.geometry
        if geom.geom_type in ("Point", "MultiPoint") or geom.area == 0:
            hit = u[u.contains(geom.centroid) | u.intersects(geom.buffer(1))]
            rows += [(g.region, x, 1.0) for x in hit[id_col][:1]]
            continue
        cand = u[u.intersects(geom)]
        for _, c in cand.iterrows():
            a = c.geometry.intersection(geom).area
            if a > 0:
                rows.append((g.region, c[id_col], a / c.u_area))
    w = pd.DataFrame(rows, columns=["region", "unit", "share"])
    return w[w.share > 1e-3]


def centroid_weights(regions, cents, max_km=150) -> pd.DataFrame:
    """CY-Bench: units whose centroid falls in the region (share 1), else the nearest centroid within max_km."""
    import geopandas as gpd
    rows = []
    eq = regions.estimate_utm_crs() if len(regions) else 3857
    rr, cc = regions.to_crs(eq), cents.to_crs(eq)
    for _, g in rr.iterrows():
        inside = cc[cc.within(g.geometry)] if g.geometry.area > 0 else cc.iloc[0:0]
        if len(inside):
            rows += [(g.region, a, 1.0) for a in inside.adm_id]
        else:
            d = cc.distance(g.geometry.representative_point())
            if len(d) and d.min() <= max_km * 1000:
                rows.append((g.region, cc.adm_id.iloc[int(np.argmin(d.values))], 1.0))
    return pd.DataFrame(rows, columns=["region", "unit", "share"])


def regional_series(stats: pd.DataFrame, w: pd.DataFrame) -> pd.DataFrame:
    """region, year, yield_t_ha, units: yield of the units weighted by share x the unit's crop area that year
    (area unknown -> share only)."""
    d = w.merge(stats, on="unit")
    if d.empty:
        return pd.DataFrame(columns=["region", "year", "yield_t_ha", "units"])
    d["wt"] = d.share * d.area_ha.fillna(1.0).where(d.area_ha.fillna(1.0) > 0, 0)
    out = []
    for (reg, y), g in d.groupby(["region", "year"]):
        if g.wt.sum() > 0:
            out.append((reg, y, float(np.average(g.yield_t_ha, weights=g.wt)), ", ".join(sorted(set(g.unit_name)))))
    return pd.DataFrame(out, columns=["region", "year", "yield_t_ha", "units"])


# ------------------------------------------------------------------ main entry
def country_of(geom) -> tuple[str, str]:
    """(iso2, iso3) of the country holding the geometry's representative point."""
    from .parcels import countries
    c = countries()
    p = geom.representative_point()
    hit = c[c.contains(p)]
    if hit.empty:                                    # on the coast: the nearest country (degrees are enough here)
        import warnings
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", UserWarning)
            hit = c.iloc[[int(np.argmin(c.distance(p).values))]]
    return hit.iso.iloc[0], hit.iso3.iloc[0]


def fetch(regions, crop: str, source: str = "auto", say: Callable | None = None,
          admin_units: Callable | None = None) -> tuple[pd.DataFrame, list[str]]:
    """Observed yields of every region (GeoDataFrame region, geometry in EPSG:4326).
    Returns (region, year, yield_t_ha, source, units) and notes. admin_units(country, level): parcels.admin_units."""
    say = say or (lambda m: None)
    if crop not in CROPS:
        raise ValueError(f"no observed statistics for the crop '{crop}'")
    if source not in SOURCES:
        raise ValueError(f"unknown source '{source}' ({', '.join(SOURCES)})")
    regions = regions[["region", "geometry"]].copy()
    regions["iso"], regions["iso3"] = zip(*[country_of(g) for g in regions.geometry])
    notes, got = [], []
    left = regions
    for src in (("agreste", "eurostat", "cybench", "faostat") if source == "auto" else (source,)):
        if left.empty:
            break
        if src == "agreste":
            part = left[left.iso == "FR"]
        elif src == "eurostat":
            part = left[left.iso.isin(EU)]
        else:
            part = left
        if part.empty:
            continue
        try:
            say(f"observed yields · {LABEL[src]}")
            series, n = _one(src, part, crop, say, admin_units)
            notes += n
        except SourceError as e:
            notes.append(f"{LABEL[src]}: {e}")
            continue
        except Exception as e:  # noqa: BLE001  network, unexpected file: said, and the next source is tried
            notes.append(f"{LABEL[src]}: {type(e).__name__}: {str(e)[:200]}")
            continue
        if series.empty:
            notes.append(f"{LABEL[src]}: no unit with yields for {', '.join(part.region)}")
            continue
        series["source"] = LABEL[src]
        got.append(series)
        left = left[~left.region.isin(series.region)]
    if len(left):
        notes.append("no observed yields for " + ", ".join(left.region))
    out = pd.concat(got, ignore_index=True) if got else pd.DataFrame(columns=["region", "year", "yield_t_ha", "source", "units"])
    return out, notes


def _one(src, part, crop, say, admin_units) -> tuple[pd.DataFrame, list[str]]:
    notes = []
    if src == "agreste":
        stats, notes = read_saa(fetch_saa(say), crop)
        if admin_units is None:
            raise SourceError("no département boundaries")
        deps = admin_units("FR", 2)
        deps["key"] = deps.name.map(norm)
        names = stats.drop_duplicates("unit")[["unit", "unit_name"]].assign(key=lambda d: d.unit_name.map(norm))
        deps = deps.merge(names, on="key")
        return regional_series(stats, overlap_weights(part, deps)), notes
    if src == "eurostat":
        import geopandas as gpd
        f = CACHE / "nuts2_2021.geojson"
        if not f.exists():
            _download(NUTS2, f, say=say)
        nuts = gpd.read_file(f).to_crs(4326).rename(columns={"NUTS_ID": "unit"})
        w = overlap_weights(part, nuts)
        if w.empty:
            raise SourceError("no NUTS 2 region under the study")
        return regional_series(read_eurostat(crop, sorted(w.unit.unique())), w), notes
    if src == "cybench":
        out = []
        for iso, g in part.groupby("iso"):
            try:
                stats = read_cybench(crop, iso, say)
                c = cybench_centroids(iso, say)
            except SourceError as e:
                notes.append(f"CY-Bench: {e}")
                continue
            c = c[c.adm_id.isin(stats.unit.unique())]
            out.append(regional_series(stats, centroid_weights(g, c)))
        return (pd.concat(out, ignore_index=True) if out else pd.DataFrame()), notes
    out = []
    for (iso, iso3), g in part.groupby(["iso", "iso3"]):
        stats = read_faostat(crop, iso3, say)
        w = pd.DataFrame(dict(region=g.region, unit=iso3, share=1.0))
        out.append(regional_series(stats, w))
        notes.append(f"FAOSTAT: national yield of {stats.unit_name.iloc[0]} used for {', '.join(g.region)}")
    return pd.concat(out, ignore_index=True), notes


def whole_area(series: pd.DataFrame, crop_ha: dict[str, float], zone: str) -> pd.DataFrame:
    """The whole area: the regions' observed yields weighted by their crop area (equal weights if unknown).
    A year counts only when every region has a value."""
    if series.empty:
        return series
    regs = series.region.nunique()
    rows = []
    for y, g in series.groupby("year"):
        if g.region.nunique() < regs:
            continue
        w = g.region.map(crop_ha).fillna(1.0).astype(float)
        rows.append((zone, y, float(np.average(g.yield_t_ha, weights=w)), "; ".join(sorted(set(g.source))), ""))
    return pd.DataFrame(rows, columns=["region", "year", "yield_t_ha", "source", "units"])
