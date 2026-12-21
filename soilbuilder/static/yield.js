"use strict";
/* Tab "Yield": after Run in APSIM, the .db files -> area-weighted yield and production of the whole selected area
   (crop mask), per year, sowing date, region / cluster and soil, crop indicators, and observed vs simulated. */

const YLD = { level: null, zone: null };
const f1 = v => fmt(v, 1), f2 = v => fmt(v, 2), f0 = v => v == null ? "–" : Math.round(v).toLocaleString("en-US").replace(/,/g, " ");
const doyDate = d => { if (d == null) return "–"; const t = new Date(Date.UTC(2023, 0, 1) + (Math.round(d) - 1) * 864e5);
  return t.toLocaleDateString("en-GB", { day: "numeric", month: "short", timeZone: "UTC" }) };

function yieldActions(has) {
  return `<div class="laiact">
    <label class="file primary-file" title="The .db APSIM writes next to each .apsimx after Run (all of them at once, or a .zip)">Add APSIM .db / .zip<input id="yDb" type="file" accept=".db,.zip" multiple hidden></label>
    ${has ? `<button id="yObsGet" class="ghost" title="Real-life yields of your regions from the public statistics: France = Agreste SAA by département (2010 to last year), EU = Eurostat by NUTS 2 region, elsewhere CY-Bench (subnational statistics) or FAOSTAT (national). Source: Defaults tab, observed_source. Downloads are cached.">Fetch observed yields</button>` : ""}
    <label class="file" title="Your own observed yields: CSV with columns year, yield_t_ha (t/ha, q/ha or kg/ha) and optionally region. Or the Agreste SAA séries longues zip / xlsx if the automatic download is refused.">Observed yields (.csv)<input id="yObs" type="file" accept=".csv,.zip,.xlsx" hidden></label>
    ${has ? `<button id="yRe" class="ghost">Recompute</button><button id="yClr" class="ghost">Clear</button>` : ""}
  </div>`;
}

