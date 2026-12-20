"""Pedotransfer functions (PTF): soil layer -> LL15, DUL, SAT (m3/m3) and KS (mm/day).

Every PTF takes the same vectorised inputs (numpy arrays, one value per layer):
    clay, sand, silt [%], oc [%], bd [g/cm3], topsoil [bool], and optionally cec [cmol/kg],
    wv0010 / wv0033 / wv1500 [m3/m3] (SoilGrids water-retention layers)
and the suction used for DUL (``dul_kpa``). It returns a dict of arrays LL15, DUL, SAT, KS.

Implemented here (status as in the "PTF par region" workbook, "Inventaire PTF"):
    saxton_rawls_2006   Saxton & Rawls 2006 (SSSAJ 70:1569). VeRCYe / apsimx "SR". Code from Alsace 05_ptf.py
    rosetta3            Rosetta3 H3 (Zhang & Schaap 2017), via the `rosetta-soil` package (USDA-ARS weights)
    hypres_1999         Wosten et al. 1999 continuous HYPRES, ported from LWFBrook90R::hydpar_hypres
    cosby_1984          Cosby et al. 1984 (Campbell curve); KS checked, theta_s/b/psi_s TO VERIFY
    rawls_brakensiek_1985  Brooks-Corey parameters + Ks (Rawls & Brakensiek 1985). TO VERIFY
    gupta_larson_1979   theta at -10/-33/-1500 kPa (Gupta & Larson 1979). TO VERIFY. SAT/KS from S&R
    soilgrids_wv        SoilGrids 2.0 wv0010/wv0033/wv1500 maps (apsimx default). SAT/KS from S&R
    euptfv2             Szabo et al. 2021, through R (package euptf2) when Rscript + euptf2 are installed
Not executable (equations or inputs missing), kept in the catalogue so the choice is traceable:
    tomasella_2000, hybras, hodnett_tomasella_2002, adhikary_2008, patil_2010, dai_2013, wang_2012,
    padarian_2014, smap_2024, eu_soilhydrogrids.
"""
from __future__ import annotations

import json
import shutil
import subprocess
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

import numpy as np

KPA_TO_CM = 10.197
PD = 2.65                                   # particle density, g/cm3
Arr = np.ndarray


def _a(x) -> Arr:
    return np.atleast_1d(np.asarray(x, dtype=float))


def vg_theta(thr, ths, alpha, n, kpa):
    """van Genuchten (m = 1 - 1/n) water content at a suction in kPa; alpha in 1/cm."""
    h = kpa * KPA_TO_CM
    m = 1 - 1 / n
    return thr + (ths - thr) / (1 + (alpha * h) ** n) ** m


# ---------------------------------------------------------------------------- Saxton & Rawls 2006
def saxton_rawls_2006(clay, sand, silt, oc, bd, topsoil, dul_kpa=33.0, oc_to_om=1.724, **_):
    S, Cc = _a(sand) / 100, _a(clay) / 100
    OM = np.minimum(oc_to_om * _a(oc), 8.0)                       # valid for OM <= 8 %
    t1500 = -0.024*S + 0.487*Cc + 0.006*OM + 0.005*S*OM - 0.013*Cc*OM + 0.068*S*Cc + 0.031
    th1500 = t1500 + (0.14*t1500 - 0.02)
    t33 = -0.251*S + 0.195*Cc + 0.011*OM + 0.006*S*OM - 0.027*Cc*OM + 0.452*S*Cc + 0.299
    th33 = t33 + (1.283*t33**2 - 0.374*t33 - 0.015)
    ts33 = 0.278*S + 0.034*Cc + 0.022*OM - 0.018*S*OM - 0.027*Cc*OM - 0.584*S*Cc + 0.078
    ths33 = ts33 + (0.636*ts33 - 0.107)
    thS = th33 + ths33 - 0.097*S + 0.043
    rhoN = (1 - thS) * PD
    DF = np.clip(_a(bd) / rhoN, 0.9, 1.3)                         # density factor, valid range
    thS_df = 1 - rhoN * DF / PD
    th33_df = th33 - 0.2 * (thS - thS_df)
    B = (np.log(1500) - np.log(33)) / (np.log(th33_df) - np.log(th1500))
    ks = 1930 * np.clip(thS_df - th33_df, 1e-6, None) ** (3 - 1 / B) * 24     # mm/h -> mm/d
    if dul_kpa == 33:
        dul = th33_df
    else:                                                         # eqs 3 + 11 (air entry), TO VERIFY
        pet = -21.67*S - 27.93*Cc - 81.97*ths33 + 71.12*S*ths33 + 8.29*Cc*ths33 + 14.05*S*Cc + 27.16
        pe = np.maximum(pet + (0.02*pet**2 - 0.113*pet - 0.70), 0.0)
        lin = th33_df + (33 - dul_kpa) * (thS_df - th33_df) / (33 - pe)
        dul = np.where(dul_kpa > pe, lin, thS_df)
    return dict(LL15=th1500, DUL=dul, SAT=thS_df, KS=ks)


