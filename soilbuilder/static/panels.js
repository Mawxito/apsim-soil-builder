"use strict";
/* Layout of a study: the layer panel on the map can be folded and moved; the sidebar, the map and the results
   are separated by splitters that can be dragged (double-click: fold / back to default). Kept in this browser. */

const UI = JSON.parse(localStorage.getItem("ui") || "{}");
const saveUI = () => localStorage.setItem("ui", JSON.stringify(UI));

/* ---------------------------------------------------------------- layer panel: fold + move */
(() => {
  const box = sgCtl.getContainer(), bar = $(".ctlbar", box), fold = $(".ctlfold", box), sg = $("#sgSec", box);
  const corner = box.parentNode;                      // Leaflet's top-left control corner
  const mapEl = map.getContainer();
  const P = UI.layers || (UI.layers = {});

  const setFold = f => { box.classList.toggle("folded", f); fold.setAttribute("aria-expanded", String(!f)); P.folded = f; saveUI() };
  fold.addEventListener("click", e => { e.stopPropagation(); setFold(!box.classList.contains("folded")) });
  sg.open = P.sg !== false;
  sg.addEventListener("toggle", () => { P.sg = sg.open; saveUI(); clamp() });

  function clamp() {                                   // keep the panel inside the map
    if (!box.classList.contains("floating")) return;
    const W = mapEl.clientWidth, H = mapEl.clientHeight, w = box.offsetWidth, h = box.offsetHeight;
    const x = Math.max(4, Math.min(P.x ?? 10, W - w - 4)), y = Math.max(4, Math.min(P.y ?? 10, Math.max(4, H - Math.min(h, 40) - 4)));
    box.style.left = x + "px"; box.style.top = y + "px";
  }
  function float(x, y) {
    if (!box.classList.contains("floating")) { mapEl.append(box); box.classList.add("floating") }
    P.x = x; P.y = y; clamp();
  }
  function dock() {
    box.classList.remove("floating"); box.style.left = box.style.top = "";
    corner.prepend(box); delete P.x; delete P.y; saveUI();
  }

  let drag = null;
  bar.addEventListener("pointerdown", e => {
    if (e.button !== 0 || e.target.closest("button")) return;
    e.preventDefault(); e.stopPropagation();
    const r = box.getBoundingClientRect(), m = mapEl.getBoundingClientRect();
    drag = { dx: e.clientX - r.left, dy: e.clientY - r.top, m, moved: false };
    bar.setPointerCapture(e.pointerId);
  });
  bar.addEventListener("pointermove", e => {
    if (!drag) return;
    if (!drag.moved && Math.hypot(e.movementX, e.movementY) === 0) return;
    drag.moved = true; box.classList.add("dragging");
    float(e.clientX - drag.m.left - drag.dx, e.clientY - drag.m.top - drag.dy);
  });
  const end = e => { if (!drag) return; const moved = drag.moved; drag = null; box.classList.remove("dragging");
    try { bar.releasePointerCapture(e.pointerId) } catch {}
    if (moved) saveUI() };
  bar.addEventListener("pointerup", end); bar.addEventListener("pointercancel", end);
  bar.addEventListener("dblclick", e => { if (e.target.closest("button")) return; e.stopPropagation(); dock() });
  // the bar takes the clicks: no map drag or zoom behind it
  ["mousedown", "touchstart", "dblclick", "wheel"].forEach(t => bar.addEventListener(t, e => e.stopPropagation()));

  if (P.folded) setFold(true);
  if (P.x != null) requestAnimationFrame(() => float(P.x, P.y));
  map.on("resize", clamp);
  window.UIlayers = { clamp, dock };
})();