function yieldHtml() {
  const r = S.study?.results || {}, info = r.yield_info, Sm = r.yield_summary || [];
  if (!r.simulations) return yieldActions(false) + `<p class="empty">No simulations yet. <b>Build soils</b>, then <b>Run APSIM</b> in the <a href="#" data-goto="apsim">APSIM tab</a> (or run the .apsimx in APSIM yourself and add the .db files here).</p>`;
  if (!info || !Sm.length) return yieldActions(!!info) + `<div class="ydrop" id="yDrop"><b>Run APSIM from the <a href="#" data-goto="apsim">APSIM tab</a>, or drop the APSIM .db files here</b><br>
      <span class="hint">APSIM writes one <code>&lt;Region&gt;.db</code> next to each <code>&lt;Region&gt;.apsimx</code> of the last Build soils
      (${new Set(r.simulations.map(x => x.file)).size} file(s) here). Add them all at once, or a .zip of them.</span></div>
      ${info ? notesHtml(info) : ""}${methodHint()}`;
  const levels = info.levels || [...new Set(Sm.map(x => x.sowing_level))];
  const zones = [...new Set(Sm.map(x => x.zone))].sort((a, b) => (a === "Whole area" ? -1 : b === "Whole area" ? 1 : a.localeCompare(b)));
  if (!levels.includes(YLD.level)) YLD.level = levels[0];
  if (!zones.includes(YLD.zone)) YLD.zone = zones[0];
  const s = Sm.find(x => (x.sowing_level ?? "") === YLD.level && x.zone === YLD.zone) || Sm[0];
  const yrs = (r.yield_by_year || []).filter(x => x.zone === YLD.zone).sort((a, b) => a.harvest_year - b.harvest_year);
  const cur = yrs.filter(x => (x.sowing_level ?? "") === YLD.level);
  const lvlName = l => l || "single sowing window";
  const sel = `<div class="laidl">
      ${zones.length > 1 ? `<label>Zone <select id="yZone">${zones.map(z => `<option ${z === YLD.zone ? "selected" : ""}>${esc(z)}</option>`).join("")}</select></label>` : ""}
      ${levels.length > 1 ? `<label>Sowing date <select id="yLvl">${levels.map(l => `<option value="${esc(l)}" ${l === YLD.level ? "selected" : ""}>${esc(l)}</option>`).join("")}</select></label>` : ""}
      <span class="hint">${esc(info.dbs.length)} .db · computed ${esc(info.computed)}${info.observed ? " · observed yields loaded" : ""}</span></div>`;
  const kpi = (label, val, sub, tip) => `<div class="kpi" title="${esc(tip || "")}"><div class="kpl">${label}</div><div class="kpv">${val}</div><div class="kps">${sub || ""}</div></div>`;
  const kpis = `<div class="kpis">
    ${kpi("Mean yield", `${f2(s.yield_mean)} <small>t/ha</small>`, `±${f2(s.yield_sd)} (sd) · CV ${f0(s.yield_cv_pct)} %`, "area-weighted over the crop mask, mean of the harvest years")}
    ${kpi("Production / year", s.production_mean_t == null ? "–" : `${f0(s.production_mean_t)} <small>t</small>`, s.production_total_t == null ? "" : `${f0(s.production_total_t)} t over ${s.yield_n_years} harvests`, "yield × crop area of each region, summed")}
    ${kpi("Crop area", s.crop_ha == null ? "–" : `${f0(s.crop_ha)} <small>ha</small>`, "under the crop mask", "area each simulated region stands for (crop mask on the SoilGrids grid)")}
    ${kpi("Best year", `${s.yield_year_max ?? "–"}`, `${f2(s.yield_max)} t/ha`)}
    ${kpi("Worst year", `${s.yield_year_min ?? "–"}`, `${f2(s.yield_min)} t/ha${s.years_below_fail ? ` · ${s.years_below_fail} yr &lt; 1 t/ha` : ""}`)}
    ${kpi("P10 – P90", `${f1(s.yield_p10)} – ${f1(s.yield_p90)}`, "t/ha, 1 year in 10 below / above", "spread of the yearly yields")}
    ${s.yield_trend_t_ha_yr != null ? kpi("Trend", `${s.yield_trend_t_ha_yr > 0 ? "+" : ""}${f2(s.yield_trend_t_ha_yr)}`, "t/ha per year (linear)", "least-squares slope over the harvest years: weather, not genetics") : ""}
  </div>`;
  const crop = s.biomass_t_ha != null ? `<div class="kpis small">
    ${kpi("Biomass", `${f1(s.biomass_t_ha)} <small>t/ha</small>`, "above ground at harvest")}
    ${kpi("Harvest index", f2(s.harvest_index), "grain / biomass")}
    ${s.protein_pct != null ? kpi("Grain protein", `${f1(s.protein_pct)} <small>%</small>`, "") : ""}
    ${s.tkw_g != null ? kpi("Thousand-kernel wt", `${f1(s.tkw_g)} <small>g</small>`, "") : ""}
    ${s.grains_m2 != null ? kpi("Grains", `${f0(s.grains_m2)} <small>/m²</small>`, "") : ""}
    ${s.grain_n_kg_ha != null ? kpi("Grain N", `${f0(s.grain_n_kg_ha)} <small>kg/ha</small>`, "exported by the grain") : ""}
    ${s.harvest_doy != null ? kpi("Harvest", doyDate(s.harvest_doy), "mean date") : ""}</div>` : "";
  return yieldActions(true) + sel + kpis + crop +
    `<h3>Yield by harvest year · ${esc(YLD.zone)}</h3>${yearChart(yrs, levels, obsOf(r))}` +
    yearTable(cur) + sowingHtml(r, levels) + regionHtml(r) + matrixHtml(r) + obsHtml(r) + soilHtml(r) +
    dlHtml() + notesHtml(info) + methodHint();
}