# ---------------------------------------------------------------------------- HYPRES (Wosten 1999)
def _hypres_one(clay, silt, bd, oc, topsoil, humconv=1.72):
    import math
    clay, silt, bd = clay / 100, silt / 100, bd * 1000
    h = 0.001 if oc < 0.1 else oc / 100
    if clay > 0.6 and h > 0.18:
        h = 0.18
    if clay <= 0.6 and h > 0.12 + 0.1 * clay:
        h = 0.12 + 0.1 * clay
    h *= humconv
    bd, clay, silt = max(bd, 500), max(clay, 0.005), max(silt, 0.005)
    t = 1.0 if topsoil else 0.0
    ths = (0.7919 + 0.1691 * clay - 0.00029619 * bd - 0.01491 * silt * silt + 0.821 * h * h
           + 0.0002427 / clay + 0.0001113 / silt + 0.01472 * math.log(silt * 100) - 0.733 * h * clay
           - 0.0000619 * bd * clay - 0.0001183 * bd * h - 0.01664 * t * silt)
    alpha = math.exp(-14.96 + 3.135 * clay + 3.51 * silt + 64.6 * h + 0.01529 * bd - 0.192 * t
                     - 0.000004671 * bd * bd - 7.81 * clay * clay - 68.7 * h * h + 0.000449 / h
                     + 0.0663 * math.log(100 * silt) + 0.1482 * math.log(100 * h) - 0.004546 * bd * silt
                     - 0.04852 * bd * h + 0.673 * t * clay)
    n = math.exp(-25.23 - 2.195 * clay + 0.74 * silt - 19.4 * h + 0.0455 * bd - 0.00000724 * bd * bd
                 + 3.658 * clay * clay + 28.85 * h * h - 12810 / bd - 0.001524 / silt - 0.0001958 / h
                 - 0.2876 * math.log(silt * 100) - 0.0709 * math.log(100 * h) - 44.6 * math.log(bd / 1000)
                 - 0.002264 * bd * clay + 0.00896 * bd * h + 0.718 * t * clay) + 1
    ks = math.exp(7.755 + 3.52 * silt + 0.93 * t - 0.000000967 * bd * bd - 4.84 * clay * clay
                  - 3.22 * silt * silt + 0.001 / (silt * 100) - 0.0748 / (h * 100) - 0.643 * math.log(silt * 100)
                  - 0.001398 * bd * clay - 0.01673 * bd * h + 2.986 * t * clay - 3.305 * t * silt) * 10
    return ths, alpha, n, ks


def hypres_1999(clay, sand, silt, oc, bd, topsoil, dul_kpa=33.0, **_):
    rows = [_hypres_one(c, s, b, o, t) for c, s, b, o, t in
            zip(_a(clay), _a(silt), _a(bd), _a(oc), np.broadcast_to(topsoil, _a(clay).shape))]
    ths, alpha, n, ks = (np.array(v) for v in zip(*rows))
    return dict(LL15=vg_theta(0, ths, alpha, n, 1500), DUL=vg_theta(0, ths, alpha, n, dul_kpa), SAT=ths, KS=ks)


