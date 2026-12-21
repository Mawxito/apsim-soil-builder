"""Orchestration of steps 01-09 for one study folder. Used by the CLI and the web app.

study/
  study.json                settings (step 01) + inputs
  inputs/regions.gpkg       region polygons (any CRS in, stored in EPSG:4326)
  soilgrids/*.tif           step 02 (cached; reused by later runs)
  crop_by_region.tif        step 03, crop ha per soil pixel, one band per region; crop_check.csv
  pixels.csv.gz, soils_by_region.csv, soil_profiles.csv                      step 04
  ptf_plans.json, ptf_layers.csv, ptf_primary.csv, paw_by_ptf.csv            steps 05-06
  apsim/<soil_id>.json, soils.json, apsim_layers.csv, checks.json, traceability.json   steps 07-09
  apsimx/<region>_template.apsimx ... soil_weights.csv, vercye_template_paths.yaml     step 09
  run_log.json              versions, timings, sources
"""
from __future__ import annotations

import gzip
import json
import platform
import re
import shutil
import threading
import time
from collections import OrderedDict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

import numpy as np
import pandas as pd

from . import __version__, apsim, checks, weather, cropmask, hydraulics, layers, profiles, ptf_regions, soilgrids, lai, observed, parcels
from . import apsim_run, presets, worldcereal, yields
from .settings import Settings

Progress = Callable[[str, float], None]
MIN_PARTITION = 0.70      # the soil clusters must hold at least this share of the crop mask

# Parsed result files, keyed on (path, mtime, size): the app reloads a study after every click, and most of its
# files have not changed since the last load. Small LRU, so memory stays bounded whatever the number of studies.
_MEMO: OrderedDict = OrderedDict()
_MEMO_MAX = 64
_memo_lock = threading.Lock()


def file_key(path) -> tuple | None:
    """(mtime_ns, size) of a file, None if it does not exist: changes whenever the file is rewritten."""
    try:
        st = Path(path).stat()
    except OSError:
        return None
    return st.st_mtime_ns, st.st_size


def memo_read(path, kind: str, reader):
    """reader(path), cached until the file changes. Returns None if the file does not exist. Callers must not
    mutate the result (it is shared)."""
    k = file_key(path)
    if k is None:
        return None
    key = (str(path), kind)
    with _memo_lock:
        hit = _MEMO.get(key)
        if hit and hit[0] == k:
            _MEMO.move_to_end(key)
            return hit[1]
    val = reader(path)
    with _memo_lock:
        _MEMO[key] = (k, val)
        _MEMO.move_to_end(key)
        while len(_MEMO) > _MEMO_MAX:
            _MEMO.popitem(last=False)
    return val