/* yield per harvest year: bars for one sowing date, lines for several (one colour per sowing date, fixed order) */
/* observed yields of the zone shown (one row per year; the same for every sowing date) */
function obsOf(r) {
  const seen = new Set();
  return (r.yield_observed || []).filter(x => x.region === YLD.zone && !seen.has(x.harvest_year) && seen.add(x.harvest_year));
}
function obsMarks(obs, X, Y) {
  if (!obs.length) return "";
  const o = obs.filter(x => X(x.harvest_year) != null).sort((a, b) => a.harvest_year - b.harvest_year);
  let g = o.filter(x => x.obs_5y_mean != null).map(x => `<line class="y5" x1="${X(x.harvest_year) - 26}" x2="${X(x.harvest_year) + 26}" y1="${Y(x.obs_5y_mean)}" y2="${Y(x.obs_5y_mean)}"><title>${x.harvest_year}: 5-year mean ${f2(x.obs_5y_mean)} t/ha</title></line>`).join("");
  g += `<path class="yobsl" d="${o.map((x, j) => (j ? "L" : "M") + X(x.harvest_year).toFixed(1) + " " + Y(x.obs_t_ha).toFixed(1)).join("")}"/>`;
  g += o.map(x => `<circle class="yobs" cx="${X(x.harvest_year)}" cy="${Y(x.obs_t_ha)}" r="5"><title>${x.harvest_year} observed: ${f2(x.obs_t_ha)} t/ha${x.source ? " · " + x.source : ""}</title></circle>`).join("");
  return g;
}
function yearChart(yrs, levels, obs = []) {
  if (!yrs.length) return `<p class="empty">No harvest.</p>`;
  const W = 760, H = 230, P = { l: 38, r: 10, t: 12, b: 24 };
  const years = [...new Set(yrs.map(x => x.harvest_year))].sort();
  const ymax = Math.max(2, ...yrs.map(x => x.yield_t_ha || 0), ...obs.map(x => Math.max(x.obs_t_ha || 0, x.obs_5y_mean || 0))) * 1.12, step = ymax > 8 ? 2 : 1;
  const obsLeg = obs.length ? `<span><span class="swatch yobs-sw"></span>observed</span> <span><span class="swatch y5-sw"></span>observed 5-year mean</span>` : "";
  const bw = (W - P.l - P.r) / years.length, X = y => P.l + (years.indexOf(y) + .5) * bw, Y = v => H - P.b - v / ymax * (H - P.t - P.b);
  let g = "";
  for (let v = 0; v <= ymax; v += step) g += `<line x1="${P.l}" x2="${W - P.r}" y1="${Y(v)}" y2="${Y(v)}" class="gl"/><text x="${P.l - 6}" y="${Y(v) + 4}" text-anchor="end">${v}</text>`;
  g += `<text x="4" y="${P.t + 2}" class="ax">t/ha</text>`;
  g += years.map(y => `<text x="${X(y)}" y="${H - 6}" text-anchor="middle">${y}</text>`).join("");
  const tip = x => `${x.harvest_year}${x.sowing_level ? " · " + x.sowing_level : ""}: ${f2(x.yield_t_ha)} t/ha${x.production_t != null ? ` · ${f0(x.production_t)} t` : ""}${x.n_regions ? ` · ${x.n_regions} region(s)` : ""}`;
  if (levels.length === 1) {
    const w = Math.min(46, bw * .6);
    g += yrs.map(x => { const y0 = Y(0), y1 = Y(x.yield_t_ha || 0), h = Math.max(0, y0 - y1), rr = Math.min(4, h);
      return `<g class="hov"><rect x="${X(x.harvest_year) - bw / 2}" y="${P.t}" width="${bw}" height="${H - P.t - P.b}" class="hit"/>
        <path class="bar" d="M${X(x.harvest_year) - w / 2} ${y0}V${y1 + rr}q0 -${rr} ${rr} -${rr}h${w - 2 * rr}q${rr} 0 ${rr} ${rr}V${y0}Z"/>
        <text x="${X(x.harvest_year) + (obs.length ? 14 : 0)}" y="${y1 - 5}" text-anchor="middle" class="val">${f1(x.yield_t_ha)}</text><title>${esc(tip(x))}</title></g>` }).join("");
    g += obsMarks(obs, y => years.includes(y) ? X(y) : null, Y);
    return `${obsLeg ? `<p class="hint ylegend"><span><span class="swatch"></span>simulated</span> ${obsLeg}</p>` : ""}<svg class="laichart ychart" viewBox="0 0 ${W} ${H}">${g}</svg>`;
  }
  const leg = levels.map((l, i) => `<span><span class="swatch" style="background:${SUBCOL[i]}"></span>${esc(l)}</span>`).join(" ");
  levels.forEach((l, i) => { const p = yrs.filter(x => (x.sowing_level ?? "") === l);
    g += `<path class="yline" style="stroke:${SUBCOL[i]}" d="${p.map((x, j) => (j ? "L" : "M") + X(x.harvest_year).toFixed(1) + " " + Y(x.yield_t_ha).toFixed(1)).join("")}"/>`;
    g += p.map(x => `<circle cx="${X(x.harvest_year)}" cy="${Y(x.yield_t_ha)}" r="4.5" style="fill:${SUBCOL[i]}" class="ydot"><title>${esc(tip(x))}</title></circle>`).join("") });
  g += obsMarks(obs, y => years.includes(y) ? X(y) : null, Y);
  return `<p class="hint ylegend">${leg} ${obsLeg}</p><svg class="laichart ychart" viewBox="0 0 ${W} ${H}">${g}</svg>`;
}