# ---------------------------------------------------------------------------- Cosby 1984
def cosby_1984(clay, sand, silt, oc, bd, topsoil, dul_kpa=33.0, **_):
    clay, sand, silt = _a(clay), _a(sand), _a(silt)
    ths = (50.5 - 0.142 * sand - 0.037 * clay) / 100                # TO VERIFY (Table 4)
    b = 3.10 + 0.157 * clay - 0.003 * sand                          # TO VERIFY
    psis = 10 ** (1.54 - 0.0095 * sand + 0.0063 * silt)             # cm, TO VERIFY
    th = lambda kpa: ths * np.minimum(1.0, (kpa * KPA_TO_CM / psis) ** (-1 / b))
    ks = 60.96 * 10 ** (-0.6 + 0.0126 * sand - 0.0064 * clay) * 10  # in/h -> mm/d (checked)
    return dict(LL15=th(1500), DUL=th(dul_kpa), SAT=ths, KS=ks)


# ---------------------------------------------------------------------------- Rawls & Brakensiek 1985
def rawls_brakensiek_1985(clay, sand, silt, oc, bd, topsoil, dul_kpa=33.0, **_):
    """Brooks-Corey from sand, clay, porosity (Rawls & Brakensiek 1985; WEPP). Valid 5<S<70, 5<C<60. TO VERIFY."""
    S, C = np.clip(_a(sand), 5, 70), np.clip(_a(clay), 5, 60)
    P = 1 - _a(bd) / PD
    thr = (-0.0182482 + 0.00087269*S + 0.00513488*C + 0.02939286*P - 0.00015395*C**2
           - 0.0010827*S*P - 0.00018233*C**2*P**2 + 0.00030703*C**2*P - 0.0023584*P**2*C)
    hb = np.exp(5.3396738 + 0.1845038*C - 2.48394546*P - 0.00213853*C**2 - 0.04356349*S*P
                - 0.61745089*C*P + 0.00143598*S**2*P**2 - 0.00855375*C**2*P**2 - 0.00001282*S**2*C
                + 0.00895359*C**2*P - 0.00072472*S**2*P + 0.0000054*C**2*S + 0.50028060*P**2*C)
    lam = np.exp(-0.7842831 + 0.0177544*S - 1.062498*P - 0.00005304*S**2 - 0.00273493*C**2
                 + 1.11134946*P**2 - 0.03088295*S*P + 0.00026587*S**2*P**2 - 0.00610522*C**2*P**2
                 - 0.00000235*S**2*C + 0.00798746*C**2*P - 0.00674491*P**2*C)
    ks = np.exp(19.52348*P - 8.96847 - 0.028212*C + 0.00018107*S**2 - 0.0094125*C**2 - 8.395215*P**2
                + 0.077718*S*P - 0.00298*S**2*P**2 - 0.019492*C**2*P**2 + 0.0000173*S**2*C
                + 0.02733*C**2*P + 0.001434*S**2*P - 0.0000035*C**2*S) * 240      # cm/h -> mm/d
    thr = np.clip(thr, 0, None)
    th = lambda kpa: np.where(kpa * KPA_TO_CM > hb, thr + (P - thr) * (hb / (kpa * KPA_TO_CM)) ** lam, P)
    return dict(LL15=th(1500), DUL=th(dul_kpa), SAT=P, KS=ks)


# ---------------------------------------------------------------------------- Gupta & Larson 1979
_GL = {10: (0.005018, 0.008548, 0.008833, 0.004966, -0.2423),      # (sand, silt, clay, OM, BD), TO VERIFY
       33: (0.003075, 0.005886, 0.008039, 0.002208, -0.1434),
       1500: (-0.000059, 0.001142, 0.005766, 0.002228, 0.02671)}