/* ---------------------------------------------------------------- splitters: sidebar | map / results */
(() => {
  const main = $("#studyView"), work = $(".work", main);
  const SIDE = 360, SIDE_MIN = 220, MAP_DEF = 0.48;
  const S2 = UI.split || (UI.split = {});
  let raf = 0;
  const refresh = () => { cancelAnimationFrame(raf); raf = requestAnimationFrame(() => { map.invalidateSize({ pan: false }); window.UIlayers?.clamp() }) };

  function applySide() {
    const folded = S2.sideFolded, w = folded ? 0 : (S2.side || SIDE);
    main.style.setProperty("--side", w + "px");
    main.classList.toggle("side-folded", !!folded);
    refresh();
  }
  function applyMap() {
    const H = work.clientHeight || 600, f = S2.map ?? MAP_DEF;
    // the map can shrink to nothing, the results keep at least their tab bar
    const px = Math.round(Math.max(0, Math.min(H - 42, f * H)));
    work.style.setProperty("--maph", px + "px");
    work.classList.toggle("map-folded", px < 8);
    refresh();
  }

  function drag(el, onMove, onEnd) {
    el.addEventListener("pointerdown", e => {
      if (e.button !== 0) return;
      e.preventDefault(); el.setPointerCapture(e.pointerId); el.classList.add("on"); document.body.classList.add("resizing");
      const mv = ev => onMove(ev), up = ev => { el.releasePointerCapture(ev.pointerId); el.classList.remove("on");
        document.body.classList.remove("resizing"); el.removeEventListener("pointermove", mv); el.removeEventListener("pointerup", up);
        onEnd && onEnd(); saveUI() };
      el.addEventListener("pointermove", mv); el.addEventListener("pointerup", up);
    });
  }
  const side = $("#splitSide"), mapS = $("#splitMap");
  drag(side, e => {
    const x = e.clientX - main.getBoundingClientRect().left;
    if (x < SIDE_MIN * 0.6) { S2.sideFolded = true }                      // pulled far left: fold away
    else { S2.sideFolded = false; S2.side = Math.round(Math.max(SIDE_MIN, Math.min(x, main.clientWidth * 0.6))) }
    applySide();
  });
  side.addEventListener("dblclick", () => { S2.sideFolded = !S2.sideFolded; if (!S2.sideFolded && !S2.side) S2.side = SIDE; applySide(); saveUI() });
  drag(mapS, e => {
    const r = work.getBoundingClientRect(), y = e.clientY - r.top;
    S2.map = Math.max(0, Math.min(1, (y < 24 ? 0 : y) / r.height)); applyMap();
  });
  mapS.addEventListener("dblclick", () => { S2.map = MAP_DEF; applyMap(); saveUI() });
  // keyboard: arrows move the focused splitter
  [side, mapS].forEach(el => { el.tabIndex = 0; el.addEventListener("keydown", e => {
    const d = (e.shiftKey ? 60 : 16) * ((e.key === "ArrowRight" || e.key === "ArrowDown") ? 1 : (e.key === "ArrowLeft" || e.key === "ArrowUp") ? -1 : 0);
    if (!d) return; e.preventDefault();
    if (el === side) { S2.sideFolded = false; S2.side = Math.max(SIDE_MIN, Math.min((S2.side || SIDE) + d, main.clientWidth * 0.6)); applySide() }
    else { S2.map = Math.max(0, Math.min(1, (S2.map ?? MAP_DEF) + d / (work.clientHeight || 600))); applyMap() }
    saveUI() }) });
  // a small handle to bring a folded sidebar back
  const tab = document.createElement("button");
  tab.className = "unfold"; tab.title = "Show the steps panel"; tab.setAttribute("aria-label", "Show the steps panel"); tab.textContent = "›";
  tab.onclick = () => { S2.sideFolded = false; applySide(); saveUI() };
  main.append(tab);
  window.addEventListener("resize", applyMap);
  window.UIsplit = () => { applySide(); applyMap() };
  applySide(); applyMap();
})();

/* ---------------------------------------------------------------- result tabs: drag to reorder, × to close, + to reopen */
const TABS = { soils: "Soils", profile: "Profile", ptf: "PTF", checks: "Checks", files: "Files", lai: "LAI", apsim: "APSIM", yield: "Yield", ranking: "Ranking",
  inputs: "APSIM inputs", defaults: "Defaults", methods: "Methods" };
const TAB_TIPS = { methods: "Every choice the tool makes: what, why, source, reliability",
  apsim: "Run the .apsimx with APSIM on this computer and get the .db (what you need, how it works)",
  yield: "After Run in APSIM: yield and production of the whole area from the .db files" };