function yearTable(rows) {
  if (!rows.length) return "";
  const has = k => rows.some(x => x[k] != null);
  return `<table class="ytab"><thead><tr><th>Harvest year</th><th class="num">Yield t/ha</th><th class="num">Production t</th><th class="num">Area ha</th>
    ${has("biomass_t_ha") ? `<th class="num">Biomass t/ha</th><th class="num">HI</th>` : ""}${has("protein_pct") ? `<th class="num">Protein %</th>` : ""}
    ${has("tkw_g") ? `<th class="num">TKW g</th>` : ""}${has("grains_m2") ? `<th class="num">Grains/m²</th>` : ""}${has("harvest_doy") ? `<th>Harvest</th>` : ""}<th class="num">Regions</th></tr></thead><tbody>
    ${rows.map(x => `<tr><td>${x.harvest_year}</td><td class="num"><b>${f2(x.yield_t_ha)}</b></td><td class="num">${f0(x.production_t)}</td><td class="num">${f0(x.crop_ha)}</td>
      ${has("biomass_t_ha") ? `<td class="num">${f1(x.biomass_t_ha)}</td><td class="num">${f2(x.harvest_index)}</td>` : ""}${has("protein_pct") ? `<td class="num">${f1(x.protein_pct)}</td>` : ""}
      ${has("tkw_g") ? `<td class="num">${f1(x.tkw_g)}</td>` : ""}${has("grains_m2") ? `<td class="num">${f0(x.grains_m2)}</td>` : ""}${has("harvest_doy") ? `<td>${doyDate(x.harvest_doy)}</td>` : ""}
      <td class="num">${x.n_regions ?? "–"}</td></tr>`).join("")}</tbody></table>`;
}

function sowingHtml(r, levels) {
  const T = r.yield_sowing || []; if (levels.length < 2 || !T.length) return "";
  const Sm = (r.yield_summary || []).filter(x => x.zone === "Whole area");
  const wins = {}; T.forEach(x => wins[x.best] = (wins[x.best] || 0) + 1);
  const mostBest = Object.entries(wins).sort((a, b) => b[1] - a[1])[0][0];
  return `<h3>Sowing dates compared · whole area</h3><table class="ytab"><thead><tr><th>Harvest year</th>${levels.map(l => `<th class="num">${esc(l)}</th>`).join("")}<th>Best</th><th class="num">Spread t/ha</th></tr></thead><tbody>
    ${T.map(x => `<tr><td>${x.harvest_year}</td>${levels.map(l => `<td class="num">${l === x.best ? `<b>${f2(x[l])}</b>` : f2(x[l])}</td>`).join("")}<td>${esc(x.best)}${x.partial ? ` <span class="ywarn" title="${esc(x.partial)}: not every region harvested that year, so that yield is over part of the area">⚠ ${esc(x.partial)} partial</span>` : ""}</td><td class="num">${f2(x.spread_t_ha)}</td></tr>`).join("")}
    <tr class="tot"><td>Mean</td>${levels.map(l => `<td class="num">${f2(Sm.find(s => (s.sowing_level ?? "") === l)?.yield_mean)}</td>`).join("")}<td>${esc(mostBest)} (most years)</td><td></td></tr>
    </tbody></table>`;
}