def gupta_larson_1979(clay, sand, silt, oc, bd, topsoil, dul_kpa=33.0, oc_to_om=1.724, **kw):
    om = oc_to_om * _a(oc)
    th = {k: a*_a(sand) + b*_a(silt) + c*_a(clay) + d*om + e*_a(bd) for k, (a, b, c, d, e) in _GL.items()}
    sr = saxton_rawls_2006(clay, sand, silt, oc, bd, topsoil, 33.0, oc_to_om)
    dul = th[10] if dul_kpa <= 10 else th[33] if dul_kpa >= 33 else np.interp(dul_kpa, [10, 33], [0, 1]) * (th[33] - th[10]) + th[10]
    return dict(LL15=th[1500], DUL=dul, SAT=sr["SAT"], KS=sr["KS"])


# ---------------------------------------------------------------------------- Rosetta3 H3
def rosetta3(clay, sand, silt, oc, bd, topsoil, dul_kpa=33.0, **_):
    from rosetta import rosetta as _ros                   # pip install rosetta-soil
    X = np.column_stack([_a(sand), _a(silt), _a(clay), _a(bd)])
    mean, _sd, _codes = _ros(3, X.tolist())
    thr, ths, alpha, n, ks = mean[:, 0], mean[:, 1], mean[:, 2], mean[:, 3], mean[:, 4]
    return dict(LL15=vg_theta(thr, ths, alpha, n, 1500), DUL=vg_theta(thr, ths, alpha, n, dul_kpa),
                SAT=ths, KS=ks * 10)                       # cm/d -> mm/d


def _rosetta_ok() -> bool:
    try:
        import rosetta  # noqa: F401
        return True
    except ImportError:
        return False


# ---------------------------------------------------------------------------- SoilGrids wv layers
def soilgrids_wv(clay, sand, silt, oc, bd, topsoil, dul_kpa=33.0, wv0010=None, wv0033=None, wv1500=None, **kw):
    if wv0033 is None or wv1500 is None:
        raise ValueError("SoilGrids wv layers not downloaded")
    w10, w33, w1500 = _a(wv0010) if wv0010 is not None else None, _a(wv0033), _a(wv1500)
    dul = w33 if dul_kpa >= 33 or w10 is None else w10 if dul_kpa <= 10 else \
        w10 + (w33 - w10) * (dul_kpa - 10) / 23
    sr = saxton_rawls_2006(clay, sand, silt, oc, bd, topsoil, 33.0, kw.get("oc_to_om", 1.724))
    return dict(LL15=w1500, DUL=dul, SAT=np.maximum(sr["SAT"], dul + 0.02), KS=sr["KS"])


# ---------------------------------------------------------------------------- euptfv2 (R)
# euptf2 (github.com/tkdweber/euptf2): random forests trained on EU-HYDI. Predictors are named USSAND, USSILT,
# USCLAY, DEPTH_M (mean sampling depth in CM, e.g. 10 for 0-20 cm), OC (%), BD (g/cm3), PH_H2O, CACO3 (%),
# CEC (cmol/kg). For each target the package's which_PTF() picks the best PTF for the predictors supplied
# (Szabo et al. 2021, Table 11); the output column is "<target>_<PTFnn>", rows keyed by OBS_ID.
_R_SCRIPT = r"""
suppressMessages({library(euptf2); library(jsonlite)})
a <- commandArgs(TRUE); d <- read.csv(a[1])
pred <- setdiff(names(d), "SAMPLE_ID")
out <- list(); used <- list(); err <- list()
for (tg in c("THS", "FC", "FC_2", "WP", "KS")) {
  ptf <- try({invisible(capture.output(w <- which_PTF(predictor = pred, target = tg))); as.character(w[[1]][1])},
             silent = TRUE)
  if (inherits(ptf, "try-error")) { err[[tg]] <- as.character(ptf); next }
  r <- try(suppressWarnings(euptfFun(ptf = ptf, predictor = d[, pred], target = tg, query = "predictions")),
           silent = TRUE)
  if (inherits(r, "try-error")) { err[[tg]] <- as.character(r); next }
  v <- rep(NA_real_, nrow(d)); v[r$OBS_ID] <- r[[paste(tg, ptf, sep = "_")]]
  out[[tg]] <- v; used[[tg]] <- ptf
}
write(toJSON(list(values = out, ptf = used, errors = err), digits = 6, na = "null", auto_unbox = TRUE), a[2])
"""
R_PACKAGES = ("jsonlite", "plyr", "stringr", "data.table", "ranger", "Rdpack", "glue")
LAST_EUPTF: dict = {}                     # PTF numbers used by the last call (traceability)


