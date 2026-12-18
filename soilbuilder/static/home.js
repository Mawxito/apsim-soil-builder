"use strict";
/* Home screen: the list of studies, folders, and the routing between home (#/...) and a study (#/study/<id>).
   Studies: open, new, rename, duplicate, move, pin, describe, delete (one or many). Folders: new, rename, move,
   delete (what it holds moves up one level). Drag a study or a folder onto a folder to move it. */

const H = { lib: { folders: [], studies: [] }, view: "all", folder: null, sel: new Set(),
            sort: localStorage.getItem("libSort") || "modified", layout: localStorage.getItem("libView") || "grid" };

/* ---------------------------------------------------------------- dialogs (no browser prompt / confirm) */
function dialog({ title, html = "", ok = "OK", danger = false, focus }) {
  const d = $("#dlg");
  $("#dlgTitle").textContent = title; $("#dlgBody").innerHTML = html;
  $("#dlgOk").textContent = ok; $("#dlgOk").classList.toggle("danger", danger);
  d.showModal();
  const f = focus ? $(focus, d) : $("input,select,textarea", $("#dlgBody"));
  if (f) { f.focus(); f.select?.() }
  return new Promise(res => d.addEventListener("close", () => res(d.returnValue === "ok" ? d : null), { once: true }));
}
async function askText(title, value = "", ok = "Save", label = "Name") {
  const d = await dialog({ title, ok, html: `<label class="dl">${esc(label)}<input id="dIn" required maxlength="120" value="${esc(value)}"></label>` });
  return d ? $("#dIn").value.trim() || null : null;
}
const confirmBox = (title, text, ok = "Delete") => dialog({ title, html: `<p>${text}</p>`, ok, danger: true });

/* ---------------------------------------------------------------- folders */
const folderOf = id => H.lib.folders.find(f => f.id === id);
const kids = id => H.lib.folders.filter(f => (f.parent || null) === (id || null));
function pathOf(id) { const p = []; let f = folderOf(id); while (f) { p.unshift(f); f = folderOf(f.parent) } return p }
function inside(id, anc) { let f = folderOf(id); while (f) { if (f.id === anc) return true; f = folderOf(f.parent) } return false }
function countIn(id) {   // studies in a folder and its sub-folders
  return H.lib.studies.filter(s => s.folder === id || (s.folder && inside(s.folder, id))).length;
}
function folderOptions(sel, skip) {
  const rows = [`<option value="">Top level (no folder)</option>`];
  const walk = (pid, depth) => kids(pid).forEach(f => { if (f.id === skip) return;
    rows.push(`<option value="${f.id}" ${f.id === sel ? "selected" : ""}>${"\u00a0\u00a0\u00a0".repeat(depth)}${esc(f.name)}</option>`); walk(f.id, depth + 1) });
  walk(null, 0);
  return rows.join("");
}

/* ---------------------------------------------------------------- data */
async function loadLib() { H.lib = await api("/api/library"); H.sel.forEach(id => H.lib.studies.find(s => s.id === id) || H.sel.delete(id)) }
async function refresh() { await loadLib(); drawHome() }