function regionHtml(r) {
  const R = (r.yield_by_region || []).filter(x => (x.sowing_level ?? "") === YLD.level && (YLD.zone === "Whole area" || x.parent === YLD.zone));
  if (!R.length) return "";
  const mx = Math.max(...R.map(x => x.yield_mean || 0));
  const clusters = R.some(x => x.parent !== x.region);
  return `<h3>By ${clusters ? "cluster" : "region"}</h3><table class="ytab"><thead><tr><th>${clusters ? "Cluster" : "Region"}</th>${clusters ? "<th>Region</th>" : ""}
    <th class="num">Area ha</th><th class="num">Area %</th><th>Mean yield t/ha</th><th class="num">sd</th><th class="num">CV %</th><th class="num">Min</th><th class="num">Max</th>
    <th class="num">Production t/yr</th><th class="num">Share of prod.</th><th class="num">Soils</th></tr></thead><tbody>
    ${R.map(x => `<tr><td><span class="swatch" style="background:${subColor(x.region)}"></span>${esc(x.region)}</td>${clusters ? `<td>${esc(x.parent)}</td>` : ""}
      <td class="num">${f0(x.crop_ha)}</td><td class="num">${x.area_share == null ? "–" : f0(100 * x.area_share)}</td>
      <td><div class="ybar"><span style="width:${100 * (x.yield_mean || 0) / mx}%"></span><b>${f2(x.yield_mean)}</b></div></td>
      <td class="num">${f2(x.yield_sd)}</td><td class="num">${f0(x.yield_cv_pct)}</td><td class="num">${f2(x.yield_min)}</td><td class="num">${f2(x.yield_max)}</td>
      <td class="num">${f0(x.production_mean_t)}</td><td class="num">${x.production_share == null ? "–" : f0(100 * x.production_share) + " %"}</td><td class="num">${x.n_soils}</td></tr>`).join("")}
    </tbody></table>`;
}

/* region x year, cells shaded by yield (one hue, light -> dark) */
function matrixHtml(r) {
  const R = (r.yield_region_year || []).filter(x => (x.sowing_level ?? "") === YLD.level && (YLD.zone === "Whole area" || x.parent === YLD.zone));
  if (!R.length) return "";
  const years = [...new Set(R.map(x => x.harvest_year))].sort(), regs = [...new Set(R.map(x => x.region))];
  const v = R.map(x => x.yield_t_ha), lo = Math.min(...v), hi = Math.max(...v);
  const cell = x => { if (!x) return `<td class="num">–</td>`; const t = hi > lo ? (x.yield_t_ha - lo) / (hi - lo) : .5;
    return `<td class="num ycell" style="--t:${(8 + 52 * t).toFixed(0)}%" title="${esc(x.region)} ${x.harvest_year}: ${f2(x.yield_t_ha)} t/ha">${f2(x.yield_t_ha)}</td>` };
  return `<h3>Yield by ${R.some(x => x.parent !== x.region) ? "cluster" : "region"} and year (t/ha)</h3><table class="ytab ymat"><thead><tr><th></th>${years.map(y => `<th class="num">${y}</th>`).join("")}</tr></thead><tbody>
    ${regs.map(g => `<tr><td>${esc(g)}</td>${years.map(y => cell(R.find(x => x.region === g && x.harvest_year === y))).join("")}</tr>`).join("")}</tbody></table>`;
}