def euptfv2(clay, sand, silt, oc, bd, topsoil, dul_kpa=33.0, depth_m=None, ph=None, cec=None, **_):
    """Szabo et al. 2021 through R euptf2. DUL = FC (-330 cm, 33 kPa) or FC_2 (-100 cm, 10 kPa)."""
    import pandas as pd
    n = _a(clay).size
    d = pd.DataFrame(dict(SAMPLE_ID=range(1, n + 1), DEPTH_M=_a(depth_m if depth_m is not None else np.zeros(n)) * 100,
                          USSAND=_a(sand), USSILT=_a(silt), USCLAY=_a(clay), OC=_a(oc), BD=_a(bd)))
    for col, v in (("PH_H2O", ph), ("CEC", cec)):     # optional predictors: only when known on every layer
        if v is not None and np.isfinite(_a(v)).all():
            d[col] = _a(v)
    d = d.loc[:, [c for c in d if c in ("SAMPLE_ID", "DEPTH_M", "USSAND", "USSILT", "USCLAY") or d[c].notna().all()]]
    with tempfile.TemporaryDirectory() as t:
        inp, out, scr = Path(t, "in.csv"), Path(t, "out.json"), Path(t, "run.R")
        d.to_csv(inp, index=False)
        scr.write_text(_R_SCRIPT)
        p = subprocess.run([_rscript(), str(scr), str(inp), str(out)], capture_output=True, text=True, timeout=900)
        if p.returncode or not out.exists():
            raise RuntimeError(f"euptf2 (R) failed: {(p.stderr or p.stdout)[-400:]}")
        r = json.loads(out.read_text(encoding="utf-8"))
    vals = {k: np.array([np.nan if x is None else x for x in v], dtype=float) for k, v in r["values"].items()}
    LAST_EUPTF.clear()
    LAST_EUPTF.update(r.get("ptf", {}))
    need = ["THS", "WP", "KS", "FC_2" if dul_kpa <= 10 else "FC"]
    miss = [k for k in need if k not in vals]
    if miss:
        raise RuntimeError(f"euptf2 gave no {', '.join(miss)}: {r.get('errors')}")
    return dict(LL15=vals["WP"], DUL=vals[need[3]], SAT=vals["THS"], KS=vals["KS"] * 10)   # cm/d -> mm/d


def _rscript() -> str:
    """Rscript on PATH, else the usual macOS / Windows / Linux locations."""
    for c in (shutil.which("Rscript"), "/usr/local/bin/Rscript", "/opt/homebrew/bin/Rscript",
              "/Library/Frameworks/R.framework/Resources/bin/Rscript", "/usr/bin/Rscript",
              *sorted(Path("C:/Program Files/R").glob("R-*/bin/Rscript.exe"), reverse=True)):
        if c and Path(c).exists():
            return str(c)
    return "Rscript"


_EUPTF_STATE: dict = {}


def euptf_status(refresh: bool = False) -> str:
    """'ok', 'no_r' (R not installed) or 'no_package' (R present, euptf2 missing). Cached."""
    if refresh or "s" not in _EUPTF_STATE:
        r = _rscript()
        if not Path(r).exists() and not shutil.which(r):
            _EUPTF_STATE["s"] = "no_r"
        else:
            try:
                ok = subprocess.run([r, "-e", "suppressMessages({library(euptf2); library(jsonlite)})"],
                                    capture_output=True, timeout=120).returncode == 0
            except Exception:  # noqa: BLE001
                ok = False
            _EUPTF_STATE["s"] = "ok" if ok else "no_package"
    return _EUPTF_STATE["s"]


def _euptf_ok() -> bool:
    return euptf_status() == "ok"