/* ---------------------------------------------------------------- routing */
async function route() {
  const h = location.hash.replace(/^#\/?/, "").split("/");
  if (h[0] === "study" && h[1]) return openStudy(decodeURIComponent(h[1]));
  H.view = ["recent", "pinned", "folder"].includes(h[0]) ? h[0] : "all";
  H.folder = H.view === "folder" ? decodeURIComponent(h[1] || "") : null;
  showHome();
}
window.addEventListener("hashchange", route);
const goStudy = id => { location.hash = `#/study/${encodeURIComponent(id)}` };
const goFolder = id => { location.hash = id ? `#/folder/${encodeURIComponent(id)}` : "#/" };

async function showHome() {
  clearInterval(S.poll);
  document.body.dataset.view = "home";
  $("#home").classList.remove("hidden"); $("#studyView").classList.add("hidden"); $("#crumb").classList.add("hidden");
  document.title = "Studies · APSIM soil builder";
  await loadLib();
  if (H.view === "folder" && !folderOf(H.folder)) { H.view = "all"; H.folder = null }
  drawHome();
}

async function openStudy(id) {
  await loadLib().catch(() => {});
  const s = H.lib.studies.find(x => x.id === id);
  if (!s) { toast("This study no longer exists."); location.hash = "#/"; return }
  document.body.dataset.view = "study";
  $("#home").classList.add("hidden"); $("#studyView").classList.remove("hidden");
  studyCrumb(s);
  document.title = `${s.name} · APSIM soil builder`;
  if (S.sid !== id) { clearInterval(S.poll); ["#run", "#maskBtn", "#clusterBtn"].forEach(q => $(q).disabled = false); S.job = null; $("#cancelJob").classList.add("hidden");
    $("#bar").style.width = "0"; $("#runMsg").textContent = ""; S.soil = null }
  S.sid = id; localStorage.setItem("study", id);
  window.UIsplit?.(); map.invalidateSize();
  await load(true);
}
function studyCrumb(s) {
  const c = $("#crumb"); c.classList.remove("hidden");
  c.innerHTML = `<a href="#/">Studies</a>` + pathOf(s.folder).map(f => `<span>/</span><a href="#/folder/${f.id}">${esc(f.name)}</a>`).join("") +
    `<span>/</span><button class="crumb-name" title="Rename">${esc(s.name)}</button>`;
  $(".crumb-name", c).onclick = async () => { const n = await askText("Rename study", s.name); if (!n || n === s.name) return;
    try { await api(`/api/studies/${s.id}`, { method: "PATCH", body: { name: n } }); s.name = n; studyCrumb(s); document.title = `${n} · APSIM soil builder` }
    catch (e) { toast(e.message) } };
}

/* ---------------------------------------------------------------- drawing */
const ago = t => { const s = Date.now() / 1000 - t;
  if (s < 60) return "just now"; if (s < 3600) return `${Math.round(s / 60)} min ago`; if (s < 86400) return `${Math.round(s / 3600)} h ago`;
  if (s < 7 * 86400) return `${Math.round(s / 86400)} d ago`;
  return new Date(t * 1000).toLocaleDateString(undefined, { day: "numeric", month: "short", year: "numeric" }) };
const countryName = c => S.meta?.countries?.[c]?.name || c;

function visible() {
  const q = $("#libSearch").value.trim().toLowerCase();
  let L = H.lib.studies;
  if (q) L = L.filter(s => [s.name, s.description, s.country, s.crop_type, ...pathOf(s.folder).map(f => f.name)].join(" ").toLowerCase().includes(q));
  else if (H.view === "folder") L = L.filter(s => s.folder === H.folder);
  else if (H.view === "all") L = L.filter(s => !s.folder);
  if (H.view === "pinned") L = L.filter(s => s.pinned);
  if (H.view === "recent") L = [...L].sort((a, b) => b.modified - a.modified).slice(0, 12);
  else L = [...L].sort({ modified: (a, b) => b.modified - a.modified, created: (a, b) => b.created - a.created,
    name: (a, b) => a.name.localeCompare(b.name, undefined, { numeric: true }), country: (a, b) => (a.country || "~").localeCompare(b.country || "~") || a.name.localeCompare(b.name) }[H.sort]);
  if (H.view !== "recent") L.sort((a, b) => b.pinned - a.pinned);   // pinned first
  return L;
}

function drawHome() {
  const q = $("#libSearch").value.trim();
  $("#cAll").textContent = H.lib.studies.length || "";
  $("#cPinned").textContent = H.lib.studies.filter(s => s.pinned).length || "";
  $$(".lib-nav .lib-item").forEach(a => a.classList.toggle("on", a.dataset.view === H.view));
  $("#libSort").value = H.sort; $$("#libView button").forEach(b => b.classList.toggle("on", b.dataset.v === H.layout));
  drawTree();
  // breadcrumb + title
  const title = q ? `Search “${esc(q)}”` : H.view === "pinned" ? "Pinned" : H.view === "recent" ? "Recent" : null;
  $("#libCrumb").innerHTML = title ? `<h1>${title}</h1>` :
    `<h1><a href="#/" data-drop="">All studies</a>${pathOf(H.folder).map(f => `<span>/</span><a href="#/folder/${f.id}" data-drop="${f.id}">${esc(f.name)}</a>`).join("")}</h1>` +
    (H.view === "folder" ? `<button class="mini" data-fmenu="${H.folder}" title="Folder actions" aria-label="Folder actions">⋯</button>` : "");
  const L = visible(), F = !q && (H.view === "all" || H.view === "folder") ? kids(H.folder) : [];
  const body = $("#libBody");
  body.className = `lib-body ${H.layout}`;
  if (!L.length && !F.length) {
    body.innerHTML = `<div class="lib-empty">${q ? "No study matches." : H.view === "pinned" ? "No pinned study yet. Pin one from its ⋯ menu." :
      `<p>${H.view === "folder" ? "This folder is empty." : "No study yet."}</p><button class="primary" data-act="new">＋ New study</button>`}</div>`;
  } else {
    body.innerHTML = (F.length ? `<div class="lib-sec">Folders</div><div class="cards folders">${F.map(folderCard).join("")}</div>` : "") +
      (L.length ? `${F.length ? `<div class="lib-sec">Studies</div>` : ""}` +
        (H.layout === "list" ? `<div class="lrow lhead"><span></span><span>Name</span><span>Place · crop</span><span>Status</span><span>Folder</span><span>Modified</span><span></span></div>` : "") +
        `<div class="cards studies">${L.map(studyCard).join("")}</div>` : "");
  }
  drawSel();
}
function drawTree() {
  const walk = (pid, depth) => kids(pid).map(f => `<a href="#/folder/${f.id}" class="lib-item tree-item ${H.view === "folder" && H.folder === f.id ? "on" : ""}"
      style="--d:${depth}" data-drop="${f.id}" data-fid="${f.id}" draggable="true"><span class="ico">${kids(f.id).length ? "▸" : ""}</span><span class="fname">${esc(f.name)}</span><span class="count">${countIn(f.id) || ""}</span></a>` + walk(f.id, depth + 1)).join("");
  $("#folderTree").innerHTML = walk(null, 0) || `<p class="hint tree-empty">No folder yet.</p>`;
}
function folderCard(f) {
  const n = countIn(f.id), k = kids(f.id).length;
  return `<div class="card fcard" data-fid="${f.id}" data-drop="${f.id}" draggable="true" tabindex="0">
    <span class="fico" aria-hidden="true"></span><div class="cbody"><b class="cname">${esc(f.name)}</b>
    <span class="csub">${n} stud${n === 1 ? "y" : "ies"}${k ? ` · ${k} folder${k > 1 ? "s" : ""}` : ""}</span></div>
    <button class="mini cmenu" data-fmenu="${f.id}" title="Folder actions" aria-label="Folder actions">⋯</button></div>`;
}
function status(s) {
  return s.running ? `<span class="tag run">running</span>` : s.done ? `<span class="tag ok">built</span>` : `<span class="tag">draft</span>`;
}
function studyCard(s) {
  const place = [s.country ? countryName(s.country) : "", s.crop_type].filter(Boolean).join(" · ") || "no place yet";
  const area = s.area === "points" ? `${s.n_points} point${s.n_points > 1 ? "s" : ""}` : s.area === "regions" ? "regions" : "no area";
  const extra = [s.simulations ? "APSIM" : "", s.lai ? "LAI" : ""].filter(Boolean).map(x => `<span class="tag">${x}</span>`).join("");
  const folder = pathOf(s.folder).map(f => f.name).join(" / ");
  const sel = H.sel.has(s.id);
  if (H.layout === "list") return `<div class="card lrow scard ${sel ? "sel" : ""}" data-sid="${s.id}" draggable="true" tabindex="0">
    <input type="checkbox" class="csel" ${sel ? "checked" : ""} aria-label="Select">
    <span class="cname">${s.pinned ? `<span class="pin" title="Pinned">★</span>` : ""}${esc(s.name)}</span>
    <span class="csub">${esc(place)} · ${esc(area)}</span><span>${status(s)}${extra}</span>
    <span class="csub">${esc(folder) || "–"}</span><span class="csub" title="${new Date(s.modified * 1000).toLocaleString()}">${ago(s.modified)}</span>
    <button class="mini cmenu" data-smenu="${s.id}" aria-label="Study actions">⋯</button></div>`;
  return `<div class="card scard ${sel ? "sel" : ""}" data-sid="${s.id}" draggable="true" tabindex="0">
    <div class="ctop"><input type="checkbox" class="csel" ${sel ? "checked" : ""} aria-label="Select">
      ${s.pinned ? `<span class="pin" title="Pinned">★</span>` : ""}<button class="mini cmenu" data-smenu="${s.id}" aria-label="Study actions">⋯</button></div>
    <b class="cname">${esc(s.name)}</b>
    <span class="csub">${esc(place)} · ${esc(area)}</span>
    ${s.description ? `<span class="cdesc">${esc(s.description)}</span>` : ""}
    <div class="cfoot">${status(s)}${extra}<span class="when" title="${new Date(s.modified * 1000).toLocaleString()}">${ago(s.modified)}</span></div></div>`;
}
function drawSel() {
  const n = H.sel.size;
  $("#libSel").classList.toggle("hidden", !n);
  $("#selN").textContent = `${n} selected`;
}

/* ---------------------------------------------------------------- actions */
async function newStudy(folder = H.view === "folder" ? H.folder : null) {
  const d = await dialog({ title: "New study", ok: "Create", html: `
    <label class="dl">Name<input id="dIn" required maxlength="120" placeholder="e.g. Alsace winter wheat 2026"></label>
    <label class="dl">Folder<select id="dFolder">${folderOptions(folder)}</select></label>
    <label class="dl">Description <span class="muted">(optional)</span><textarea id="dDesc" rows="2" maxlength="500"></textarea></label>` });
  if (!d) return;
  try { const r = await api("/api/studies", { method: "POST", body: { name: $("#dIn").value.trim(), folder: $("#dFolder").value || null, description: $("#dDesc").value } });
    goStudy(r.id) } catch (e) { toast(e.message) }
}
async function newFolder(parent = H.view === "folder" ? H.folder : null) {
  const n = await askText("New folder", "", "Create"); if (!n) return;
  try { const r = await api("/api/library/folders", { method: "POST", body: { name: n, parent } }); await loadLib(); goFolder(r.id) } catch (e) { toast(e.message) }
}
async function moveStudies(ids, folder) {
  try { await Promise.all(ids.map(id => api(`/api/studies/${id}`, { method: "PATCH", body: { folder: folder || null } })));
    toast(`${ids.length > 1 ? ids.length + " studies" : "Study"} moved to ${folder ? folderOf(folder)?.name : "the top level"}.`) } catch (e) { toast(e.message) }
  await refresh();
}
async function moveFolder(fid, parent) {
  if (fid === parent) return;
  try { await api(`/api/library/folders/${fid}`, { method: "PATCH", body: { parent: parent || null } }) } catch (e) { toast(e.message) }
  await refresh();
}
async function pickFolder(title, cur, skip) {
  const d = await dialog({ title, ok: "Move", html: `<label class="dl">To<select id="dFolder">${folderOptions(cur, skip)}</select></label>` });
  return d ? { to: $("#dFolder").value || null } : null;
}
async function duplicate(ids) {
  for (const id of ids) try { await api(`/api/studies/${id}/duplicate`, { method: "POST", body: {} }) } catch (e) { toast(e.message) }
  toast(ids.length > 1 ? `${ids.length} studies duplicated.` : "Study duplicated."); await refresh();
}
async function removeStudies(ids) {
  const names = ids.map(id => H.lib.studies.find(s => s.id === id)?.name || id);
  if (!await confirmBox(ids.length > 1 ? `Delete ${ids.length} studies?` : `Delete “${esc(names[0])}”?`,
    `Their folders on disk are deleted with every file and result in them${ids.length > 1 ? `: ${names.map(esc).join(", ")}` : ""}. This cannot be undone.`)) return;
  for (const id of ids) try { await api(`/api/studies/${id}`, { method: "DELETE" }); H.sel.delete(id) } catch (e) { toast(e.message) }
  if (ids.includes(S.sid)) { S.sid = null; S.study = null }
  await refresh();
}

const ACT = {
  open: s => goStudy(s.id),
  rename: async s => { const n = await askText("Rename study", s.name); if (n && n !== s.name) { await api(`/api/studies/${s.id}`, { method: "PATCH", body: { name: n } }).catch(e => toast(e.message)); refresh() } },
  describe: async s => { const d = await dialog({ title: "Description", ok: "Save", html: `<label class="dl">Notes on this study<textarea id="dDesc" rows="4" maxlength="500">${esc(s.description)}</textarea></label>` });
    if (d) { await api(`/api/studies/${s.id}`, { method: "PATCH", body: { description: $("#dDesc").value } }); refresh() } },
  duplicate: s => duplicate([s.id]),
  move: async s => { const r = await pickFolder(`Move “${s.name}”`, s.folder); if (r) moveStudies([s.id], r.to) },
  pin: async s => { await api(`/api/studies/${s.id}`, { method: "PATCH", body: { pinned: !s.pinned } }); refresh() },
  delete: s => removeStudies([s.id]),
};
const FACT = {
  open: f => goFolder(f.id),
  newsub: f => newFolder(f.id),
  newstudy: f => newStudy(f.id),
  rename: async f => { const n = await askText("Rename folder", f.name); if (n) { await api(`/api/library/folders/${f.id}`, { method: "PATCH", body: { name: n } }); refresh() } },
  move: async f => { const r = await pickFolder(`Move folder “${f.name}”`, f.parent, f.id); if (r) moveFolder(f.id, r.to) },
  delete: async f => { if (!await confirmBox(`Delete folder “${esc(f.name)}”?`, "Only the folder goes: its studies and sub-folders move up one level. No study is deleted.", "Delete folder")) return;
    await api(`/api/library/folders/${f.id}`, { method: "DELETE" }); if (H.folder === f.id) goFolder(f.parent); else refresh() },
};

/* ---------------------------------------------------------------- context menu */
function menu(x, y, items) {
  const m = $("#menu");
  m.innerHTML = items.map(([k, label, cls]) => k === "-" ? `<hr>` : `<button data-k="${k}" class="${cls || ""}" role="menuitem">${label}</button>`).join("");
  m.classList.remove("hidden");
  const w = m.offsetWidth, h = m.offsetHeight;
  m.style.left = Math.min(x, innerWidth - w - 8) + "px"; m.style.top = Math.min(y, innerHeight - h - 8) + "px";
  $("button", m)?.focus();
  return new Promise(res => { H.menuDone = res });
}
function closeMenu(v = null) { $("#menu").classList.add("hidden"); H.menuDone?.(v); H.menuDone = null }
$("#menu").addEventListener("click", e => { const b = e.target.closest("button"); if (b) closeMenu(b.dataset.k) });
document.addEventListener("pointerdown", e => { if (!e.target.closest("#menu") && !$("#menu").classList.contains("hidden")) closeMenu() }, true);
document.addEventListener("keydown", e => { if (e.key === "Escape" && !$("#menu").classList.contains("hidden")) closeMenu() });

async function studyMenu(s, x, y) {
  const k = await menu(x, y, [["open", "Open"], ["rename", "Rename…"], ["describe", "Description…"], ["duplicate", "Duplicate"],
    ["move", "Move to…"], ["pin", s.pinned ? "Unpin" : "Pin to the top"], ["-"], ["delete", "Delete…", "danger"]]);
  if (k) ACT[k](s);
}
async function folderMenu(f, x, y) {
  const k = await menu(x, y, [["open", "Open"], ["newstudy", "New study here…"], ["newsub", "New sub-folder…"], ["rename", "Rename…"],
    ["move", "Move to…"], ["-"], ["delete", "Delete folder…", "danger"]]);
  if (k) FACT[k](f);
}

/* ---------------------------------------------------------------- events */
$("#hNew").onclick = () => newStudy();
$("#hNewFolder").onclick = () => newFolder();
$("#libSearch").oninput = () => drawHome();
$("#libSort").onchange = e => { H.sort = e.target.value; localStorage.setItem("libSort", H.sort); drawHome() };
$$("#libView button").forEach(b => b.onclick = () => { H.layout = b.dataset.v; localStorage.setItem("libView", H.layout); drawHome() });
$("#selClear").onclick = e => { e.preventDefault(); H.sel.clear(); drawHome() };
$("#selMove").onclick = async () => { const r = await pickFolder(`Move ${H.sel.size} stud${H.sel.size > 1 ? "ies" : "y"}`); if (r) { const ids = [...H.sel]; H.sel.clear(); moveStudies(ids, r.to) } };
$("#selDup").onclick = () => duplicate([...H.sel]);
$("#selDel").onclick = () => removeStudies([...H.sel]);
document.addEventListener("keydown", e => {
  if (document.body.dataset.view !== "home" || $("#dlg").open) return;
  if (e.key === "/" && document.activeElement !== $("#libSearch")) { e.preventDefault(); $("#libSearch").focus() }
  if (e.key === "Escape" && H.sel.size) { H.sel.clear(); drawHome() }
});

const home = $("#home");
home.addEventListener("click", e => {
  const t = e.target;
  if (t.closest("[data-act=new]")) return newStudy();
  const sm = t.closest("[data-smenu]"), fm = t.closest("[data-fmenu]");
  if (sm || fm) { e.preventDefault(); e.stopPropagation(); const r = (sm || fm).getBoundingClientRect();
    return sm ? studyMenu(H.lib.studies.find(s => s.id === sm.dataset.smenu), r.left, r.bottom + 4)
              : folderMenu(folderOf(fm.dataset.fmenu), r.left, r.bottom + 4) }
  const card = t.closest(".scard");
  if (card) {
    const id = card.dataset.sid;
    if (t.classList.contains("csel") || e.metaKey || e.ctrlKey || e.shiftKey) {   // select
      if (!t.classList.contains("csel")) e.preventDefault();
      H.sel.has(id) ? H.sel.delete(id) : H.sel.add(id); return drawHome();
    }
    if (H.sel.size) { H.sel.has(id) ? H.sel.delete(id) : H.sel.add(id); return drawHome() }   // selection mode
    return goStudy(id);
  }
  const fc = t.closest(".fcard"); if (fc) goFolder(fc.dataset.fid);
});
home.addEventListener("keydown", e => {
  if (e.key !== "Enter") return;
  const c = e.target.closest(".scard,.fcard"); if (c && e.target === c) c.dataset.sid ? goStudy(c.dataset.sid) : goFolder(c.dataset.fid);
});
home.addEventListener("contextmenu", e => {
  const c = e.target.closest(".scard"), f = e.target.closest(".fcard,.tree-item");
  if (!c && !f) return; e.preventDefault();
  c ? studyMenu(H.lib.studies.find(s => s.id === c.dataset.sid), e.clientX, e.clientY) : folderMenu(folderOf(f.dataset.fid), e.clientX, e.clientY);
});
// drag & drop: a study (or the selection) or a folder onto a folder, the tree or the breadcrumb
home.addEventListener("dragstart", e => {
  const c = e.target.closest?.(".scard"), f = e.target.closest?.("[data-fid]");
  if (c) { const ids = H.sel.has(c.dataset.sid) ? [...H.sel] : [c.dataset.sid]; e.dataTransfer.setData("text/x-studies", JSON.stringify(ids)) }
  else if (f) e.dataTransfer.setData("text/x-folder", f.dataset.fid);
  else return;
  e.dataTransfer.effectAllowed = "move"; home.classList.add("dragging");
});
home.addEventListener("dragend", () => { home.classList.remove("dragging"); $$(".over", home).forEach(x => x.classList.remove("over")) });
home.addEventListener("dragover", e => { const t = e.target.closest?.("[data-drop]"); if (!t) return; e.preventDefault();
  $$(".over", home).forEach(x => x !== t && x.classList.remove("over")); t.classList.add("over") });
home.addEventListener("dragleave", e => { const t = e.target.closest?.("[data-drop]"); if (t && !t.contains(e.relatedTarget)) t.classList.remove("over") });
home.addEventListener("drop", e => {
  const t = e.target.closest?.("[data-drop]"); if (!t) return; e.preventDefault(); t.classList.remove("over");
  const to = t.dataset.drop || null, st = e.dataTransfer.getData("text/x-studies"), fd = e.dataTransfer.getData("text/x-folder");
  if (st) { const ids = JSON.parse(st); H.sel.clear(); moveStudies(ids, to) }
  else if (fd && fd !== to && !(to && inside(to, fd))) moveFolder(fd, to);
});