function obsHtml(r) {
  const M = (r.yield_observed_metrics || []).filter(x => (x.sowing_level ?? "") === YLD.level), P = (r.yield_observed || []).filter(x => (x.sowing_level ?? "") === YLD.level);
  if (!M.length) return r.yield_info?.observed ? `<h3>Observed vs simulated</h3><p class="hint">Observed yields loaded, but no year or region in common with the simulations.</p>` : "";
  const pc = v => v == null ? "–" : `${v > 0 ? "+" : ""}${f0(v)} %`, sg = v => v == null ? "–" : `${v > 0 ? "+" : ""}${f2(v)}`;
  const src = [...new Set(P.map(x => x.source).filter(Boolean))];
  return `<h3>Observed vs simulated</h3>${src.length ? `<p class="hint">Observed: ${src.map(esc).join(" · ")}</p>` : ""}
    <table class="ytab"><thead><tr><th>Zone</th><th class="num">Years</th><th class="num">Observed t/ha</th><th class="num">Simulated t/ha</th>
    <th class="num">Bias</th><th class="num">RMSE</th><th class="num">MAPE %</th><th class="num">r</th>
    <th class="num" title="RMSE of the observed 5-year mean used as the forecast (same years)">RMSE 5-yr mean</th>
    <th class="num" title="1 − RMSE(APSIM) / RMSE(5-year mean): above 0, APSIM tells more about the year than the 5-year mean">Skill vs 5-yr</th>
    <th class="num" title="Years where APSIM puts the year on the same side of the 5-year mean as reality (better / worse year)">Same direction</th></tr></thead><tbody>
    ${M.map(x => `<tr><td>${esc(x.region)}</td><td class="num">${x.n_years}</td><td class="num">${f2(x.obs_mean)}</td><td class="num">${f2(x.sim_mean)}</td>
      <td class="num">${sg(x.bias)}</td><td class="num">${f2(x.rmse)}</td><td class="num">${f0(x.mape_pct)}</td><td class="num">${f2(x.r)}</td>
      <td class="num">${f2(x.rmse_5y)}</td><td class="num">${x.skill_vs_5y == null ? "–" : `<b class="${x.skill_vs_5y > 0 ? "ok" : "bad"}">${f2(x.skill_vs_5y)}</b>`}</td>
      <td class="num">${x.n_years_5y ? `${x.same_direction} / ${x.n_years_5y}` : "–"}</td></tr>`).join("")}</tbody></table>
    <table class="ytab"><thead><tr><th>Zone</th><th>Year</th><th class="num">Observed</th><th class="num">5-yr mean</th><th class="num">Obs vs 5-yr</th><th class="num">Simulated</th><th class="num">Sim vs 5-yr</th><th class="num">Sim − obs</th></tr></thead><tbody>
    ${P.map(x => `<tr><td>${esc(x.region)}</td><td>${x.harvest_year}</td><td class="num">${f2(x.obs_t_ha)}</td><td class="num">${f2(x.obs_5y_mean)}</td><td class="num">${pc(x.obs_vs_5y_pct)}</td>
      <td class="num">${f2(x.yield_t_ha)}</td><td class="num">${pc(x.sim_vs_5y_pct)}</td><td class="num">${sg(x.error_t_ha)}</td></tr>`).join("")}</tbody></table>
    <p class="hint">5-yr mean = mean of the 5 previous observed years (Agreste's "moyenne quinquennale"). Observed yields are the official statistics of the administrative units under each region, weighted by their crop area; APSIM simulates neither diseases, lodging nor waterlogging.</p>`;
}

function soilHtml(r) {
  const R = (r.yield_by_soil || []).filter(x => (x.sowing_level ?? "") === YLD.level); if (!R.length) return "";
  return `<details class="small ydet"><summary>By soil (${R.length})</summary><table class="ytab"><thead><tr><th>Region</th><th>Soil</th><th>Texture</th><th class="num">Weight</th>
    ${R.some(x => x.PAW_mm != null) ? `<th class="num">PAW mm</th>` : ""}<th class="num">Mean t/ha</th><th class="num">sd</th><th class="num">Min</th><th class="num">Max</th></tr></thead><tbody>
    ${R.map(x => `<tr><td>${esc(x.region)}</td><td>${esc(x.soil_id)}</td><td>${esc(x.soil_class)}</td><td class="num">${f0(100 * x.weight_used)} %</td>
      ${R.some(y => y.PAW_mm != null) ? `<td class="num">${f0(x.PAW_mm)}</td>` : ""}<td class="num">${f2(x.yield_mean)}</td><td class="num">${f2(x.yield_sd)}</td><td class="num">${f2(x.yield_min)}</td><td class="num">${f2(x.yield_max)}</td></tr>`).join("")}</tbody></table></details>`;
}