def install_euptf(log=print) -> str:
    """Installs the R packages euptf2 needs, then euptf2 itself, in the user R library. Needs R already.
    Two macOS pitfalls are handled: Homebrew R compiling with -std=gnu23 that an older clang rejects (retry with a
    temporary Makevars, C in gnu17; the user's ~/.R/Makevars is not touched), and a stale GitHub token in the git
    credentials (euptf2 is downloaded anonymously from codeload.github.com, then installed from the local file)."""
    import sys
    import urllib.request
    r = _rscript()
    if not Path(r).exists() and not shutil.which(r):
        raise RuntimeError("R is not installed. macOS: brew install r (or https://cloud.r-project.org/bin/macosx/); "
                           "Windows: https://cloud.r-project.org/bin/windows/base/; Linux: apt install r-base")
    pk = ", ".join(f'"{x}"' for x in R_PACKAGES)
    pre = ('lib <- Sys.getenv("R_LIBS_USER"); dir.create(lib, recursive = TRUE, showWarnings = FALSE); '
           '.libPaths(c(lib, .libPaths())); ')
    deps = pre + (f'need <- setdiff(c({pk}), rownames(installed.packages())); '
                  'if (length(need)) install.packages(need, lib = lib, repos = "https://cloud.r-project.org"); '
                  f'miss <- setdiff(c({pk}), rownames(installed.packages())); '
                  'if (length(miss)) stop("not installed: ", paste(miss, collapse = ", "))')

    def rcall(code, env=None):
        p = subprocess.run([r, "-e", code], capture_output=True, text=True, timeout=3600, env=env)
        log((p.stdout or "")[-1500:])
        return p

    with tempfile.TemporaryDirectory() as t:
        log("1/2 R packages from CRAN (jsonlite, ranger, data.table, ...)")
        p = rcall(deps)
        if p.returncode and sys.platform == "darwin" and "gnu23" in (p.stderr + p.stdout):
            mk = Path(t, "Makevars")
            mk.write_text("CC = clang -std=gnu17\nCFLAGS = -O2\n")
            log("   clang rejects -std=gnu23: retrying with C in gnu17 (temporary Makevars)")
            env = dict(**__import__("os").environ, R_MAKEVARS_USER=str(mk))
            p = rcall(deps, env)
        if p.returncode:
            raise RuntimeError(f"CRAN packages failed: {(p.stderr or '')[-1500:]}")
        log("2/2 euptf2 from GitHub (about 170 MB)")
        tgz = Path(t, "euptf2.tar.gz")
        req = urllib.request.Request("https://codeload.github.com/tkdweber/euptf2/tar.gz/refs/heads/master",
                                     headers={"User-Agent": "soilbuilder"})
        with urllib.request.urlopen(req, timeout=1800) as resp, open(tgz, "wb") as f:
            shutil.copyfileobj(resp, f)
        p = rcall(pre + f'install.packages("{tgz.as_posix()}", lib = lib, repos = NULL, type = "source"); '
                        'library(euptf2); cat("euptf2", as.character(packageVersion("euptf2")), "OK\\n")')
        if p.returncode:
            raise RuntimeError(f"euptf2 install failed: {(p.stderr or '')[-1500:]}")
    return euptf_status(refresh=True)


# ---------------------------------------------------------------------------- catalogue
@dataclass
class PTFInfo:
    id: str
    name: str                    # exactly as in the workbook "Classement détaillé"
    reference: str
    origin: str
    func: Callable | None = None
    available: Callable[[], bool] = field(default=lambda: True)
    clay_max: float | None = None
    om_max: float | None = None
    note: str = ""
    label: str = ""              # short display name (defaults to the workbook name)

    @property
    def executable(self) -> bool:
        return self.func is not None and bool(self.available())


