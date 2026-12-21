"use strict";
/* Tab "APSIM": how the simulations are run, what is needed, and the Run APSIM button. It runs every .apsimx of the
   last Build soils with APSIM's command-line engine (Models.exe), checks that each .db holds harvests, loads them in
   the Yield tab and offers the .db as a .zip. */

const AP = { info: null, sid: null, busy: false };

async function apsimLoad(force) {
  if (!S.sid || (!force && AP.sid === S.sid && AP.info)) return;
  AP.sid = S.sid;
  try { AP.info = await api(`/api/studies/${S.sid}/apsim`) } catch (e) { AP.info = { error: e.message } }
  if (S.tab === "apsim") render();
}

function apsimHtml() {
  if (AP.sid !== S.sid || !AP.info) { apsimLoad(); return `<p class="hint">Looking for APSIM…</p>` }
  const I = AP.info, M = I.models || {}, r = S.study?.results || {}, run = r.apsim_run, files = I.files || [];
  const busy = S.job?.kind === "apsim" && S.job.state === "running";
  const win = navigator.platform.toLowerCase().startsWith("win"), exe = win ? "Models.exe" : "Models";
  const ok = (b, t) => `<span class="tag ${b ? "ok" : "err"}">${b ? "✓" : "✗"}</span> ${t}`;
  const pre = `<h3>What you need</h3><ul class="apre">
    <li>${ok(M.found, M.found
      ? `<b>APSIM Next Generation</b> found · version <b>${esc(M.version)}</b> · <code>${esc(M.path)}</code> <span class="hint">(${esc(M.how)})</span>`
      : `<b>APSIM Next Generation</b> not found. ${esc(M.message || "")}`)}
      <div class="hint">Free, from <a href="${esc(I.download)}" target="_blank" rel="noopener">apsim.info/download-apsim</a> (a short registration form).
      The files are written for version <b>2025.11.7927</b>; a newer version opens them too. Install it with the default options
      (Windows: <code>C:\\Program Files\\APSIM…</code>, Mac: <code>/Applications</code>): the app then finds it on its own.</div>
      <div class="apath"><label>Path of ${exe} <input id="apExe" type="text" spellcheck="false" placeholder="auto (searched in the install folders)"
        value="${esc((S.study?.settings || {}).apsim_exe === "auto" ? "" : (S.study?.settings || {}).apsim_exe || "")}"></label>
        <button id="apExeSave" class="ghost small">Save</button><button id="apRe" class="ghost small">Look again</button></div></li>
    <li>${ok(files.length, files.length ? `<b>${files.length} .apsimx</b> from the last <b>Build soils</b> (one per ${r.subregions ? "cluster" : "region"}, with its .met weather)`
      : `<b>No .apsimx yet</b>: choose an area, then <b>Build soils</b> (step 5, Simulation on)`)}</li>
    <li>${ok(true, `Nothing else: no R, no internet, no APSIM window to open. APSIM runs in the background, on this computer.`)}</li></ul>`;
  const how = `<h3>How it works</h3><ol class="asteps">
    <li><b>Build soils</b> writes one <code>&lt;Region&gt;.apsimx</code> per ${r.subregions ? "cluster" : "region"} (its soils, weather, sowing dates and fertiliser) in <code>apsimx/simulations</code>.</li>
    <li><b>Run APSIM</b> below starts APSIM's engine <code>${exe}</code> on each file, one after the other, exactly as the Run button of the APSIM window would.
      APSIM writes <code>&lt;Region&gt;.db</code> next to each file. Count about 5 to 30 s per file.</li>
    <li>Each .db is checked: APSIM ended without error and its <code>Report</code> table holds harvests. A file without a harvest is shown with the reason
      (APSIM error message, or a period with no full season: step 5, Start / End).</li>
    <li>The .db with harvests are loaded in the <b>Yield</b> tab at once (area-weighted yield and production). Download them as a .zip below.</li></ol>
    <p class="hint">You can still run the files by hand in APSIM: download the simulations, Run, then drop the .db in the Yield tab.</p>`;
  const act = `<div class="laiact">
      <button id="apRun" class="primary" ${!M.found || !files.length || busy ? "disabled" : ""} title="${!M.found ? "APSIM not found" : !files.length ? "Build soils first" : "Run every .apsimx with APSIM"}">${busy ? "APSIM running…" : `Run APSIM (${files.length} file${files.length > 1 ? "s" : ""})`}</button>
      ${(I.dbs || []).length ? `<a class="ghost file" href="/api/studies/${S.sid}/zip?what=db">Download the .db (.zip)</a>` : ""}
      ${files.length ? `<a class="ghost file" href="/api/studies/${S.sid}/zip?what=simulations" title=".apsimx + .met${(I.dbs || []).length ? " + .db" : ""} + legend">Download .apsimx + .met${(I.dbs || []).length ? " + .db" : ""} (.zip)</a>` : ""}
    </div>
    <div id="apProg" class="laiprog hidden"><div class="laiprog-top"><b id="apPct">0 %</b><span id="apMsg"></span><span id="apTime" class="hint"></span>
      <button id="apCancel" class="xbtn" title="Stop APSIM">×</button></div><div class="laiprog-bar"><div id="apBar"></div></div></div>`;
  return pre + how + `<h3>Run</h3>` + act + apsimRunHtml(run);
}