(() => {
  const T = UI.tabs || (UI.tabs = {});
  const known = Object.keys(TABS);
  T.order = [...(T.order || []).filter(k => known.includes(k)), ...known.filter(k => !(T.order || []).includes(k))];
  T.closed = (T.closed || []).filter(k => known.includes(k));
  const open = () => T.order.filter(k => !T.closed.includes(k));
  if (T.active && open().includes(T.active)) S.tab = T.active;
  else if (!open().includes(S.tab)) S.tab = open()[0] || "soils";
  const nav = $("#tabs");

  window.drawTabs = () => {
    if (T.closed.includes(S.tab)) T.closed = T.closed.filter(k => k !== S.tab);     // a link opened a closed tab
    T.active = S.tab; saveUI();
    nav.innerHTML = open().map(k => `<div class="tab ${k === S.tab ? "on" : ""}" data-t="${k}" draggable="true" role="tab"
        aria-selected="${k === S.tab}" title="${esc(TAB_TIPS[k] || "Drag to move")}"><button class="tlabel" data-t="${k}">${TABS[k]}</button>${open().length > 1
        ? `<button class="tclose" data-close="${k}" title="Close tab" aria-label="Close the ${TABS[k]} tab">×</button>` : ""}</div>`).join("") +
      `<button class="tadd" title="Reopen a closed tab" aria-label="Reopen a closed tab" ${T.closed.length ? "" : "disabled"}>＋</button>`;
  };
  const show = k => { S.tab = k; drawTabs(); render() };
  nav.addEventListener("click", async e => {
    const c = e.target.closest("[data-close]");
    if (c) { const k = c.dataset.close, o = open(), i = o.indexOf(k);
      T.closed.push(k); if (S.tab === k) S.tab = o[i + 1] || o[i - 1]; drawTabs(); return render() }
    const a = e.target.closest(".tadd");
    if (a) { const r = a.getBoundingClientRect();
      const k = await menu(r.left, r.bottom + 4, [...T.closed.map(k => [k, TABS[k]]), ["-"], ["__all", "Reopen all tabs"], ["__reset", "Reset tab order"]]);
      if (!k) return;
      if (k === "__all") T.closed = [];
      else if (k === "__reset") { T.order = [...known]; T.closed = [] }
      else { T.closed = T.closed.filter(x => x !== k); T.order = [...T.order.filter(x => x !== k), k]; S.tab = k }
      drawTabs(); return render() }
    const t = e.target.closest("[data-t]"); if (t) show(t.dataset.t);
  });
  nav.addEventListener("auxclick", e => { const t = e.target.closest(".tab"); if (e.button === 1 && t && open().length > 1) { e.preventDefault(); $(".tclose", t)?.click() } });
  // reorder by drag and drop
  let dragK = null;
  nav.addEventListener("dragstart", e => { const t = e.target.closest(".tab"); if (!t) return; dragK = t.dataset.t;
    e.dataTransfer.effectAllowed = "move"; e.dataTransfer.setData("text/x-tab", dragK); t.classList.add("ghosted") });
  nav.addEventListener("dragover", e => { if (!dragK) return; const t = e.target.closest(".tab"); e.preventDefault();
    $$(".tab", nav).forEach(x => x.classList.remove("drop-l", "drop-r"));
    if (t && t.dataset.t !== dragK) { const r = t.getBoundingClientRect(); t.classList.add(e.clientX < r.left + r.width / 2 ? "drop-l" : "drop-r") } });
  nav.addEventListener("drop", e => { if (!dragK) return; e.preventDefault();
    const t = e.target.closest(".tab"); const o = T.order.filter(k => k !== dragK);
    if (t && t.dataset.t !== dragK) { const r = t.getBoundingClientRect(), i = o.indexOf(t.dataset.t) + (e.clientX < r.left + r.width / 2 ? 0 : 1); o.splice(i, 0, dragK) }
    else if (!t) o.push(dragK); else return;
    T.order = o; dragK = null; drawTabs() });
  nav.addEventListener("dragend", () => { dragK = null; $$(".tab", nav).forEach(x => x.classList.remove("drop-l", "drop-r", "ghosted")) });
  drawTabs();
})();