def finite(o):
    """NaN/inf -> None, recursively (JSON has no NaN)."""
    if isinstance(o, float):
        return o if np.isfinite(o) else None
    if isinstance(o, dict):
        return {k: finite(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [finite(v) for v in o]
    return o


def _csv_records(path):
    return finite(json.loads(pd.read_csv(path).to_json(orient="records")))


def _json_file(path):
    return finite(json.loads(Path(path).read_text(encoding="utf-8")))


STEPS = ["01 request", "02 SoilGrids", "03 crop mask", "04 main soils", "05 PTF choice", "06 hydraulics",
         "07 checks", "08 APSIM layers", "09 APSIM files", "10 weather + simulations"]


@dataclass
class Study:
    folder: Path
    settings: Settings = field(default_factory=Settings)
    regions_file: str | None = None     # inputs/regions.gpkg once imported
    mask_file: str | None = None        # default crop mask for every region
    region_masks: dict | None = None    # region -> {"path": ..., "value": ...}: own mask for that region
    template_file: str | None = None    # user .apsimx template (vercye region template)
    points: list[dict] | None = None    # point mode: [{"name":..,"lat":..,"lon":..}]

    # ---------------------------------------------------------- persistence
    @classmethod
    def open(cls, folder) -> "Study":
        folder = Path(folder)
        f = folder / "study.json"
        if not f.exists():
            folder.mkdir(parents=True, exist_ok=True)
            st = cls(folder)
            st.save()
            return st
        d = json.loads(f.read_text(encoding="utf-8"))
        return cls(folder, Settings().update(d.get("settings", {})), regions_file=d.get("regions_file"),
                   mask_file=d.get("mask_file"), region_masks=d.get("region_masks"),
                   template_file=d.get("template_file"), points=d.get("points"))

    def save(self):
        self.folder.mkdir(parents=True, exist_ok=True)
        (self.folder / "study.json").write_text(json.dumps(dict(
            settings=self.settings.to_dict(), regions_file=self.regions_file, mask_file=self.mask_file,
            template_file=self.template_file, points=self.points,
            region_masks=self.region_masks), indent=2))

    def p(self, *parts) -> Path:
        return self.folder.joinpath(*parts)

    # ---------------------------------------------------------- 01 inputs
    def set_regions(self, src, column: str | None = None, layer: str | None = None):
        """src: path to a shapefile/GeoJSON/GPKG, or a GeoJSON dict (drawn on the map)."""
        import geopandas as gpd
        g = gpd.GeoDataFrame.from_features(src["features"], crs=4326) if isinstance(src, dict) else gpd.read_file(src, layer=layer)
        if g.crs is None:
            g = g.set_crs(4326)
        col = column or self.settings.region_column
        if col not in g:
            pref = [c for c in g.columns if c.lower() in ("region", "name", "nom", "name_2", "name_1", "libelle")]
            cands = pref + [c for c in g.columns if c != "geometry" and c not in pref
                            and (pd.api.types.is_string_dtype(g[c]) or g[c].dtype == object)]
            if not cands:
                g[col] = [f"region_{i + 1}" for i in range(len(g))]
            else:
                col = cands[0]
        g = g.rename(columns={col: "region"})[["region", "geometry"]]
        g = g[g.geometry.notna() & ~g.geometry.is_empty]
        g = g.dissolve(by="region", sort=False).reset_index().to_crs(4326)
        g.geometry = g.geometry.make_valid()
        self.p("inputs").mkdir(parents=True, exist_ok=True)
        g.to_file(self.p("inputs", "regions.gpkg"), layer="regions")
        self.regions_file, self.points = "inputs/regions.gpkg", None
        self.save()
        return g

    def regions(self):
        import geopandas as gpd
        return gpd.read_file(self.p(self.regions_file), layer="regions") if self.regions_file else None

    def set_points(self, points):
        self.points, self.regions_file = points, None
        self.save()

    # ---------------------------------------------------------- run
    def run(self, upto: int = 10, progress: Progress | None = None, force_download=False) -> dict:
        prog = progress or (lambda m, f: None)
        s, log, t0 = self.settings, {"steps": {}}, time.time()
        say = lambda i, msg, f=0.0: prog(f"{STEPS[i - 1]} · {msg}", f)

        def done(i, **info):
            log["steps"][STEPS[i - 1]] = dict(seconds=round(time.time() - t0, 1), **info)

        if self.points:
            prof, place_by_region, sel = self._points_profiles(say)
            done(4, n_points=len(self.points))
            log.setdefault("warnings", []).extend(self._point_notes)
        else:
            reg = self.regions()
            if reg is None or reg.empty:
                raise ValueError("no regions: import a regions file, draw an area or add points (step 01)")
            names = list(reg.region)
            rid = {n: i + 1 for i, n in enumerate(names)}
            done(1, regions=names)
            # 02 SoilGrids
            say(2, "downloading", 0)
            dl = soilgrids.download(tuple(reg.total_bounds), self.p("soilgrids"), s.all_props, margin_km=s.margin_km,
                                    res=s.resolution_m, source=s.source, force=force_download,
                                    progress=lambda m, f: say(2, m, f))
            stack, grid = soilgrids.read_stack(self.p("soilgrids"), s.all_props)
            missing = [p for p in soilgrids.DEPTHS if f"clay_{p}" not in stack]
            if missing or grid is None:
                raise RuntimeError(f"SoilGrids layers missing: {list(dl['failed'])[:6]}")
            if dl["failed"]:
                log.setdefault("warnings", []).append(
                    f"SoilGrids layers unavailable: {', '.join(sorted(dl['failed']))} (left out; see download_log.json)")
            done(2, failed=dl["failed"], grid=[grid[2], grid[3]], res_m=s.resolution_m)
            if upto < 3:
                return self._finish(log)
            # 03 crop mask
            say(3, "crop area per soil pixel", 0)
            self._sync_fallback(log)
            land = np.isfinite(stack["clay_0-5cm"]).astype("float32")
            sig = self._crop_signature(reg, grid)
            sig_p = self.p("crop_signature.json")
            if (sig_p.exists() and json.loads(sig_p.read_text(encoding="utf-8")) == sig and self.p("crop_by_region.tif").exists()
                    and self.p("crop_check.csv").exists()):
                import rasterio
                with rasterio.open(self.p("crop_by_region.tif")) as src:     # same mask, regions, grid: reuse
                    crop = src.read().astype("float32")
                chk = pd.read_csv(self.p("crop_check.csv"))
            else:
                crop, chk = self._crop(reg, grid, land, log, lambda m, f: say(3, m, f))
                cropmask.write_crop_raster(self.p("crop_by_region.tif"), crop, grid, names)
                chk.to_csv(self.p("crop_check.csv"), index=False)
                sig_p.write_text(json.dumps(sig))
            bad = chk[chk.rel_error_pct.abs() > 100 * s.area_tolerance] if chk.rel_error_pct.notna().any() else chk.iloc[0:0]
            if len(bad):
                log.setdefault("warnings", []).append(f"crop area not conserved > {100 * s.area_tolerance:g} %: "
                                                      f"{bad.region.tolist()}")
            done(3, check=chk.to_dict("records"))
            if upto < 4:
                return self._finish(log)
            # 04 main soils
            say(4, "classes and profiles", 0)
            px, lost = profiles.pixel_table(stack, crop, names, s.all_props, s.min_crop_ha)
            if px.empty:
                raise RuntimeError("no crop on valid soil pixels in any region")
            parent_of, lost_sel = {}, lost
            if s.subregions == "clusters":
                say(4, "sub-regions (clusters)", 0)
                fn = profiles.subregions_zone if s.subregion_scope == "zone" else profiles.subregions
                px, subt = fn(px, s.subregion_k, s.subregion_vars, s.subregion_horizons, s.subregion_min_share)
                subt.to_csv(self.p("subregions.csv"), index=False)
                self.p("subregions.geojson").write_text(json.dumps(profiles.subregion_geojson(px, grid), separators=(",", ":")))
                parent_of = dict(zip(subt.region, subt.parent_region))
                share_of = dict(zip(subt.region, subt.parent_share))
                lost_sel = pd.Series({r: 0.0 for r in parent_of}, dtype=float)  # nodata loss stays on the parent
                rid = {n: i + 1 for i, n in enumerate(subt.region)}
            else:
                for f in ("subregions.csv", "subregions.geojson"):
                    self.p(f).unlink(missing_ok=True)
            px = profiles.classify(px, s.classifier, s.kmeans_k)
            sel = profiles.select(px, rid, lost_sel, s.selection, s.min_cover, s.max_soils, s.min_share, s.top_n)
            if parent_of:
                sel["parent_region"] = sel.region.map(parent_of)
                sel["parent_share"] = sel.region.map(share_of)
            prof = profiles.profiles(px, sel, s.all_props)
            # crop-weighted centroid of each kept soil (APSIM Latitude/Longitude, hemisphere)
            from rasterio.warp import transform as wtransform
            crs, tr = grid[0], grid[1]
            cent = {}
            for _, k in sel[sel.kept].iterrows():
                sub = px[(px.region == k.region) & (px.soil_class == k.soil_class)]
                x = tr.c + (sub.col + 0.5) * tr.a
                y = tr.f + (sub.row + 0.5) * tr.e
                lon, lat = wtransform(crs, "EPSG:4326", [np.average(x, weights=sub.crop_ha)],
                                      [np.average(y, weights=sub.crop_ha)])
                cent[k.soil_id] = (lat[0], lon[0])
            sel["lat"] = sel.soil_id.map(lambda i: cent.get(i, (None, None))[0])
            sel["lon"] = sel.soil_id.map(lambda i: cent.get(i, (None, None))[1])
            keep_cols = ["region", "row", "col", "crop_ha", "soil_class", "usda_0-30", "usda_30-100"] + \
                [f"{p}_{b}" for b in ("0-30", "30-100") for p in ("clay", "sand", "silt") if f"{p}_{b}" in px]
            if parent_of:
                keep_cols.insert(1, "parent_region")
            if "cluster_no" in px:
                keep_cols.insert(2, "cluster_no")
            px[keep_cols].to_csv(self.p("pixels.csv.gz"), index=False)
            sel.to_csv(self.p("soils_by_region.csv"), index=False)
            prof.to_csv(self.p("soil_profiles.csv"), index=False)
            place_by_region = {}
            for _, r in reg.iterrows():
                pt = r.geometry.representative_point()
                place_by_region[r.region] = ptf_regions.locate(pt.y, pt.x)
            for sub, par in parent_of.items():
                place_by_region[sub] = place_by_region[par]
            done(4, kept=int(sel.kept.sum()), classes=int(len(sel)),
                 crop_lost_on_nodata_ha={k: round(float(v), 1) for k, v in lost.items()})
        if upto < 5:
            return self._finish(log)
        # 05-06 PTF
        say(5, "PTF plan per soil", 0)
        wide = profiles.wide(prof, s.plough_mix_soc)
        lay, prim, plans = hydraulics.compute(wide, place_by_region, s)
        lay.round(5).to_csv(self.p("ptf_layers.csv"), index=False)
        prim.round(5).to_csv(self.p("ptf_primary.csv"), index=False)
        hydraulics.paw_table(lay).to_csv(self.p("paw_by_ptf.csv"))
        self.p("ptf_plans.json").write_text(json.dumps(plans, indent=1, ensure_ascii=False, default=str), encoding="utf-8")
        done(6, plans={k: v["primary_used"] for k, v in plans.items()})
        if upto < 7:
            return self._finish(log)
        # 07-09 checks, layers, APSIM
        say(7, "checks and APSIM nodes", 0)
        out = self.p("apsim")
        out.mkdir(exist_ok=True)
        nodes, rows, reports = {}, [], []
        kept = sel[sel.kept].set_index("soil_id")
        cols = ["bd", "LL15", "DUL", "SAT", "KS", "clay", "sand", "silt", "oc_pct", "ph", "cfvo", "cec", "n_gkg"]
        for sid, g in prim.groupby("soil_id", sort=False):
            g = g.sort_values("top_cm").reset_index(drop=True)
            if s.layers_mm:
                g2 = layers.fit(g, s.layers_mm, [c for c in cols if c in g and g[c].notna().all()])
                for c in ("cfvo", "ph", "cec", "n_gkg"):
                    if c not in g2:
                        g2[c] = np.nan
                g = g2
            k = kept.loc[sid]
            meta = dict(soil_id=sid, region=k.region, soil_class=k.soil_class, weight=float(k.weight),
                        lat=k.get("lat"), lon=k.get("lon"), res_m=s.resolution_m,
                        data_note=f"crop-weighted median of the soil class under the crop mask; study '{s.name}'")
            node, rep, lr = apsim.build_soil(g, plans[sid], meta, s)
            checks.check_inputs(wide[wide.soil_id == sid], rep)
            reports.append(rep.to_dict())
            rows += lr
            nodes[sid] = node
            (out / f"{sid}.json").write_text(json.dumps(node, indent=1))
        (out / "soils.json").write_text(json.dumps(list(nodes.values()), indent=1))
        al = pd.DataFrame(rows)
        al.to_csv(out / "apsim_layers.csv", index=False)
        self.p("apsim", "checks.json").write_text(json.dumps(reports, indent=1))
        self.p("apsim", "traceability.json").write_text(json.dumps(
            {k: dict(source=v[0], rule=v[1]) for k, v in apsim.TRACE.items()}, indent=1))
        w = al.groupby(["region", "soil_id", "soil_class", "weight"]).PAW_mm.sum().reset_index() \
              .rename(columns={"PAW_mm": "PAW_mm_profile"})
        ok_ids = [r["soil_id"] for r in reports if r["status"] != "ERROR"]
        if "parent_region" in kept:                      # sub-regions: keep the link to the parent region
            w["parent_region"] = w.soil_id.map(kept.parent_region)
            w["parent_share"] = w.soil_id.map(kept.parent_share)
        w["exported"] = w.soil_id.isin(ok_ids)
        done(8, layers=s.layers_mm or "SoilGrids 6 layers")
        files = apsim.export_vercye(self.p("apsimx"), nodes, w[w.exported], self._template()) if ok_ids else []
        done(9, files=len(files), errors=[r["soil_id"] for r in reports if r["status"] == "ERROR"])
        if s.simulations and ok_ids and upto >= 10:
            say(10, "weather and simulations", 0)
            sims = self._simulations(nodes, w[w.exported], kept, log, lambda f: say(10, "NASA POWER weather", f))
            done(10, **sims)
            if s.lai_at_build:
                try:
                    info = self.fetch_lai(lambda m, f: say(10, m, f))
                    log["steps"]["11 Sentinel-2 LAI"] = info
                    log.setdefault("warnings", []).extend(info["warnings"])
                except Exception as e:  # noqa: BLE001  the soils are done; LAI can be fetched again later
                    log.setdefault("warnings", []).append(f"Sentinel-2 LAI not fetched ({e})")
        say(10 if s.simulations else 9, "done", 1.0)
        return self._finish(log)

    def _simulations(self, nodes, w, kept, log, prog) -> dict:
        """Step 10 (Alsace 08-09): one weather point per region = crop-weighted centroid of its kept soils (the
        dominant soil's if they lie > 40 km apart), NASA POWER -> <Region>.met, then <Region>.apsimx with one
        simulation per soil, clock, weather and management set: open in APSIM and press Run."""
        s = self.settings
        out = self.p("apsimx", "simulations")
        out.mkdir(parents=True, exist_ok=True)
        regions, pts, warn = {}, [], log.setdefault("warnings", [])
        old = [f for f in out.iterdir() if f.is_file()]
        if old:            # files of the previous build (e.g. its clusters <Region>_C1..): kept aside, never mixed
            keep = out / "old_builds" / time.strftime("%Y%m%d_%H%M%S")
            keep.mkdir(parents=True, exist_ok=True)
            for f in old:
                shutil.move(str(f), keep / f.name)
            if (out / "apsim_logs").is_dir():
                shutil.move(str(out / "apsim_logs"), keep / "apsim_logs")
        groups = list(w.groupby("region", sort=False))
        for i, (region, g) in enumerate(groups):
            k = kept.loc[g.soil_id]
            ok = k.lat.notna() & k.lon.notna()
            lat = lon = None
            if ok.any():
                kk, ww = k[ok], k[ok].weight.astype(float)
                lat, lon = float((kk.lat * ww).sum() / ww.sum()), float((kk.lon * ww).sum() / ww.sum())
                spread = np.hypot((kk.lat - lat) * 111, (kk.lon - lon) * 111 * np.cos(np.radians(lat))).max()
                if spread > 40:
                    top = kk.weight.astype(float).idxmax()
                    lat, lon = float(kk.lat[top]), float(kk.lon[top])
            w0, start, end = weather.default_period(lat, s.sim_start, s.sim_end)
            rs = apsim.safe_name(region)
            info = dict(lat=lat, lon=lon, start=start, end=end, met=None)
            d = None
            if s.weather == "nasa_power" and lat is not None:
                met = out / f"{rs}.met"
                try:
                    d = weather.fetch_power(lat, lon, w0, end)
                    weather.write_met(met, d, lat, lon, f"{region} - NASA POWER daily (community AG), "
                                      f"{d.index[0].date()} to {d.index[-1].date()}")
                    info.update(met=met.name, end=min(end, d.index[-1].strftime("%Y-%m-%d")))
                except Exception as e:  # noqa: BLE001  no weather: the template's is kept, and said so
                    d = None
                    warn.append(f"{region}: NASA POWER weather failed ({e}); the template's weather is kept")
            clim = weather.climate(d, lat)
            info["climate"] = clim
            if s.management != "template" and (s.management == "builtin" or not self._template()):
                warn.extend(f"{region}: {x}" for x in weather.sowing(clim, parcels.CROP_HABIT.get(s.crop_type))["warnings"])
            regions[region] = info
            pts.append(dict(region=region, lat=lat, lon=lon, weather=info["met"] or "template",
                            start=info["start"], end=info["end"], climate=clim["zone"], climate_from=clim["source"],
                            tcold_C=clim["tcold"], twarm_C=clim["twarm"], rain_year_mm=clim["rain_year"],
                            season_rain_mm=clim["season_rain"]))
            prog((i + 1) / len(groups))
        pd.DataFrame(pts).to_csv(out / "weather_points.csv", index=False)
        legend = apsim.build_simulations(out, nodes, w, self._template(), regions, s)
        warn.extend(apsim.harvest_warnings(legend))
        return dict(apsimx=len({r["file"] for r in legend}), simulations=len(legend),
                    met=sum(1 for r in regions.values() if r["met"]))

    def mask_for(self, region) -> tuple:
        """(path, crop value, column, codes, origin) of the mask used for a region: its own, else the study mask,
        else the fallback. column/codes only for parcel (vector) masks such as the RPG."""
        rm = (self.region_masks or {}).get(region)
        if rm and rm.get("path"):
            return (rm["path"], int(rm.get("value", self.settings.crop_mask_value)), rm.get("column"),
                    tuple(rm.get("codes") or ()), "region mask")
        if self.mask_file:
            mf = self.mask_file if Path(self.mask_file).is_absolute() else str(self.p(self.mask_file))
            return (mf, self.settings.crop_mask_value, self.settings.mask_column,
                    tuple(self.settings.mask_codes or ()), "study mask")
        return None, self.settings.crop_mask_value, None, (), self.settings.mask_fallback

    def _sync_fallback(self, log=None):
        """No mask file: the fallback follows the place and crop (WorldCereal layer outside France), so a build
        started without pressing "Generate crop mask" uses the same source as the button."""
        s = self.settings
        if self.mask_file or s.mask_fallback == "none":
            return
        try:
            src = self.mask_source()
        except Exception:  # noqa: BLE001
            return
        if src["kind"] == "worldcereal":
            if src.get("replaced") and log is not None:
                log.setdefault("warnings", []).append(
                    f"'{parcels.crop_info(src['replaced'])['label']}' cannot be isolated by WorldCereal: "
                    f"'{src['crop']['label']}' used")
            s.crop_type, s.mask_fallback = src["crop_key"], f"worldcereal:{src['product']}"
        elif not s.mask_fallback.startswith("worldcover"):
            s.mask_fallback = "worldcover"
        self.save()

    def _crop(self, reg, grid, land, log, prog):
        """Step 03 per region: own mask > study mask > fallback (WorldCover or whole region)."""
        n, (_, _, w, h) = len(reg), grid
        crop = np.zeros((n, h, w), "float32")
        checks_, groups = [], {}
        for i, r in enumerate(reg.region):
            groups.setdefault(self.mask_for(r), []).append(i)
        for (path, value, column, codes, origin), idx in groups.items():
            sub = reg.iloc[idx]
            if path and cropmask.is_vector(path):
                a, c = cropmask.crop_from_vector(path, sub, grid, column, list(codes), progress=prog)
            elif path:
                a, c = cropmask.crop_from_mask(path, sub, grid, value, prog)
            elif origin.startswith("worldcereal:"):
                try:
                    a, c = worldcereal.crop_from_worldcereal(sub, grid, origin.split(":", 1)[1], prog)
                except Exception as e:  # noqa: BLE001  catalogue or tiler down: WorldCover so the user is never stuck
                    log.setdefault("warnings", []).append(f"WorldCereal unavailable ({e}); ESA WorldCover cropland "
                                                          "(all crops) used instead")
                    try:
                        a, c = cropmask.crop_from_worldcover(sub, grid, prog)
                    except Exception as e2:  # noqa: BLE001
                        log["warnings"].append(f"WorldCover unavailable ({e2}); whole region area used")
                        a, c = cropmask.crop_everywhere(sub, grid, land)
            elif origin == "worldcover":
                try:
                    a, c = cropmask.crop_from_worldcover(sub, grid, prog)
                except Exception as e:  # noqa: BLE001
                    log.setdefault("warnings", []).append(f"WorldCover unavailable ({e}); whole region area used")
                    a, c = cropmask.crop_everywhere(sub, grid, land)
            else:
                a, c = cropmask.crop_everywhere(sub, grid, land)
            crop[idx] = a
            c["mask_origin"] = origin
            checks_.append(c)
        chk = pd.concat(checks_, ignore_index=True).set_index("region").loc[list(reg.region)].reset_index()
        return crop, chk

    def _crop_signature(self, reg, grid) -> dict:
        """What step 03 depends on: regions, masks (with file size/date), grid. Same signature = reuse."""
        def fsig(path):
            p = Path(path) if path else None
            if p and not p.is_absolute():
                p = self.p(path)
            return [str(path), p.stat().st_size, int(p.stat().st_mtime)] if p and p.exists() else [str(path)]
        masks = {r: list(self.mask_for(r)) for r in reg.region}
        return dict(regions=fsig(self.regions_file), names=list(reg.region),
                    masks={r: [fsig(m[0])] + [str(x) for x in m[1:]] for r, m in masks.items()},
                    grid=[str(grid[0]), list(grid[1])[:6], grid[2], grid[3]], min_crop=self.settings.min_crop_ha)

    # ---------------------------------------------------------- mask and clusters buttons
    def mask_source(self) -> dict:
        """Country (chosen, or from the area's location), the mask source for the chosen crop, and the crops
        that can be chosen there (outside France: only what WorldCereal isolates)."""
        s = self.settings
        country = (s.country or "").upper()
        reg = self.regions()
        geom = reg.to_crs(4326).geometry.union_all() if reg is not None and len(reg) else None
        if not country:
            if geom is not None:
                c = geom.representative_point()
                country = parcels.country_of(c.x, c.y) or ""
            elif self.points:
                country = parcels.country_of(self.points[0]["lon"], self.points[0]["lat"]) or ""
        src = parcels.source_for(country, s.crop_type, geom)
        crop = parcels.crop_info(src.get("crop_key") or s.crop_type)
        lat = geom.representative_point().y if geom is not None else (self.points[0]["lat"] if self.points else None)
        cv = apsim.cultivars_for(crop["key"], lat)
        return dict(country=country, crop=crop, habit=next(iter(cv)) if len(cv) == 1 else None, cultivars=cv,
                    **src)

    def generate_mask(self, progress: Progress | None = None) -> dict:
        """Button "Generate crop mask": fetch the parcels of the chosen crop (France: RPG) or fall back on
        WorldCover, then run steps 01-03: crop hectares per SoilGrids 250 m pixel (crop_by_region.tif)."""
        prog = progress or (lambda m, f: None)
        if self.points:
            raise ValueError("points have no crop mask: draw an area or import regions")
        reg = self.regions()
        if reg is None or reg.empty:
            raise ValueError("no area yet: import regions or draw a box first")
        s, src = self.settings, self.mask_source()
        info = dict(source=src)
        s.crop = src["crop"]["apsim"]
        if src["kind"] == "rpg":
            geom = reg.to_crs(4326).geometry.union_all()
            out = self.p("inputs", f"rpg_{src['crop']['key']}.gpkg")
            prog("03 crop mask · RPG parcels (IGN API Carto)", 0)
            try:
                got = parcels.fetch_rpg(geom, src["crop"]["codes"], out, s.rpg_year,
                                        lambda m, f: prog(f"03 crop mask · {m}", 0.6 * f))
                info["rpg"] = got
                if got["parcels"] == 0:
                    raise RuntimeError(f"no {src['crop']['label']} field in the area for RPG {got['year']}")
                self.mask_file = str(out.relative_to(self.folder))
                s.mask_column, s.mask_codes = "code_cultu", list(src["crop"]["codes"])
            except Exception as e:  # noqa: BLE001  API down: WorldCover so the user is never stuck
                info["warning"] = f"RPG unavailable ({e}); ESA WorldCover cropland used instead"
                self.mask_file, s.mask_column, s.mask_codes = None, None, []
                s.mask_fallback = "worldcover"
        elif src["kind"] in ("worldcover", "worldcereal"):
            if not (self.mask_file and Path(self.mask_file).is_absolute()):   # keep a mask the user gave
                self.mask_file, s.mask_column, s.mask_codes = None, None, []
            if src["kind"] == "worldcereal":
                if src.get("replaced"):
                    info["warning"] = (f"'{parcels.crop_info(src['replaced'])['label']}' cannot be isolated by "
                                       f"WorldCereal here: '{src['crop']['label']}' used (see the WorldCereal annex)")
                    s.crop_type = src["crop_key"]
                s.mask_fallback = f"worldcereal:{src['product']}"
            else:
                s.mask_fallback = "worldcover"
        self.save()
        log = self.run(3, lambda m, f: prog(m, 0.6 + 0.4 * f) if src["kind"] == "rpg" else prog(m, f))
        chk = pd.read_csv(self.p("crop_check.csv"))
        info.update(crop_ha=round(float(chk.filter(like="soilgrid").sum(axis=1).sum()), 1),
                    regions=json.loads(chk.to_json(orient="records")), warnings=log.get("warnings", []))
        if info.get("warning"):
            info["warnings"].insert(0, info["warning"])
        self.p("crop_mask_info.json").write_text(json.dumps(info, indent=1, default=str))
        return info

    def generate_clusters(self, k: int | None = None, progress: Progress | None = None) -> dict:
        """Button "Generate clusters": k-means sub-regions of the crop's 250 m soil pixels (steps 01-04)."""
        s = self.settings
        if k:
            s.subregion_k = int(k)
        s.subregions = "clusters"
        self.save()
        if not self.p("crop_by_region.tif").exists():
            self.generate_mask(lambda m, f: (progress or (lambda *_: None))(m, 0.5 * f))
        log = self.run(4, progress)
        sub = pd.read_csv(self.p("subregions.csv"))
        cover = self._cluster_cover(sub)
        if cover < MIN_PARTITION and s.min_crop_ha > 0.01:
            # small crop patches (< min_crop_ha per 250 m cell) left out: keep every crop pixel
            s.min_crop_ha = 0.01
            self.save()
            log = self.run(4, progress)
            sub = pd.read_csv(self.p("subregions.csv"))
            cover = self._cluster_cover(sub)
        warn = log.get("warnings", [])
        if cover < MIN_PARTITION:
            warn.append(f"the clusters hold {100 * cover:.0f} % of the crop mask only (below "
                        f"{100 * MIN_PARTITION:.0f} %): the rest is on SoilGrids no-data (towns, water)")
        return dict(k=s.subregion_k, clusters=json.loads(sub.to_json(orient="records")),
                    mask_share=round(cover, 4), warnings=warn)

    def _cluster_cover(self, sub) -> float:
        import rasterio
        with rasterio.open(self.p("crop_by_region.tif")) as src:
            tot = float(src.read().sum())
        return float(sub.crop_ha.sum()) / tot if tot else 0.0

    def crop_cells(self) -> dict:
        """The crop mask on the SoilGrids grid as GeoJSON 250 m cells (crop ha, share of the cell)."""
        return json.loads(gzip.decompress(self.crop_cells_gz()))

    def crop_key(self) -> str | None:
        """Changes whenever the crop mask raster is rewritten (the app refetches the cells only then)."""
        k = file_key(self.p("crop_by_region.tif"))
        return f"{k[0]}-{k[1]}" if k else None

    def crop_cells_gz(self) -> bytes:
        """crop_cells() as gzipped JSON bytes, cached in crop_cells.json.gz next to the raster (rebuilt when the
        raster changes; .gz files are left out of the study zip)."""
        key = self.crop_key()
        cache = self.p("crop_cells.json.gz")
        if key is None:
            return gzip.compress(b'{"type": "FeatureCollection", "features": []}')
        tag = key.encode() + b"\n"
        if cache.exists():
            data = cache.read_bytes()
            if data.startswith(tag):
                return data[len(tag):]
        body = gzip.compress(json.dumps(self._crop_cells_dict(), separators=(",", ":")).encode(), compresslevel=5)
        tmp = cache.with_suffix(f".{threading.get_ident()}.tmp")
        tmp.write_bytes(tag + body)
        tmp.replace(cache)
        return body

    def _crop_cells_dict(self) -> dict:
        import rasterio
        from pyproj import Transformer
        with rasterio.open(self.p("crop_by_region.tif")) as src:
            a, tr, crs = src.read().sum(axis=0), src.transform, src.crs
        t = Transformer.from_crs(crs, "EPSG:4326", always_xy=True)
        cell_ha = abs(tr.a * tr.e) / 1e4
        r, c = np.nonzero(a > 0)
        if not len(r):
            return dict(type="FeatureCollection", features=[], cell_ha=round(cell_ha, 2))
        # the 5 corners of every cell (same order as before: x0y0, x1y0, x1y1, x0y1, x0y0), one transform call
        x0, x1 = tr.c + c * tr.a, tr.c + (c + 1) * tr.a
        y0, y1 = tr.f + r * tr.e, tr.f + (r + 1) * tr.e
        X, Y = t.transform(np.stack([x0, x1, x1, x0, x0], 1).ravel(), np.stack([y0, y0, y1, y1, y0], 1).ravel())
        X, Y = [round(v, 6) for v in X.tolist()], [round(v, 6) for v in Y.tolist()]
        ha = a[r, c].astype(float)
        feats = [dict(type="Feature", properties=dict(crop_ha=round(h, 2), share=round(h / cell_ha, 3)),
                      geometry=dict(type="Polygon", coordinates=[[[X[j], Y[j]] for j in range(5 * i, 5 * i + 5)]]))
                 for i, h in enumerate(ha.tolist())]
        return dict(type="FeatureCollection", features=feats, cell_ha=round(cell_ha, 2))

    # ---------------------------------------------------------- APSIM inputs and defaults (tabs)
    def apsim_inputs(self, simulation: str | None = None) -> dict:
        leg_p = self.p("apsimx", "simulations", "legend.csv")
        if not leg_p.exists():
            raise ValueError("no simulations yet: run Build soils first")
        leg = pd.read_csv(leg_p)
        row = leg[leg.simulation == simulation].iloc[0] if simulation in set(leg.simulation) else leg.iloc[0]
        rows = apsim.simulation_inputs(self.p("apsimx", "simulations", row.file), row.simulation, self.settings)
        return dict(simulation=row.simulation, simulations=list(leg.simulation), rows=rows,
                    counts={g: sum(r["group"] == g for r in rows) for g in ("deduced", "default")})

    def defaults(self) -> dict:
        """Defaults tab: every value the soil builder does not take from the data (soil defaults, management,
        all other settings by step), each editable, and the presets (current one, modified or not, list)."""
        s, ov = self.settings, self.settings.apsim_defaults or {}
        rows = [dict(key=k, value=apsim.dflt(s, k), default=v[0], unit=v[1], field=v[2], help=v[3],
                     changed=k in ov or (k == "SoilCNRatio" and s.soil_cn_ratio != 12.0), kind="soil",
                     section="Soil (APSIM soil node)", in_preset=True)
                for k, v in apsim.DEFAULTS.items()]
        base = Settings()
        rows += [dict(key=k, value=getattr(s, k), default=getattr(base, k), unit=v[0], field=f"Manager.{v[1]}",
                      help=v[2], changed=getattr(s, k) != getattr(base, k), kind="management",
                      section="Management (sowing, fertiliser)", in_preset=True)
                 for k, v in apsim.MGMT_DEFAULTS.items()]
        shown = set(apsim.MGMT_DEFAULTS) | {"soil_cn_ratio"}
        rows += [dict(key=c["key"], value=getattr(s, c["key"]), default=c["default"], unit="", field="",
                      help=c["help"] or presets.HELP.get(c["key"], ""), changed=getattr(s, c["key"]) != c["default"],
                      kind="setting", section=c["section"], in_preset=c["in_preset"])
                 for c in presets.catalogue() if c["key"] not in shown]
        cur = presets.all_presets().get(s.preset)
        return dict(rows=rows, preset=dict(id=s.preset, label=cur["label"] if cur else s.preset,
                                           crop=(cur or {}).get("crop", ""), user=bool(cur and cur.get("user")), exists=cur is not None,
                                           modified=presets.modified(s)),
                    presets=presets.table())

    def set_defaults(self, values: dict | None = None, reset: bool = False) -> dict:
        s = self.settings
        if reset:
            presets.apply(s, "auto")
            s.soil_cn_ratio = Settings().soil_cn_ratio
        keys = {c["key"] for c in presets.catalogue()}
        for k, v in (values or {}).items():
            if k in apsim.MGMT_DEFAULTS:
                setattr(s, k, float(v))
            elif k in apsim.DEFAULTS:
                d = apsim.DEFAULTS[k][0]
                if isinstance(d, list):
                    vals = [float(x) for x in (v if isinstance(v, list) else str(v).split(","))]
                    if len(vals) != len(d):
                        raise ValueError(f"{k}: {len(d)} values expected (depths {apsim.EX_MID} cm)")
                    v = vals
                elif isinstance(v, list) or (isinstance(v, str) and "," in v):    # a depth profile (SWCON, C:N)
                    vals = [float(x) for x in (v if isinstance(v, list) else str(v).split(","))]
                    if len(vals) != len(apsim.EX_MID):
                        raise ValueError(f"{k}: one number, or {len(apsim.EX_MID)} values at {apsim.EX_MID} cm")
                    v = vals
                else:
                    v = float(v)
                ov = dict(s.apsim_defaults or {})
                if v == d:
                    ov.pop(k, None)
                else:
                    ov[k] = v
                s.apsim_defaults = ov
            elif k in keys:
                v = presets.parse_value(k, v)
                if k == "layers_mm" and v and layers.validate(v):
                    raise ValueError("layers_mm: " + "; ".join(layers.validate(v)))
                if k == "sowing_dates" and v and not (isinstance(v, dict) and all(
                        isinstance(w, list) and len(w) == 2 for w in v.values())):
                    raise ValueError('sowing_dates: {"Early": ["1-oct", "25-oct"], ...} or {}')
                s.update({k: v})
            else:
                raise KeyError(f"unknown setting '{k}'")
        self.save()
        return self.defaults()

    def preset_action(self, action: str, name: str | None = None, pid: str | None = None) -> dict:
        """Defaults tab buttons: apply / save_new / save / delete a preset."""
        s = self.settings
        if action == "apply":
            presets.apply(s, pid)
        elif action == "save_new":
            presets.save(s, name=name)
        elif action == "save":
            presets.save(s, pid=pid or s.preset)
        elif action == "delete":
            presets.delete(pid or s.preset)
            if s.preset == (pid or s.preset):
                s.preset = "auto"
        else:
            raise ValueError(f"unknown preset action '{action}'")
        self.save()
        return self.defaults()

    def lai_figure(self, region=None, start=None, end=None, mode="overlay") -> bytes:
        from . import figures
        obs = pd.read_csv(self.p("lai", "lai_obs.csv")) if self.p("lai", "lai_obs.csv").exists() else pd.DataFrame()
        sim = pd.read_csv(self.p("lai", "lai_sim.csv")) if self.p("lai", "lai_sim.csv").exists() else None
        if obs.empty and sim is None:
            raise ValueError("no LAI yet: fetch the Sentinel-2 LAI and/or upload the APSIM .db")
        regs = list(dict.fromkeys((list(obs.region) if len(obs) else []) + (list(sim.region) if sim is not None else [])))
        return figures.lai_figure(obs, sim, region or regs[0], start or None, end or None, mode)

    def lai_csv(self, region=None, start=None, end=None) -> str:
        """Both LAI curves, one row per date: Sentinel-2 (median, p25, p75, mean, clear share) and APSIM."""
        obs = pd.read_csv(self.p("lai", "lai_obs.csv")) if self.p("lai", "lai_obs.csv").exists() else pd.DataFrame()
        sim = pd.read_csv(self.p("lai", "lai_sim.csv")) if self.p("lai", "lai_sim.csv").exists() else pd.DataFrame()
        if obs.empty and sim.empty:
            raise ValueError("no LAI yet: fetch the Sentinel-2 LAI and/or upload the APSIM .db")
        keep = [c for c in ("region", "date", "lai_median", "lai_p25", "lai_p75", "lai_mean", "clear_frac",
                            "n_clear_px", "tiles") if c in obs]
        o = obs[keep].rename(columns={c: f"s2_{c}" for c in keep if c not in ("region", "date")}) if len(obs) \
            else pd.DataFrame(columns=["region", "date"])
        sm = sim.rename(columns={"lai_sim": "apsim_lai"}) if len(sim) else pd.DataFrame(columns=["region", "date"])
        d = o.merge(sm, on=["region", "date"], how="outer").sort_values(["region", "date"])
        if region:
            d = d[d.region == region]
        if start:
            d = d[d.date >= start]
        if end:
            d = d[d.date <= end]
        return d.to_csv(index=False)

    def _template(self):
        return self.p(self.template_file) if self.template_file else None

    def _points_profiles(self, say):
        rows, place, sel = [], {}, []
        props = self.settings.all_props
        say(2, f"SoilGrids at {len(self.points)} point(s)", 0)
        try:
            got = soilgrids.point_profiles(self.points, props, search_m=self.settings.point_search_m)
        except Exception:  # noqa: BLE001  COGs unreachable: ISRIC REST API, one point at a time
            got = {pt["name"]: dict(df=soilgrids.point_profile_rest(pt["lat"], pt["lon"], props), shift_m=0,
                                    lat=pt["lat"], lon=pt["lon"]) for pt in self.points}
        notes = []
        errs = got.pop("_errors", {})
        if errs:
            notes.append(f"SoilGrids layers unavailable: {', '.join(sorted(errs))} (left out)")
        for i, pt in enumerate(self.points, 1):
            g = got[pt["name"]]
            d = g["df"]
            if d is None or d[d.property == "clay"].value.isna().all():
                notes.append(f"{pt['name']}: no SoilGrids data within "
                             f"{self.settings.point_search_m:g} m (water, town or ice): skipped")
                continue
            if g["shift_m"]:
                notes.append(f"{pt['name']}: no data at the point (town/water); nearest soil pixel used, "
                             f"{g['shift_m']} m away ({g['lat']:.4f}, {g['lon']:.4f})")
            sid = f"P{i}S1"
            rows.append(profiles.point_as_profile(d, sid, pt["name"]))
            place[pt["name"]] = ptf_regions.locate(g["lat"], g["lon"])
            sel.append(dict(region=pt["name"], region_id=i, rank=1, soil_class=rows[-1].soil_class.iloc[0],
                            crop_ha=np.nan, share=1.0, cum_share=1.0, kept=True, weight=1.0, soil_id=sid,
                            lat=g["lat"], lon=g["lon"], shift_m=g["shift_m"]))
        self._point_notes = notes
        if not rows:
            raise RuntimeError("no SoilGrids data at any point: " + "; ".join(notes))
        prof = pd.concat(rows, ignore_index=True)
        sel = pd.DataFrame(sel)
        prof.to_csv(self.p("soil_profiles.csv"), index=False)
        sel.to_csv(self.p("soils_by_region.csv"), index=False)
        return prof, place, sel

    def _finish(self, log):
        import importlib.metadata as md
        vers = {}
        for pkg in ("numpy", "pandas", "rasterio", "geopandas", "rosetta-soil"):
            try:
                vers[pkg] = md.version(pkg)
            except md.PackageNotFoundError:
                vers[pkg] = None
        log.update(tool=f"soil_builder {__version__}", python=platform.python_version(), packages=vers,
                   settings=self.settings.to_dict(), finished=time.strftime("%Y-%m-%dT%H:%M:%S"),
                   workbook="data/ptf_by_region.xlsx (PTF par région APSIM SoilGrids, 18 Oct 2026)")
        self.p("run_log.json").write_text(json.dumps(log, indent=1, default=str))
        return log

    # ---------------------------------------------------------- step 11: observed LAI (Sentinel-2)
    def lai_targets(self) -> list[dict]:
        """One target per simulated region or cluster: geometry (lon/lat), crop mask, period, cluster cells."""
        from shapely.geometry import Point
        import geopandas as gpd
        leg_p = self.p("apsimx", "simulations", "legend.csv")
        if not leg_p.exists():
            raise ValueError("no simulations yet: run Build soils first (step 10)")
        leg = pd.read_csv(leg_p)
        s = self.settings
        out = []
        if self.points:
            pts = {p["name"]: p for p in self.points}
            for reg, g in leg.groupby("region", sort=False):
                pt = pts.get(reg)
                if pt is None:
                    continue
                geom = gpd.GeoSeries([Point(pt["lon"], pt["lat"])], crs=4326).to_crs(
                    lai.utm_crs(pt["lon"], pt["lat"])).buffer(50).to_crs(4326).iloc[0]
                out.append(dict(region=reg, geom=geom, mask=(None, 1, None, (), "none"), cells=None,
                                start=g.start.iloc[0], end=g.end.iloc[0]))
            return out
        reg = self.regions().to_crs(4326).set_index("region")
        px = cells_by = soil_grid = None
        if "parent_region" in leg and leg.parent_region.notna().any():
            import rasterio
            px = pd.read_csv(self.p("pixels.csv.gz"))
            cells_by = {r: set(zip(g.row, g.col)) for r, g in px.groupby("region")}
            with rasterio.open(self.p("crop_by_region.tif")) as src:
                soil_grid = (src.crs, src.transform)
        for r, g in leg.groupby("region", sort=False):
            parent = g.parent_region.iloc[0] if "parent_region" in g and pd.notna(g.parent_region.iloc[0]) else r
            out.append(dict(region=r, geom=reg.loc[parent].geometry, mask=self.mask_for(parent),
                            cells=cells_by.get(r) if cells_by else None, soil_grid=soil_grid,
                            start=g.start.iloc[0], end=g.end.iloc[0]))
        return out

    def lai_period(self, t: dict | None = None) -> tuple[str, str]:
        """Period of the Sentinel-2 LAI: lai_start / lai_end when set, else the Start / End of the simulation
        (step 5, sim_start / sim_end) when set, else the simulation period written at Build soils."""
        s = self.settings
        pick = lambda own, sim, built: str(own if own not in ("auto", "", None) else
                                           sim if sim not in ("auto", "", None) else built)[:10]
        return (pick(s.lai_start, s.sim_start, (t or {}).get("start", "")),
                pick(s.lai_end, s.sim_end, (t or {}).get("end", "")))

    def _lai_cache(self, t) -> Path:
        """Saved Sentinel-2 dates of one region and period: a cancelled fetch resumes from here."""
        s, (start, end) = self.settings, self.lai_period(t)
        return self.p("lai", "regions", f"{re.sub(r'[^A-Za-z0-9_-]+', '_', str(t['region']))}_{start}_{end}_"
                                        f"{s.lai_resolution}m_{s.lai_max_cloud:g}cc_{s.lai_min_valid:g}.csv")

    def fetch_lai(self, progress: Progress | None = None, regions: list[str] | None = None) -> dict:
        """Sentinel-2 LAI over the crop pixels of every simulated region, over its simulation period."""
        prog = progress or (lambda m, f: None)
        s = self.settings
        out_dir = self.p("lai")
        out_dir.mkdir(exist_ok=True)
        targets = [t for t in self.lai_targets() if not regions or t["region"] in regions]
        frames, warn = [], []
        for i, t in enumerate(targets):
            start, end = self.lai_period(t)
            prog(f"11 Sentinel-2 LAI · {t['region']} (region {i + 1}/{len(targets)}) · {start} to {end}",
                 i / len(targets))
            # each region is saved as soon as it is read: a cancelled or interrupted fetch resumes where it stopped
            cache = self._lai_cache(t)
            if cache.exists():
                d = pd.read_csv(cache)
                d["kept"] = d.kept.astype(bool)
                d.insert(0, "region", t["region"])
                frames.append(d)
                continue
            try:
                todo = sum(1 for tt in targets[i + 1:] if not self._lai_cache(tt).exists())

                def rprog(f, m=None, eta=None, rate=None, dates=None, i=i, t=t, todo=todo):
                    # time left = this region's dates left + the regions still to read, assumed as long as this one
                    if eta is not None and getattr(self, "eta", None):
                        self.eta(eta + todo * (dates or 0) * (rate or 0))
                    prog(f"11 Sentinel-2 LAI · {t['region']} (region {i + 1}/{len(targets)})"
                         + (f" · {m}" if m else ""), (i + f) / len(targets))
                d = lai.observed_lai(t["geom"], t["mask"], start, end, s, t["cells"], t.get("soil_grid"), rprog,
                                     stop=getattr(self, "stop", None))
            except lai.Cancelled:
                raise
            except Exception as e:  # noqa: BLE001
                warn.append(f"{t['region']}: Sentinel-2 LAI failed ({e})")
                continue
            note = d.attrs.get("note")
            if note and not (self.points and note.startswith("only")):   # a point is a 50 m buffer by design
                warn.append(f"{t['region']}: {note}")
            if "error" in d and d.error.notna().any():
                n_err = int(d.error.notna().sum())
                first = d.error.dropna().iloc[0][:120]
                warn.append(f"{t['region']}: {n_err} of {len(d)} dates could not be read ({first})")
            cache.parent.mkdir(exist_ok=True)
            d.to_csv(cache, index=False)
            d.insert(0, "region", t["region"])
            frames.append(d)
        if not frames:
            raise RuntimeError("; ".join(warn) or "no region to process")
        allr = pd.concat(frames, ignore_index=True).sort_values(["region", "date"])
        allr.to_csv(out_dir / "lai_dates.csv", index=False)
        obs = allr[allr.kept].drop(columns=[c for c in ("error",) if c in allr])
        obs.to_csv(out_dir / "lai_obs.csv", index=False)
        info = dict(regions=len(frames), scenes=int(allr.scenes.sum()), dates=int(len(allr)), kept=int(len(obs)),
                    warnings=warn, method="SNAP S2ToolBox LAI network (as vercye 20 m), Sentinel-2 L2A, MPC")
        self.p("lai", "lai_log.json").write_text(json.dumps(info, indent=1))
        prog("11 Sentinel-2 LAI · done", 1.0)
        return info

    def compare_lai(self, db_paths) -> dict:
        """Simulated (APSIM .db) vs observed LAI, per region: lai/lai_compare.csv, lai/lai_metrics.csv."""
        obs_p = self.p("lai", "lai_obs.csv")
        if not obs_p.exists():
            raise ValueError("no observed LAI yet: fetch the Sentinel-2 LAI first")
        leg = pd.read_csv(self.p("apsimx", "simulations", "legend.csv"))
        sim = lai.simulated_lai(db_paths, leg)
        sim.to_csv(self.p("lai", "lai_sim.csv"), index=False)
        obs = pd.read_csv(obs_p)
        obs["kept"] = obs.kept.astype(bool)
        pairs, met = lai.compare(obs, sim)
        pairs.to_csv(self.p("lai", "lai_compare.csv"), index=False)
        met.to_csv(self.p("lai", "lai_metrics.csv"), index=False)
        return dict(metrics=json.loads(met.to_json(orient="records")), pairs=len(pairs))

    # ---------------------------------------------------------- yield of the whole area (tab Yield)
    YIELD_TABLES = ("summary", "by_year", "by_region", "by_soil", "region_year", "sowing", "observed",
                    "observed_metrics")

    def add_yield_files(self, files: list[tuple[str, bytes]]) -> dict:
        """APSIM .db (or a .zip of them) -> yield/db/; a .csv -> yield/observed_input.csv (observed yields).
        Then compute_yield()."""
        d = self.p("yield", "db")
        for name, data in files:
            low = name.lower()
            if observed.is_saa(name):                     # the Agreste SAA, dropped by hand
                observed.save_saa(name, data)
                continue
            if low.endswith(".csv"):
                yields.read_observed(data)                        # fails early on a wrong file
                self.p("yield").mkdir(exist_ok=True)
                self.p("yield", "observed_input.csv").write_bytes(data)
            else:
                yields.unpack(name, data, d)
        return self.compute_yield()

    def fetch_observed(self, source: str | None = None, progress: Progress | None = None) -> dict:
        """Observed yields of every region of the study from the public statistics (observed.py), written to
        yield/observed_input.csv (one series per region and one for the whole area), then compute_yield()."""
        import geopandas as gpd
        prog = progress or (lambda m, f: None)
        leg_p = self.p("apsimx", "simulations", "legend.csv")
        if not leg_p.exists():
            raise ValueError("no simulations yet: run Build soils first")
        if self.regions_file:
            reg = self.regions()
        elif self.points:
            reg = gpd.GeoDataFrame(dict(region=[p["name"] for p in self.points]), crs=4326,
                                   geometry=gpd.points_from_xy([p["lon"] for p in self.points], [p["lat"] for p in self.points]))
        else:
            raise ValueError("no area: choose the regions or points first")
        crop = self.settings.crop_type if self.settings.crop_type in observed.CROPS else \
            observed.CROP_OF_APSIM.get(self.settings.crop, "wheat_all")
        series, notes = observed.fetch(reg, crop, source or self.settings.observed_source,
                                       say=lambda m: prog(m, 0.5), admin_units=parcels.admin_units)
        if series.empty:
            raise ValueError("no observed yields found: " + "; ".join(notes[-3:]))
        leg = pd.read_csv(leg_p)
        parent = leg.parent_region.fillna(leg.region) if "parent_region" in leg else leg.region
        parents = sorted(set(parent))
        chk = pd.read_csv(self.p("crop_check.csv")) if self.p("crop_check.csv").exists() else None
        col = next((c for c in ("crop_ha_soilgrid", "crop_ha_mask", "crop_ha") if chk is not None and c in chk), None)
        crop_ha = chk.set_index("region")[col].to_dict() if col else {}
        series = series[series.region.isin(parents)]
        zone = observed.whole_area(series, crop_ha, yields.ZONE)
        # the Yield tab has a zone per user region when there are several, or when the region is split in
        # clusters (zone "Whole area" + the region): the observed series go to every zone shown
        per_region = len(parents) > 1 or bool((parent != leg.region).any())
        out = pd.concat([series, zone], ignore_index=True) if per_region else zone
        self.p("yield").mkdir(exist_ok=True)
        out.rename(columns={"year": "harvest_year"})[["region", "harvest_year", "yield_t_ha", "source", "units"]] \
            .round(3).to_csv(self.p("yield", "observed_input.csv"), index=False)
        (self.p("yield", "observed_notes.json")).write_text(json.dumps(notes, indent=1))
        prog("observed yields · comparing", 0.9)
        info = self.compute_yield() if any(self.p("yield", "db").glob("*.db")) else {}
        info["warnings"] = notes
        info["observed_years"] = [int(series.year.min()), int(series.year.max())]
        return info

    def clear_yield(self, what: str = "all") -> dict:
        """Forget the .db files (what='db'), the observed yields ('observed') or everything ('all')."""
        y = self.p("yield")
        if what in ("db", "all") and (y / "db").is_dir():
            shutil.rmtree(y / "db")
        if what in ("observed", "all"):
            (y / "observed_input.csv").unlink(missing_ok=True)
            (y / "observed_notes.json").unlink(missing_ok=True)
        for k in self.YIELD_TABLES:
            (y / f"{k}.csv").unlink(missing_ok=True)
        (y / "yield_info.json").unlink(missing_ok=True)
        if what == "observed" and any((y / "db").glob("*.db")):
            return self.compute_yield()
        return {}

    def compute_yield(self) -> dict:
        """Area-weighted yield and production of the whole area from yield/db/*.db: yield/*.csv + yield_info.json."""
        leg_p = self.p("apsimx", "simulations", "legend.csv")
        if not leg_p.exists():
            raise ValueError("no simulations yet: run Build soils, then the .apsimx in APSIM")
        dbs = sorted(self.p("yield", "db").glob("*.db"))
        if not dbs:
            raise ValueError("no APSIM .db yet: add the .db files APSIM wrote next to the .apsimx")
        rep, bad = [], []
        for p in dbs:
            try:
                rep.append(yields.read_db(p))
            except Exception as e:  # noqa: BLE001  a wrong file is said, the others still count
                bad.append(f"{p.name}: {e}")
        rep = [r for r in rep if len(r)]
        if not rep:
            raise ValueError("no harvest in the .db files" + (f" ({bad[0]})" if bad else "") +
                             ": the period may hold no full season (step 5, Start / End)")
        leg = pd.read_csv(leg_p)
        sub = pd.read_csv(self.p("subregions.csv")) if self.p("subregions.csv").exists() else None
        chk = pd.read_csv(self.p("crop_check.csv")) if self.p("crop_check.csv").exists() else None
        obs_p = self.p("yield", "observed_input.csv")
        obs = yields.read_observed(obs_p.read_bytes()) if obs_p.exists() else None
        r = yields.compute(pd.concat(rep, ignore_index=True), leg, yields.region_areas(leg, sub, chk), obs)
        y = self.p("yield")
        for k in self.YIELD_TABLES:
            f = y / f"{k}.csv"
            if len(r[k]):
                r[k].round(4).to_csv(f, index=False)
            else:
                f.unlink(missing_ok=True)
        on = self.p("yield", "observed_notes.json")
        info = dict(notes=bad + r["notes"] + (json.loads(on.read_text()) if on.exists() and obs_p.exists() else []),
                    levels=r["levels"], area_ha=r["area_ha"], dbs=[p.name for p in dbs],
                    observed=obs_p.exists(), computed=time.strftime("%Y-%m-%d %H:%M"))
        (y / "yield_info.json").write_text(json.dumps(info, indent=1, default=float))
        return info

    # ---------------------------------------------------------- run APSIM (tab APSIM)
    def apsim_status(self) -> dict:
        """Tab APSIM: where APSIM is, the .apsimx to run and the .db already there."""
        d = self.p("apsimx", "simulations")
        files = sorted({r for r in pd.read_csv(d / "legend.csv").file}) if (d / "legend.csv").exists() else []
        return dict(models=apsim_run.find_models(self.settings.apsim_exe), files=files,
                    dbs=[f for f in (Path(x).stem + ".db" for x in files) if (d / f).exists()],
                    download=apsim_run.DOWNLOAD_URL)

    def run_apsim(self, progress: Progress | None = None, stop: Callable[[], bool] | None = None) -> dict:
        """Every <Region>.apsimx of the last Build soils through APSIM's Models, each .db checked (harvests),
        then the .db with harvests -> yield/db/ and compute_yield(). Report in apsimx/simulations/apsim_run.json."""
        prog = progress or (lambda m, f: None)
        d = self.p("apsimx", "simulations")
        if not (d / "legend.csv").exists():
            raise ValueError("no simulations yet: run Build soils first")
        names = sorted(set(pd.read_csv(d / "legend.csv").file))
        files = [d / n for n in names if (d / n).exists()]
        if not files:
            raise ValueError("the .apsimx of the last Build soils are missing: run Build soils again")
        models = apsim_run.find_models(self.settings.apsim_exe)
        if not models["found"]:
            raise ValueError(models["message"])
        t0 = time.strftime("%Y-%m-%d %H:%M")
        rep_p = d / "apsim_run.json"
        rep_p.unlink(missing_ok=True)
        say = lambda m, f: prog(m, 0.95 * f)                           # noqa: E731  the last 5 % = Yield
        try:
            runs = apsim_run.run_files(files, models, d / "apsim_logs", say, stop)
        except apsim_run.Cancelled:
            raise lai.Cancelled()
        good = [r for r in runs if r["status"] == "ok"]
        info = dict(started=t0, finished=time.strftime("%Y-%m-%d %H:%M"), models=models["path"],
                    version=models["version"], files=runs, n_ok=len(good), n_files=len(runs),
                    harvests=sum(r["harvests"] for r in runs))
        warnings = [f"{r['file']}: {r['message']}" for r in runs if r["status"] != "ok"]
        if good:
            prog("APSIM · reading the yields", 0.96)
            y = self.p("yield", "db")
            if y.is_dir():
                shutil.rmtree(y)                                        # the .db of this run only
            y.mkdir(parents=True)
            for r in good:
                shutil.copy2(d / r["db"], y / r["db"])
            try:
                yi = self.compute_yield()
                info["yield"] = dict(area_ha=yi.get("area_ha"), levels=yi.get("levels"))
                warnings += yi.get("notes", [])
            except ValueError as e:
                warnings.append(f"Yield: {e}")
        info["warnings"] = warnings
        rep_p.write_text(json.dumps(info, indent=1, default=str))
        if not good:
            raise ValueError("APSIM ran but no .db holds a harvest: " + (warnings[0] if warnings else "?"))
        return info

    # ---------------------------------------------------------- results for the UI
    def results(self) -> dict:
        """Every result file the app shows, parsed once and reused until the file changes (memo_read). Values
        are JSON-safe already (NaN -> None)."""
        r = {}
        sel = memo_read(self.p("soils_by_region.csv"), "records", _csv_records)
        if sel is not None:
            r["soils"] = sel
        for key, f in (("plans", "ptf_plans.json"), ("checks", "apsim/checks.json"), ("log", "run_log.json"),
                       ("trace", "apsim/traceability.json"), ("yield_info", "yield/yield_info.json"),
                       ("apsim_run", "apsimx/simulations/apsim_run.json")):
            d = memo_read(self.p(f), "json", _json_file)
            if d is not None:
                r[key] = d
        for key, f in (("layers", "apsim/apsim_layers.csv"), ("ptf", "ptf_layers.csv"), ("crop", "crop_check.csv"),
                       ("simulations", "apsimx/simulations/legend.csv"),
                       ("weather_points", "apsimx/simulations/weather_points.csv"),
                       ("subregions", "subregions.csv"), ("lai_obs", "lai/lai_obs.csv"),
                       ("lai_sim", "lai/lai_sim.csv"), ("lai_metrics", "lai/lai_metrics.csv"),
                       *((f"yield_{k}", f"yield/{k}.csv") for k in self.YIELD_TABLES)):
            d = memo_read(self.p(f), "records", _csv_records)
            if d is not None:
                r[key] = d
        return r
