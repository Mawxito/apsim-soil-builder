"""Command line.  python -m soilbuilder <command> ...

  init   STUDY [--regions FILE --column NAME] [--mask TIF] [--template APSIMX] [--point NAME LAT LON ...]
  run    STUDY [--upto N] [--set key=value ...] [--force-download]
  ptf    --lat LAT --lon LON          which PTF plan applies here (no download)
  serve  [--port 8765] [--studies DIR]   web interface
"""
from __future__ import annotations

import argparse
import json
import sys

from . import ptf_regions
from .pipeline import Study


def main(argv=None):
    ap = argparse.ArgumentParser(prog="soilbuilder", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("init")
    a.add_argument("study")
    a.add_argument("--regions")
    a.add_argument("--column")
    a.add_argument("--layer")
    a.add_argument("--mask")
    a.add_argument("--template")
    a.add_argument("--point", nargs=3, action="append", metavar=("NAME", "LAT", "LON"))
    a.add_argument("--set", nargs="*", default=[])
    r = sub.add_parser("run")
    r.add_argument("study")
    r.add_argument("--upto", type=int, default=10)
    r.add_argument("--set", nargs="*", default=[])
    r.add_argument("--force-download", action="store_true")
    p = sub.add_parser("ptf")
    p.add_argument("--lat", type=float, required=True)
    p.add_argument("--lon", type=float, required=True)
    s = sub.add_parser("serve")
    s.add_argument("--port", type=int, default=8765)
    s.add_argument("--host", default="127.0.0.1")
    s.add_argument("--studies", default="studies")
    l_ = sub.add_parser("lai", help="step 11: Sentinel-2 LAI over each simulated region (Planetary Computer)")
    l_.add_argument("study")
    l_.add_argument("--region", action="append", help="only these regions (repeatable)")
    c_ = sub.add_parser("compare-lai", help="simulated (APSIM .db) vs observed Sentinel-2 LAI")
    c_.add_argument("study")
    c_.add_argument("--db", action="append", required=True, help="APSIM output .db (repeatable)")
    m_ = sub.add_parser("mask", help="crop mask for the study's place and crop (France: RPG via IGN), on the 250 m grid")
    m_.add_argument("study")
    m_.add_argument("--crop", help="wheat, durum, wheat_all, barley, maize, rapeseed, sunflower, soybean, potato, oats, cropland")
    m_.add_argument("--country", help="ISO code, e.g. FR (default: from the area)")
    k_ = sub.add_parser("clusters", help="k soil clusters of the crop's 250 m cells")
    k_.add_argument("study")
    k_.add_argument("-k", type=int, default=None)
    sub.add_parser("setup-r", help="install the R package euptf2 (euptfv2, first choice in Europe); needs R")
    a_ = ap.parse_args(argv)
    if getattr(a_, "study", None):                 # user presets saved by the app next to the studies
        from pathlib import Path
        from . import presets
        presets.USER_PATH = Path(a_.study).resolve().parent / "presets.json"

    if a_.cmd == "init":
        st = Study.open(a_.study)
        st.settings.update(dict(kv.split("=", 1) for kv in a_.set))
        if a_.regions:
            st.set_regions(a_.regions, a_.column, a_.layer)
        if a_.point:
            st.set_points([dict(name=n, lat=float(la), lon=float(lo)) for n, la, lo in a_.point])
        if a_.mask:
            st.mask_file = a_.mask
        if a_.template:
            st.template_file = a_.template
        st.save()
        print(f"study ready: {st.folder}")
    elif a_.cmd == "run":
        st = Study.open(a_.study)
        if a_.set:
            st.settings.update(dict(kv.split("=", 1) for kv in a_.set))
            st.save()
        log = st.run(a_.upto, lambda m, f: print(f"[{f:4.0%}] {m}", file=sys.stderr), a_.force_download)
        print(json.dumps(log.get("steps", {}), indent=1, default=str))
        for w in log.get("warnings", []):
            print("WARNING", w)
    elif a_.cmd == "ptf":
        pl = ptf_regions.locate(a_.lat, a_.lon)
        print(pl)
        if pl.ptf_region:
            print(json.dumps(ptf_regions.plan(pl.ptf_region, pl.iso3).to_dict(), indent=1, ensure_ascii=False))
    elif a_.cmd == "lai":
        st = Study.open(a_.study)
        info = st.fetch_lai(lambda m, f: print(f"\r{m} {100 * f:5.1f} %", end="", flush=True), a_.region)
        print("\n" + json.dumps(info, indent=1))
    elif a_.cmd in ("mask", "clusters"):
        st = Study.open(a_.study)
        say = lambda m, f: print(f"\r{m} {100 * f:5.1f} %", end="", flush=True)
        if a_.cmd == "mask":
            st.settings.update({k: v for k, v in (("crop_type", a_.crop), ("country", a_.country)) if v})
            st.save()
            info = st.generate_mask(say)
        else:
            info = st.generate_clusters(a_.k, say)
        print("\n" + json.dumps(info, indent=1, default=str, ensure_ascii=False))
    elif a_.cmd == "compare-lai":
        st = Study.open(a_.study)
        print(json.dumps(st.compare_lai(a_.db), indent=1))
    elif a_.cmd == "setup-r":
        from . import ptfs
        st = ptfs.euptf_status(refresh=True)
        if st == "ok":
            print("euptf2 already installed: euptfv2 is available")
        else:
            print("euptfv2:", ptfs.install_euptf())
    elif a_.cmd == "serve":
        from .web import serve
        serve(a_.host, a_.port, a_.studies)


if __name__ == "__main__":
    main()