CATALOGUE: dict[str, PTFInfo] = {p.id: p for p in [
    PTFInfo("saxton_rawls_2006", "Saxton & Rawls (2006)", "Saxton & Rawls 2006, SSSAJ 70:1569-1578",
            "North America", saxton_rawls_2006, clay_max=60, om_max=8, note="VeRCYe/apsimx 'SR' default"),
    PTFInfo("rosetta3", "Rosetta (2001) / Rosetta3 (2017)", "Zhang & Schaap 2017, J. Hydrol. 547:39-53 (H3)",
            "North America + Europe", rosetta3, _rosetta_ok, note="H3: sand, silt, clay, BD", label="Rosetta3 H3 (2017)"),
    PTFInfo("euptfv2", "euptfv2 (2021)", "Szabo et al. 2021, GMD 14:151-175", "Europe", euptfv2, _euptf_ok,
            note="needs R + euptf2 (python -m soilbuilder setup-r)"),
    PTFInfo("hypres_1999", "HYPRES (1999)", "Wosten et al. 1999, Geoderma 90:169-185", "Europe", hypres_1999,
            note="Alsace primary; avoid in Central/Eastern Europe (workbook)"),
    PTFInfo("cosby_1984", "Cosby et al. (1984)", "Cosby et al. 1984, WRR 20:682-690", "North America", cosby_1984,
            note="theta_s/b/psi_s coefficients to verify"),
    PTFInfo("rawls_brakensiek_1985", "Rawls & Brakensiek (1985)", "Rawls & Brakensiek 1985, ASCE Watershed Mgmt",
            "North America", rawls_brakensiek_1985, clay_max=60, note="coefficients to verify; workbook: for LL15"),
    PTFInfo("gupta_larson_1979", "Gupta & Larson (1979)", "Gupta & Larson 1979, WRR 15:1633-1635",
            "North America", gupta_larson_1979, note="coefficients to verify; SAT, KS from Saxton & Rawls"),
    PTFInfo("soilgrids_wv", "Couches SoilGrids wv (ISRIC)", "Turek et al. 2023 / ISRIC SoilGrids wv0010-wv1500",
            "Global", soilgrids_wv, note="apsimx default; SAT, KS from Saxton & Rawls"),
    # Not executable from SoilGrids alone (equations not available here, or inputs SoilGrids lacks)
    PTFInfo("eu_soilhydrogrids", "EU-SoilHydroGrids (Tóth 2017)", "Toth et al. 2017", "Europe",
            note="gridded product, not downloaded by this tool"),
    PTFInfo("tomasella_2000", "Tomasella et al. (2000)", "Tomasella et al. 2000, SSSAJ 64:327", "South America",
            note="needs fine/coarse sand (not in SoilGrids)"),
    PTFInfo("hybras", "HYBRAS, Ottoni (2018, 2019)", "Ottoni et al. 2018", "South America", note="equations not retrieved"),
    PTFInfo("hodnett_tomasella_2002", "Hodnett & Tomasella (2002)", "Hodnett & Tomasella 2002, Geoderma 108:155",
            "Tropics", note="coefficients not retrieved"),
    PTFInfo("adhikary_2008", "Adhikary et al. (2008)", "Adhikary et al. 2008", "South Asia", note="equations to retrieve"),
    PTFInfo("patil_2010", "Patil et al. (2010)", "Patil et al. 2010", "South Asia", note="Vertisols; equations to retrieve"),
    PTFInfo("dai_2013", "Dai et al. (2013/2019), jeu maillé", "Dai et al. 2013/2019", "East Asia",
            note="gridded product, not downloaded"),
    PTFInfo("wang_2012", "Wang, Shao & Liu (2012)", "Wang et al. 2012", "East Asia", note="needs altitude; no LL15"),
    PTFInfo("padarian_2014", "Padarian (2014)", "Padarian et al. 2014", "Oceania", note="DUL coefficients to retrieve"),
    PTFInfo("smap_2024", "S-map, McNeill (2024)", "McNeill et al. 2024", "Oceania", note="S-map Online, no SoilGrids inputs"),
]}
BY_NAME = {p.name: p.id for p in CATALOGUE.values()}


def executable_ids() -> list[str]:
    return [k for k, p in CATALOGUE.items() if p.executable]


def run(ptf_id: str, **inputs) -> dict[str, Arr]:
    p = CATALOGUE[ptf_id]
    if not p.executable:
        raise RuntimeError(f"PTF {ptf_id} is not executable here ({p.note})")
    out = p.func(**inputs)
    return {k: np.asarray(v, dtype=float) for k, v in out.items()}