function apsimRunHtml(run) {
  if (!run) return "";
  const st = { ok: ["ok", "harvests"], no_harvest: ["warn", "no harvest"], error: ["err", "APSIM error"], cancelled: ["warn", "cancelled"] };
  const yrs = y => !y || !y.length ? "–" : y.length > 1 ? `${y[0]}–${y[y.length - 1]}` : `${y[0]}`;
  return `<h3>Last run · ${esc(run.finished)} · ${run.n_ok} / ${run.n_files} file(s) with harvests</h3>
    <p class="hint">APSIM ${esc(run.version)} · <code>${esc(run.models)}</code>${run.n_ok ? ` · <a href="#" id="apYield">see the yields →</a>` : ""}</p>
    <table class="ytab"><thead><tr><th>File</th><th>Result</th><th class="num">Harvests</th><th class="num">Simulations</th><th>Years</th><th class="num">Time s</th><th>Message</th><th></th></tr></thead><tbody>
    ${run.files.map(f => `<tr><td>${esc(f.file)}</td><td><span class="tag ${st[f.status]?.[0] || "warn"}">${st[f.status]?.[1] || esc(f.status)}</span></td>
      <td class="num">${f.harvests}</td><td class="num">${f.simulations}</td><td>${yrs(f.years)}</td><td class="num">${fmt(f.seconds, 0)}</td>
      <td class="amsg">${esc(f.message || "")}</td>
      <td><a class="small" target="_blank" href="/api/studies/${S.sid}/file?path=${encodeURIComponent("apsimx/simulations/apsim_logs/" + f.log)}">log</a></td></tr>`).join("")}</tbody></table>`;
}

/* progress box of the tab, fed by watch() */
function apsimProgress() {
  const j = S.job, box = $("#apProg"); if (!box || !j || j.kind !== "apsim") return;
  const run = j.state === "running", pct = Math.round(100 * (j.fraction || 0));
  box.classList.toggle("hidden", !run && j.state !== "error");
  box.classList.toggle("err", j.state === "error");
  $("#apBar").style.width = `${run ? pct : j.state === "done" ? 100 : pct}%`;
  $("#apPct").textContent = j.state === "error" ? "Error" : `${pct} %`;
  $("#apMsg").textContent = j.state === "error" ? j.error || "" : (j.message || "").replace(/^APSIM · /, "");
  const s = Math.round((Date.now() - (j.t0 || Date.now())) / 1000);
  $("#apTime").textContent = run ? `${Math.floor(s / 60)} min ${String(s % 60).padStart(2, "0")} s` : "";
  $("#apCancel").classList.toggle("hidden", !run);
  const b = $("#apRun"); if (b && run) { b.disabled = true; b.textContent = "APSIM running…" }
}

function apsimBind() {
  const go = $("#apRun");
  if (go) go.onclick = async () => {
    try { S.job = { kind: "apsim", state: "running", fraction: 0, message: "APSIM · starting", t0: Date.now() };
      await api(`/api/studies/${S.sid}/apsim/run`, { method: "POST" }); render(); watch() }
    catch (e) { S.job = null; toast(e.message); render() } };
  const x = $("#apCancel"); if (x) x.onclick = cancelJob;
  const re = $("#apRe"); if (re) re.onclick = () => apsimLoad(true);
  const sv = $("#apExeSave"); if (sv) sv.onclick = async () => {
    const v = $("#apExe").value.trim().replace(/^"|"$/g, "") || "auto";
    try { await api(`/api/studies/${S.sid}/settings`, { method: "POST", body: { apsim_exe: v } });
      S.study.settings.apsim_exe = v; await apsimLoad(true);
      toast(AP.info?.models?.found ? `APSIM found: ${AP.info.models.path}` : AP.info?.models?.message || "APSIM not found") }
    catch (e) { toast(e.message) } };
  const y = $("#apYield"); if (y) y.onclick = e => { e.preventDefault(); S.tab = "yield"; syncTabs(); render() };
  apsimProgress();
}