function dlHtml() {
  const r = S.study?.results || {}, f = (k, label) => r[`yield_${k}`] ? `<a class="ghost small" href="/api/studies/${S.sid}/file?path=${encodeURIComponent(`yield/${k}.csv`)}">${label}</a>` : "";
  return `<div class="laidl ydl"><b>CSV</b>${f("summary", "summary")}${f("by_year", "by year")}${f("by_region", "by region")}${f("region_year", "region × year")}${f("by_soil", "by soil")}${f("sowing", "sowing dates")}${f("observed", "observed vs simulated")}</div>`;
}

const notesHtml = info => (info.notes || []).length ? `<div class="ynotes">${info.notes.map(n => `<div>⚠ ${esc(n)}</div>`).join("")}</div>` : "";
const methodHint = () => `<p class="hint ymeth">Yield of a ${S.study?.results?.subregions ? "cluster" : "region"} = its soils' yields weighted by their share of the crop (legend.csv).
  Yield of the area = regions' yields weighted by their crop area under the mask; production = Σ yield × crop area.
  A region with no harvest a year is left out of that year. Report column <code>Yield</code> in kg/ha (Grain.Total.Wt × 10).</p>`;

async function yieldUpload(files) {
  if (!files.length) return;
  const fd = new FormData(); [...files].forEach(f => fd.append("files", f));
  toast("Reading the APSIM output…");
  try { const r = await api(`/api/studies/${S.sid}/yield`, { method: "POST", body: fd });
    toast(`Yield computed from ${r.dbs.length} .db${(r.notes || []).length ? ` · ${r.notes.length} note(s)` : ""}.`); await load() }
  catch (e) { toast(e.message) }
}
function yieldBind() {
  const db = $("#yDb"), ob = $("#yObs");
  if (db) db.onchange = e => { yieldUpload(e.target.files); e.target.value = "" };
  if (ob) ob.onchange = e => { yieldUpload(e.target.files); e.target.value = "" };
  const og = $("#yObsGet"); if (og) og.onclick = () => job(`/api/studies/${S.sid}/yield/observed`);
  const re = $("#yRe"); if (re) re.onclick = async () => { try { await api(`/api/studies/${S.sid}/yield/compute`, { method: "POST" }); await load(); toast("Recomputed.") } catch (e) { toast(e.message) } };
  const cl = $("#yClr"); if (cl) cl.onclick = async () => { const k = await menu(cl.getBoundingClientRect().left, cl.getBoundingClientRect().bottom + 4,
      [["db", "Forget the .db files"], ["observed", "Forget the observed yields"], ["all", "Forget both"]]);
    if (!k) return; try { await api(`/api/studies/${S.sid}/yield?what=${k}`, { method: "DELETE" }); await load() } catch (e) { toast(e.message) } };
  $$("[data-goto]").forEach(a => a.onclick = e => { e.preventDefault(); S.tab = a.dataset.goto; syncTabs(); render() });
  const z = $("#yZone"); if (z) z.onchange = e => { YLD.zone = e.target.value; render() };
  const l = $("#yLvl"); if (l) l.onchange = e => { YLD.level = e.target.value; render() };
  const out = $("#out");
  if (!out.dataset.ydrop) {          // drop .db / .zip / .csv anywhere on the Yield tab
    out.dataset.ydrop = 1;
    out.addEventListener("dragover", e => { if (S.tab !== "yield") return; e.preventDefault(); out.classList.add("ydragging") });
    out.addEventListener("dragleave", e => { if (e.target === out) out.classList.remove("ydragging") });
    out.addEventListener("drop", e => { if (S.tab !== "yield") return; e.preventDefault(); out.classList.remove("ydragging"); yieldUpload(e.dataTransfer.files) });
  }
}
