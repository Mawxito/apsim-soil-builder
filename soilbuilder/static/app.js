"use strict";
const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => [...el.querySelectorAll(s)];
const api = async (url, opt = {}) => {
  const r = await fetch(url, opt.body && !(opt.body instanceof FormData)
    ? { ...opt, headers: { "Content-Type": "application/json" }, body: JSON.stringify(opt.body) } : opt);
  if (!r.ok) { const t = await r.text(); let m = t; try { m = JSON.parse(t).detail } catch {} throw new Error(m) }
  return r.json();
};
const esc = s => String(s ?? "").replace(/[&<>"]/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
const fmt = (v, d = 3) => v == null || Number.isNaN(v) ? "–" : (+v).toFixed(d);
let toastT;
const toast = m => { let t = $(".toast"); if (!t) { t = document.createElement("div"); t.className = "toast"; document.body.append(t) }
  t.textContent = m; t.classList.add("on"); clearTimeout(toastT); toastT = setTimeout(() => t.classList.remove("on"), 3500) };

const S = { meta: null, sid: null, study: null, mode: "file", corner: null, pts: [], tab: "soils", soil: null, poll: null };

/* ---------------------------------------------------------------- theme + map */
// Background map: CARTO light/dark (free key since Sept 2026, carto.com/basemaps/apikey), else OpenStreetMap.
const mapKey = () => (localStorage.getItem("mapKey") || "").trim();
function tileOpts() {
  const k = mapKey(), t = document.documentElement.dataset.theme;
  return k ? { url: `https://basemaps.cartocdn.com/rastertiles/${t === "dark" ? "dark_all" : "light_all"}/{z}/{x}/{y}{r}.png?key=${encodeURIComponent(k)}`,
               attribution: "© OpenStreetMap contributors © CARTO", cls: "" }
           : { url: "https://tile.openstreetmap.org/{z}/{x}/{y}.png", attribution: "© OpenStreetMap contributors",
               cls: t === "dark" ? "osm-dark" : "" };
}
const map = L.map("map", { zoomControl: false, worldCopyJump: true }).setView([20, 10], 2);
L.control.zoom({ position: "topright" }).addTo(map);   // the layer panel takes the left side
let base = null;
function setBase() {
  const o = tileOpts();
  if (base) map.removeLayer(base);
  base = L.tileLayer(o.url, { attribution: o.attribution, maxZoom: 18, className: o.cls });
  if (!document.getElementById("lyNoMap")?.checked) base.addTo(map).bringToBack();
}
setBase();
/* SoilGrids overlay (ISRIC WMS, as on soilgrids.org) and the 250 m pixel grid, each toggled from the map */
const SG = { wms: null, grid: L.geoJSON(null, { style: { color: "#888", weight: .6, opacity: .8, interactive: false } }) };
const sgCtl = L.control({ position: "topleft" });
sgCtl.onAdd = () => {
  const d = L.DomUtil.create("div", "sgctl");
  d.innerHTML = `<div class="ctlbar" title="Drag to move · double-click to put it back in the corner">
      <span class="grip" aria-hidden="true">⠿</span><span class="ctltitle">Layers</span>
      <button class="ctlfold" type="button" title="Fold / unfold" aria-label="Fold or unfold the layer panel" aria-expanded="true"></button></div>
    <div class="ctlbody">
    <div class="layctl"><label><input type="checkbox" id="lyMask" checked> Mask</label>
    <label><input type="checkbox" id="lyClusters" checked> Clusters</label>
    <label><input type="checkbox" id="lyRegions" checked> Regions</label>
    <label><input type="checkbox" id="lySoils" checked> Soils</label>
    <label title="hide the background map, keep the layers"><input type="checkbox" id="lyNoMap"> Disable map</label></div>
    <details class="ctlsec" id="sgSec" open><summary class="ctlhead">SoilGrids <a href="#" class="why" data-why="soilgrids" title="Why? Methods & sources">?</a></summary>
    <div class="ctlsecbody"><label><input type="checkbox" id="sgOn"> Show</label>
    <div class="ctlrow"><select id="sgProp">${["clay", "sand", "silt", "soc", "bdod", "phh2o", "cec", "cfvo", "nitrogen"].map(p => `<option>${p}</option>`).join("")}</select>
    <select id="sgDepth">${["0-5cm", "5-15cm", "15-30cm", "30-60cm", "60-100cm", "100-200cm"].map(p => `<option>${p}</option>`).join("")}</select></div>
    <label><input type="checkbox" id="sgGrid"> 250 m grid</label><span id="sgHint" class="hint"></span></div></details>
    </div>`;
  L.DomEvent.disableClickPropagation(d); L.DomEvent.disableScrollPropagation(d);
  return d;
};
sgCtl.addTo(map);
function sgWms() {
  if (SG.wms) { map.removeLayer(SG.wms); SG.wms = null }
  if (!$("#sgOn").checked) return;
  const p = $("#sgProp").value, dpt = $("#sgDepth").value;
  SG.wms = L.tileLayer.wms(`https://maps.isric.org/mapserv?map=/map/${p}.map`, {
    layers: `${p}_${dpt}_mean`, format: "image/png", transparent: true, version: "1.3.0", opacity: .65,
    attribution: "SoilGrids 2.0 © ISRIC (CC-BY 4.0)" }).addTo(map);
}
async function sgGrid() {
  SG.grid.clearLayers(); $("#sgHint").textContent = "";
  if (!$("#sgGrid").checked) { map.removeLayer(SG.grid); return }
  if (!map.hasLayer(SG.grid)) SG.grid.addTo(map);
  if (map.getZoom() < 11) { $("#sgHint").textContent = " zoom in"; return }
  const b = map.getBounds();
  const r = await api(`/api/sggrid?w=${b.getWest()}&s=${b.getSouth()}&e=${b.getEast()}&n=${b.getNorth()}`);
  if (r.too_many) { $("#sgHint").textContent = " zoom in"; return }
  SG.grid.addData(r);
}
$("#sgOn").onchange = sgWms; $("#sgProp").onchange = sgWms; $("#sgDepth").onchange = sgWms;
$("#sgGrid").onchange = sgGrid; map.on("moveend", () => { if ($("#sgGrid").checked) sgGrid() });
$("#mapKeyBtn").onclick = () => {
  const i = $("#mapKey"); i.hidden = !i.hidden; i.value = mapKey(); if (!i.hidden) i.focus();
};
$("#mapKey").onchange = e => { localStorage.setItem("mapKey", e.target.value.trim()); e.target.hidden = true; setBase(); };
const HIDDEN_SUBS = new Set();  // clusters unticked in the sidebar
const SUBCOL = ["#0072B2", "#E69F00", "#009E73", "#CC79A7", "#D55E00", "#56B4E9", "#F0E442", "#7F3C8D", "#11A579", "#3969AC", "#F2B701", "#E73F74", "#80BA5A", "#8B4513", "#4B4B8F", "#FF6F61", "#008080", "#B8860B", "#9C27B0", "#5D6D7E"];  // same list as CLUSTER_COLORS in figures.py
// i-th cluster colour: the 20 fixed colours, then golden-angle hues (same rule as figures.cluster_color)
function clusterColor(i) {
  if (i < SUBCOL.length) return SUBCOL[i];
  const h = (i * 0.618034) % 1, l = 0.45 + 0.12 * (i % 3) / 2, s = 0.65;
  const q = l < .5 ? l * (1 + s) : l + s - l * s, p = 2 * l - q;
  const f = t => { t = (t + 1) % 1; const v = t < 1 / 6 ? p + (q - p) * 6 * t : t < .5 ? q : t < 2 / 3 ? p + (q - p) * (2 / 3 - t) * 6 : p;
    return Math.round(v * 255).toString(16).padStart(2, "0") };
  return "#" + f(h + 1 / 3) + f(h) + f(h - 1 / 3);
}
// a sub-region takes the colour of its soil cluster (k colours over the zone), else its rank
const subColor = name => { const all = S.study?.results?.subregions || []; const x = all.find(r => r.region === name);
  return clusterColor(x && x.cluster ? x.cluster - 1 : Math.max(0, all.findIndex(r => r.region === name))) };
const subKey = x => x.cluster ? "C" + x.cluster : x.region;   // what one checkbox hides
// the sidebar list: one line per cluster (zone-wide k) or per sub-region
function clusterRows(R) {
  if (!R.length || !R[0].cluster) return R.map(x => ({ key: x.region, label: x.region, color: subColor(x.region),
    text: x.texture || x.dominant_texture || "", share: x.parent_share ?? x.share ?? 0 }));
  const tot = R.reduce((a, x) => a + x.crop_ha, 0), by = {};
  R.forEach(x => { const b = by[x.cluster] ||= { key: "C" + x.cluster, label: "C" + x.cluster, color: clusterColor(x.cluster - 1), ha: 0, regs: 0, top: x, text: "" };
    b.ha += x.crop_ha; b.regs++; if (x.crop_ha > b.top.crop_ha) b.top = x });
  return Object.values(by).sort((a, b) => a.label.localeCompare(b.label, undefined, { numeric: true })).map(b =>
    ({ ...b, text: b.top.dominant_texture + (b.regs > 1 ? ` · ${b.regs} regions` : ""), share: tot ? b.ha / tot : 0 }));
}
const cropStyle = f => ({ color: "#3f7d4e", weight: 0, fillOpacity: Math.min(.85, .15 + .8 * f.properties.share) });
const cropOnlyStyle = f => ({ color: "#1b5e20", weight: 0, fillOpacity: Math.min(1, .35 + .65 * f.properties.share) });
/* The crop mask and the clusters hold up to 100 000+ cells of 250 m. One Leaflet polygon per cell (as SVG or
   canvas paths) costs seconds per zoom and hundreds of MB, so a CellLayer keeps the cells in typed arrays and
   draws them on one canvas, one fill per colour/opacity, at whole-pixel positions like Leaflet's own paths.
   Same look, same sticky tooltips; it offers the GeoJSON layer methods the app uses (addData, clearLayers,
   setStyle, getBounds). */
const CELL_LAYERS = [];   // in drawing order: the topmost layer under the mouse gives the tooltip
const CELL_BATCH = 16;     // cells per fill: short paths fill fastest in the browser
const CellLayer = L.Layer.extend({
  initialize(opts) { L.setOptions(this, opts); this._cReset(); CELL_LAYERS.push(this) },
  _cReset() { this._cN = 0; this._cProps = []; this._cBuckets = []; this._cFeat = null; this._cXY = null; this._cOff = null; this._cBox = null },
  clearLayers() { this._cReset(); this._cDraw(); return this },
  addData(gj) {   // GeoJSON FeatureCollection of Polygon / MultiPolygon cells; replaces what was there
    const feats = gj.features || [], props = [], rings = [];
    let pts = 0;
    feats.forEach((f, i) => { props.push(f.properties || {});
      const g = f.geometry; if (!g) return;
      const polys = g.type === "Polygon" ? [g.coordinates] : g.type === "MultiPolygon" ? g.coordinates : [];
      for (const pl of polys) if (pl[0]) { rings.push(i, pl[0]); pts += pl[0].length } });
    const n = rings.length / 2, xy = new Float64Array(2 * pts), off = new Int32Array(n + 1), feat = new Int32Array(n),
      box = new Float64Array(4 * n), D = Math.PI / 180, MAXLAT = 85.0511287798;
    let k = 0;
    for (let c = 0; c < n; c++) {
      feat[c] = rings[2 * c]; off[c] = k / 2;
      let x0 = Infinity, y0 = Infinity, x1 = -Infinity, y1 = -Infinity;
      for (const [lon, lat] of rings[2 * c + 1]) {   // Web Mercator in world units of 1 (EPSG:3857 as Leaflet)
        const la = Math.max(-MAXLAT, Math.min(MAXLAT, lat)) * D;
        const x = lon / 360 + .5, y = .5 - Math.log(Math.tan(Math.PI / 4 + la / 2)) / (2 * Math.PI);
        xy[k++] = x; xy[k++] = y;
        if (x < x0) x0 = x; if (x > x1) x1 = x; if (y < y0) y0 = y; if (y > y1) y1 = y }
      box.set([x0, y0, x1, y1], 4 * c);
    }
    off[n] = k / 2;
    Object.assign(this, { _cN: n, _cProps: props, _cXY: xy, _cOff: off, _cFeat: feat, _cBox: box });
    this.setStyle(this.options.style);
    return this;
  },
  setStyle(style) {   // style(feature) -> {color, fillColor, fillOpacity, fill}, as for L.geoJSON
    this.options.style = style;
    const st = this._cProps.map(p => { const o = { color: "#3388ff", fillOpacity: .2, ...(style ? style({ properties: p }) : {}) };
      return o.fill === false || !(o.fillOpacity > 0) ? null : `${o.fillColor || o.color}|${o.fillOpacity}` });
    const by = new Map();
    for (let c = 0; c < this._cN; c++) { const key = st[this._cFeat[c]]; if (key) (by.get(key) || by.set(key, []).get(key)).push(c) }
    this._cShown = st;
    this._cBuckets = [...by].map(([key, ids]) => { const i = key.lastIndexOf("|");
      return { color: key.slice(0, i), alpha: +key.slice(i + 1), ids: Int32Array.from(ids) } });
    this._cDraw();
    return this;
  },
  getBounds() {
    const b = this._cBox; let x0 = Infinity, y0 = Infinity, x1 = -Infinity, y1 = -Infinity;
    for (let c = 0; c < this._cN; c++) { x0 = Math.min(x0, b[4 * c]); y0 = Math.min(y0, b[4 * c + 1]); x1 = Math.max(x1, b[4 * c + 2]); y1 = Math.max(y1, b[4 * c + 3]) }
    const ll = (x, y) => L.latLng(Math.atan(Math.sinh(Math.PI * (1 - 2 * y))) * 180 / Math.PI, (x - .5) * 360);
    return L.latLngBounds(ll(x0, y1), ll(x1, y0));
  },
  onAdd(map) {
    const c = this._cCanvas = L.DomUtil.create("canvas", "leaflet-zoom-animated");
    c.style.pointerEvents = "none";
    map.getPane("overlayPane").appendChild(c);
    map.on("moveend zoomend viewreset resize", this._cDraw, this).on("zoomanim", this._cAnim, this);
    this._cDraw();
  },
  onRemove(map) {
    L.DomUtil.remove(this._cCanvas); this._cCanvas = null;
    map.off("moveend zoomend viewreset resize", this._cDraw, this).off("zoomanim", this._cAnim, this);
    cellTip.hide(this);
  },
  _cAnim(e) {   // CSS-scale the last drawing during the zoom animation, as Leaflet does for its renderers
    const m = this._map, sc = m.getZoomScale(e.zoom), off = m._latLngBoundsToNewLayerBounds(m.getBounds(), e.zoom, e.center).min;
    L.DomUtil.setTransform(this._cCanvas, off, sc);
  },
  _cDraw() {
    const m = this._map, cv = this._cCanvas; if (!m || !cv) return;
    const size = m.getSize(), tl = m.containerPointToLayerPoint([0, 0]), r = window.devicePixelRatio || 1;
    L.DomUtil.setPosition(cv, tl);
    cv.width = Math.round(size.x * r); cv.height = Math.round(size.y * r);
    cv.style.width = size.x + "px"; cv.style.height = size.y + "px";
    const ctx = cv.getContext("2d"); ctx.setTransform(r, 0, 0, r, 0, 0);
    if (!this._cN) return;
    // layer pixel = round(world * 256 * 2^zoom) - pixel origin, as map.latLngToLayerPoint; canvas origin = tl
    const W = 256 * Math.pow(2, m.getZoom()), o = m.getPixelOrigin(), dx = -o.x - tl.x, dy = -o.y - tl.y;
    const xy = this._cXY, off = this._cOff, b = this._cBox, wx0 = (tl.x + o.x - 2) / W, wy0 = (tl.y + o.y - 2) / W,
      wx1 = (tl.x + o.x + size.x + 2) / W, wy1 = (tl.y + o.y + size.y + 2) / W;
    for (const bk of this._cBuckets) {
      ctx.fillStyle = bk.color; ctx.globalAlpha = bk.alpha; ctx.beginPath();
      let k = 0;
      for (const c of bk.ids) {
        if (b[4 * c + 2] < wx0 || b[4 * c] > wx1 || b[4 * c + 3] < wy0 || b[4 * c + 1] > wy1) continue;   // off screen
        const a = off[c], z = off[c + 1];
        ctx.moveTo(Math.round(xy[2 * a] * W) + dx, Math.round(xy[2 * a + 1] * W) + dy);
        for (let j = a + 1; j < z; j++) ctx.lineTo(Math.round(xy[2 * j] * W) + dx, Math.round(xy[2 * j + 1] * W) + dy);
        ctx.closePath();
        if (++k === CELL_BATCH) { ctx.fill(); ctx.beginPath(); k = 0 }   // short paths: a fill grows faster than its size
      }
      if (k) ctx.fill();
    }
  },
  _cHit(ll) {   // index of the shown cell under a lon/lat, or -1
    if (!this._cN) return -1;
    const la = Math.max(-85.0511287798, Math.min(85.0511287798, ll.lat)) * Math.PI / 180;
    const x = ll.lng / 360 + .5, y = .5 - Math.log(Math.tan(Math.PI / 4 + la / 2)) / (2 * Math.PI), b = this._cBox, xy = this._cXY;
    for (let c = this._cN - 1; c >= 0; c--) {
      if (x < b[4 * c] || x > b[4 * c + 2] || y < b[4 * c + 1] || y > b[4 * c + 3] || !this._cShown[this._cFeat[c]]) continue;
      let inside = false;
      for (let i = this._cOff[c], j = this._cOff[c + 1] - 1; i < this._cOff[c + 1]; j = i++) {
        const xi = xy[2 * i], yi = xy[2 * i + 1], xj = xy[2 * j], yj = xy[2 * j + 1];
        if ((yi > y) !== (yj > y) && x < (xj - xi) * (y - yi) / (yj - yi) + xi) inside = !inside;
      }
      if (inside) return c;
    }
    return -1;
  },
});
// one sticky tooltip for every cell layer: the topmost shown layer with a cell under the mouse
const cellTip = { tip: L.tooltip({ sticky: true }), owner: null, raf: 0,
  hide(layer) { if (!layer || this.owner === layer) { this.tip.remove(); this.owner = null; map.getContainer().style.cursor = "" } },
  move(e) {
    if (map.dragging.moving() || map._animatingZoom) return;
    // the cells lie over the region outlines: over a cell, the cell's tooltip replaces the region's
    const reg = e.originalEvent && layers.regions.getLayers().find(l => l._path && l._path === e.originalEvent.target);
    for (let i = CELL_LAYERS.length - 1; i >= 0; i--) {
      const l = CELL_LAYERS[i]; if (!map.hasLayer(l)) continue;
      const c = l._cHit(e.latlng); if (c < 0) continue;
      this.tip.setContent(l.options.tooltip(l._cProps[l._cFeat[c]])).setLatLng(e.latlng);
      if (!map.hasLayer(this.tip)) this.tip.addTo(map);
      if (reg) reg.closeTooltip();
      this.owner = l; map.getContainer().style.cursor = "pointer"; return;
    }
    this.hide();
    if (reg && reg.getTooltip() && !reg.isTooltipOpen()) reg.openTooltip(e.latlng);
  } };
map.on("mousemove", e => { cancelAnimationFrame(cellTip.raf); cellTip.raf = requestAnimationFrame(() => cellTip.move(e)) });
map.on("mouseout", () => { cancelAnimationFrame(cellTip.raf); cellTip.hide() });
const layers = { crop: new CellLayer({ style: f => cropStyle(f),
    tooltip: p => `${fmt(p.crop_ha, 1)} ha of crop · ${fmt(100 * p.share, 0)} % of the 250 m cell` }).addTo(map),
  subs: new CellLayer({ style: f => ({ color: subColor(f.properties.region), weight: 0,
      fillOpacity: HIDDEN_SUBS.has(subKey(f.properties)) ? 0 : .85 }),
    tooltip: p => `${esc(p.region)} · ${fmt(p.crop_ha, 0)} ha` }).addTo(map),
  regions: L.geoJSON(null).addTo(map), pts: L.layerGroup().addTo(map), soils: L.layerGroup().addTo(map), draft: L.layerGroup().addTo(map) };
function layerVis() {
  const noMap = $("#lyNoMap").checked;
  const show = (l, on) => on ? (map.hasLayer(l) || l.addTo(map)) : map.removeLayer(l);
  show(layers.crop, $("#lyMask").checked);
  show(layers.subs, $("#lyClusters").checked);
  show(layers.regions, $("#lyRegions").checked);
  show(layers.soils, $("#lySoils").checked);
  if (base) noMap ? map.removeLayer(base) : (map.hasLayer(base) || base.addTo(map).bringToBack());
  map.getContainer().classList.toggle("nomap", noMap);
  if (S.cropStyled !== noMap || S.cropStyledN !== S.cropN) {   // restyling 100 000 cells: only when it changes
    S.cropStyled = noMap; S.cropStyledN = S.cropN;
    layers.crop.setStyle(noMap ? cropOnlyStyle : cropStyle);   // stronger greens on a plain background
  }
}
["#lyMask", "#lyClusters", "#lyRegions", "#lySoils", "#lyNoMap"].forEach(q => $(q).onchange = layerVis);
// one checkbox per cluster: hide or show it on the map
const restyleSubs = () => layers.subs.setStyle(layers.subs.options.style);
$("#clusterInfo").addEventListener("change", e => {
  const n = e.target.dataset.sub; if (n == null) return;
  e.target.checked ? HIDDEN_SUBS.delete(n) : HIDDEN_SUBS.add(n);
  restyleSubs();
});
$("#clusterInfo").addEventListener("click", e => {
  const a = e.target.dataset.subs; if (!a) return; e.preventDefault();
  document.querySelectorAll("#clusterInfo [data-sub]").forEach(c => {
    c.checked = a === "all"; a === "all" ? HIDDEN_SUBS.delete(c.dataset.sub) : HIDDEN_SUBS.add(c.dataset.sub);
  });
  restyleSubs();
});
const css = v => getComputedStyle(document.documentElement).getPropertyValue(v).trim();
function setTheme(t) {
  document.documentElement.dataset.theme = t; localStorage.setItem("theme", t);
  setBase(); styleRegions(); if (S.study) render();
}
$("#theme").onclick = () => setTheme(document.documentElement.dataset.theme === "dark" ? "light" : "dark");
function styleRegions() { layers.regions.setStyle({ color: css("--accent"), weight: 1.5, fillOpacity: .08 }) }

map.on("click", async e => {
  const { lat, lng } = e.latlng;
  if (S.mode === "draw") {
    if (!S.corner) { S.corner = e.latlng; layers.draft.clearLayers(); L.circleMarker(e.latlng, { radius: 3, color: css("--accent") }).addTo(layers.draft); return }
    const b = L.latLngBounds(S.corner, e.latlng); S.corner = null; layers.draft.clearLayers();
    const name = $("#drawName").value.trim() || "area";
    const gj = { type: "FeatureCollection", features: [{ type: "Feature", properties: { region: name },
      geometry: { type: "Polygon", coordinates: [[[b.getWest(), b.getSouth()], [b.getEast(), b.getSouth()], [b.getEast(), b.getNorth()], [b.getWest(), b.getNorth()], [b.getWest(), b.getSouth()]]] } }] };
    await api(`/api/studies/${S.sid}/regions/geojson`, { method: "POST", body: gj });
    return load();
  }
  if (S.mode === "points") { S.pts.push({ name: `P${S.pts.length + 1}`, lat: +lat.toFixed(5), lon: +lng.toFixed(5) }); drawPts(); return }
  const r = await api(`/api/locate?lat=${lat}&lon=${lng}`);
  L.popup().setLatLng(e.latlng).setContent(placeHtml(r)).openOn(map);
});
function placeHtml(r) {
  const p = r.place, pl = r.plan;
  if (!pl) return `<b>${fmt(p.lat, 3)}, ${fmt(p.lon, 3)}</b><br>${esc(p.note)}`;
  return `<b>${esc(p.country)}</b> · ${esc(pl.region)}<br>Primary PTF: <b>${esc(ptfName(pl.primary))}</b><br>
    <span class="muted">Ensemble: ${pl.ensemble.map(ptfName).map(esc).join(", ")}<br>Workbook 1st choice: ${esc(pl.first_choice)}
    · confidence ${esc(pl.confidence)}</span>${p.note ? `<br><span class="muted">${esc(p.note)}</span>` : ""}`;
}
const ptfName = id => id === "ensemble_median" ? "ensemble median" : (S.meta?.ptfs.find(p => p.id === id)?.name || id);

/* ---------------------------------------------------------------- study (the home screen and routing: home.js) */
async function load(fit) {
  localStorage.setItem("study", S.sid);
  const sid = S.sid;
  const [study, plist] = await Promise.all([api(`/api/studies/${sid}`),          // both at once
                                            api("/api/presets").catch(() => S.meta.presets || [])]);
  if (sid !== S.sid) return;                               // another study was chosen meanwhile
  if (typeof AP !== "undefined") AP.info = null;           // tab APSIM asks again (files, .db, APSIM found)
  S.study = study;
  const st = S.study, s = st.settings;
  presetList(plist);
  $$("[data-k]").forEach(el => { const v = s[el.dataset.k]; if (el.type === "checkbox") el.checked = !!v;
    else el.value = el.type === "date" && v === "auto" ? "" : v ?? "" });
  presetHint(s);
  subOpt(); placeOpts(); srcInfo(); cropCells();
  $("#maskPath").value = st.mask_file || "";
  $("#maskCodes").value = (s.mask_codes || []).join(", ");
  parcelOpt(st.mask_file);
  $("#tplName").textContent = st.template_file ? "Template: inputs/template.apsimx (click to replace)" : "Optional .apsimx (default: ApsimX Wheat example)";
  layers.regions.clearLayers(); layers.pts.clearLayers(); layers.soils.clearLayers();
  if (st.regions) { layers.regions.addData(st.regions); styleRegions();
    layers.regions.eachLayer(l => l.bindTooltip(esc(l.feature.properties.region), { sticky: true }));
    if (fit) map.fitBounds(layers.regions.getBounds(), { padding: [20, 20] }) }
  S.pts = st.points ? st.points.map(p => ({ ...p })) : [];
  if (st.points) { setMode("points"); drawPts(); if (fit && S.pts.length) map.fitBounds(L.latLngBounds(S.pts.map(p => [p.lat, p.lon])).pad(.5), { maxZoom: 8 }) }
  else if (st.regions && S.mode === "points") setMode("file");
  $("#areaInfo").innerHTML = st.regions ? `<b>${st.regions.features.length}</b> region(s): ${st.regions.features.map(f => esc(f.properties.region)).join(", ")}`
    : st.points ? `<b>${st.points.length}</b> point(s)` : "No area yet.";
  $('[data-step="1"]').classList.toggle("done", !!(st.regions || st.points));
  $('[data-step="place"]').classList.toggle("done", !!s.country);
  $('[data-step="2"]').classList.toggle("done", !!(st.results && st.results.crop));
  $('[data-step="3"]').classList.toggle("done", !!(st.results && st.results.subregions));
  $("#clusterInfo").innerHTML = st.results?.subregions ? `<div class="subrow subhead"><span>Show on map</span>
    <span><a href="#" data-subs="all">all</a> · <a href="#" data-subs="none">none</a></span></div>` + clusterRows(st.results.subregions).map(x =>
    `<label class="subrow"><input type="checkbox" data-sub="${esc(x.key)}" ${HIDDEN_SUBS.has(x.key) ? "" : "checked"}>
    <span class="swatch" style="background:${x.color}"></span><span>${esc(x.label)} · ${esc(x.text)} · ${fmt(100 * x.share, 0)} %</span></label>`).join("") : "";
  $('[data-step="4"]').classList.toggle("done", !!st.template_file);
  const hasSims = !!(st.results && (st.results.simulations || []).length);
  $("#simZip").classList.toggle("hidden", !hasSims);
  if (hasSims) $("#simZip").href = `/api/studies/${S.sid}/zip?what=simulations`;
  S.hasSims = hasSims;
  if (st.job?.state === "running") watch();
  render();
}

/* ---------------------------------------------------------------- inputs */
$$("#areaMode button").forEach(b => b.onclick = () => setMode(b.dataset.m));
function setMode(m) {
  S.mode = m; S.corner = null; layers.draft.clearLayers();
  $$("#areaMode button").forEach(b => b.classList.toggle("on", b.dataset.m === m));
  $$("[data-p]").forEach(p => p.classList.toggle("hidden", p.dataset.p !== m));
  map.getContainer().style.cursor = m === "file" || m === "admin" ? "" : "crosshair";
}
function drawPts() {
  layers.pts.clearLayers();
  S.pts.forEach(p => L.circleMarker([p.lat, p.lon], { radius: 5, color: css("--accent"), fillOpacity: .8 }).bindTooltip(esc(p.name)).addTo(layers.pts));
  $("#pointList").innerHTML = S.pts.map((p, i) => `<li><span contenteditable data-i="${i}">${esc(p.name)}</span>
    <span class="muted">${p.lat}, ${p.lon}</span><button data-del="${i}" class="ghost">×</button></li>`).join("");
  $$("#pointList [data-del]").forEach(b => b.onclick = () => { S.pts.splice(+b.dataset.del, 1); drawPts() });
  $$("#pointList [contenteditable]").forEach(el => el.onblur = () => { S.pts[+el.dataset.i].name = el.textContent.trim() || `P${+el.dataset.i + 1}` });
}
$("#savePoints").onclick = async () => { if (!S.pts.length) return toast("Click the map to add points first.");
  await api(`/api/studies/${S.sid}/points`, { method: "POST", body: S.pts }); toast("Points saved."); load() };

async function upload(url, file, extra = "") {
  const fd = new FormData(); fd.append("file", file);
  return api(url + extra, { method: "POST", body: fd });
}
function dropzone(label, input, fn) {
  input.onchange = () => input.files[0] && fn(input.files[0]);
  label.ondragover = e => { e.preventDefault(); label.classList.add("over") };
  label.ondragleave = () => label.classList.remove("over");
  label.ondrop = e => { e.preventDefault(); label.classList.remove("over"); e.dataTransfer.files[0] && fn(e.dataTransfer.files[0]) };
}
dropzone($("#dropRegions"), $("#regionsFile"), async f => {
  try { const col = $("#regionColumn").value.trim();
    await upload(`/api/studies/${S.sid}/regions/file`, f, col ? `?column=${encodeURIComponent(col)}` : ""); load(true) }
  catch (e) { toast(e.message) } });
dropzone($("#dropTpl"), $("#tplFile"), async f => { try { await upload(`/api/studies/${S.sid}/template`, f); toast("Template saved."); load() } catch (e) { toast(e.message) } });

$("#maskPath").onchange = async e => {
  try { const r = await api(`/api/studies/${S.sid}/mask`, { method: "POST", body: { path: e.target.value } });
    $("#maskInfo").innerHTML = !r.info ? "No mask: fallback used." : r.info.kind === "parcels"
      ? `Parcels · ${esc(r.info.crs)} · ${r.info.features} features · columns: ${r.info.columns.slice(0, 8).map(esc).join(", ")}`
      : `${esc(r.info.crs)} · ${fmt(r.info.res, 1)} m · ${r.info.size.join(" × ")} px`;
    parcelOpt(r.mask_file);
    if (r.info?.kind === "parcels" && !$('[data-k="mask_column"]').value && r.info.columns.includes("CODE_CULTU")) {
      $('[data-k="mask_column"]').value = "CODE_CULTU";
      await api(`/api/studies/${S.sid}/settings`, { method: "POST", body: { mask_column: "CODE_CULTU" } }) }
    $('[data-step="2"]').classList.toggle("done", !!r.mask_file) }
  catch (err) { $("#maskInfo").textContent = err.message } };

function parcelOpt(path) { $(".parcel-opt").classList.toggle("hidden", !/\.(gpkg|shp|zip|geojson|json|parquet)$/i.test(path || "")) }
function subOpt() { $$(".sub-opt").forEach(e => e.classList.toggle("hidden", $('[data-k="subregions"]').value !== "clusters")) }
$$("[data-k]").forEach(el => el.onchange = async () => {
  if (el.dataset.k === "subregions") subOpt();
  if (el.dataset.k === "continent") { placeOpts(el.value); const b = S.meta.continents[el.value]; if (b) fitBox(b) }
  if (el.dataset.k === "country") { const c = S.meta.countries[el.value]; if (c) fitBox(c.bbox) }
  let v = el.type === "checkbox" ? el.checked : el.type === "number" ? +el.value : el.value;
  if (el.type === "date") {                  // simulation dates: empty = auto, start before end
    v = el.value || "auto";
    const a = $('[data-k="sim_start"]').value, b = $('[data-k="sim_end"]').value;
    if (a && b && a >= b) { toast("The start must be before the end."); el.value = S.study.settings[el.dataset.k] === "auto" ? "" : S.study.settings[el.dataset.k]; return }
  }
  if (el.dataset.k === "resolution_m") v = +v;
  try { await api(`/api/studies/${S.sid}/settings`, { method: "POST", body: { [el.dataset.k]: v } }); S.study.settings[el.dataset.k] = v;
    if (["country", "crop_type", "continent"].includes(el.dataset.k)) { S.study.settings[el.dataset.k] = v; srcInfo() }
    if (el.dataset.k === "preset") { toast("Preset applied: Build soils to write it into the .apsimx."); load() } } catch (e) { toast(e.message) } });

/* administrative units (geoBoundaries) */
$("#admLevel").onchange = async e => {
  const lv = e.target.value, c = $("#country").value;
  $("#admBox").classList.toggle("hidden", !lv);
  if (!lv) return;
  if (!c) { toast("Choose a country in step 1 first."); e.target.value = ""; $("#admBox").classList.add("hidden"); return }
  $("#admList").innerHTML = `<p class="hint admempty">Loading…</p>`; S.admSel = new Set(); admCount();
  try { S.adm = await api(`/api/admin?country=${c}&level=${lv}`); admFill() }
  catch (err) { $("#admList").innerHTML = ""; toast(err.message) } };
// a list of ticked units (S.admSel), searchable; ticks survive the search filter
function admFill() {
  const f = $("#admFilter").value.trim().toLowerCase(), sel = S.admSel || (S.admSel = new Set());
  const rows = (S.adm || []).filter(a => !f || a.name.toLowerCase().includes(f));
  $("#admList").innerHTML = rows.length ? rows.map(a => `<label class="admrow${sel.has(a.name) ? " on" : ""}">
    <input type="checkbox" value="${esc(a.name)}" ${sel.has(a.name) ? "checked" : ""}><span>${esc(a.name)}</span></label>`).join("")
    : `<p class="hint admempty">No unit matches “${esc(f)}”.</p>`;
  admCount();
}
function admCount() {
  const n = (S.admSel || new Set()).size;
  $("#admCount").textContent = n ? `${n} selected: ${[...S.admSel].slice(0, 3).join(", ")}${n > 3 ? "…" : ""}` : `${(S.adm || []).length} units · none selected`;
  $("#admUse").disabled = !n;
}
$("#admFilter").oninput = admFill;
$("#admList").onchange = e => {
  const n = e.target.value; e.target.checked ? S.admSel.add(n) : S.admSel.delete(n);
  e.target.closest(".admrow").classList.toggle("on", e.target.checked); admCount();
  const a = (S.adm || []).filter(x => S.admSel.has(x.name));
  if (a.length) fitBox([Math.min(...a.map(x => x.bbox[0])), Math.min(...a.map(x => x.bbox[1])), Math.max(...a.map(x => x.bbox[2])), Math.max(...a.map(x => x.bbox[3]))]) };
$("#admClear").onclick = e => { e.preventDefault(); S.admSel = new Set(); admFill() };
$("#admUse").onclick = async () => {
  const names = [...(S.admSel || [])];
  if (!names.length) return toast("Select at least one unit.");
  try { await api(`/api/studies/${S.sid}/regions/admin`, { method: "POST", body: { country: $("#country").value, level: +$("#admLevel").value, names } });
    toast(`Area: ${names.join(", ")}`); load(true) } catch (e) { toast(e.message) } };
$("#country").addEventListener("change", () => { $("#admLevel").value = ""; $("#admBox").classList.add("hidden") });

/* figures */
const openFig = what => window.open(`/api/studies/${S.sid}/figure/${what}?t=${Date.now()}`, "_blank");
$("#maskFig").onclick = () => S.study.results?.crop ? openFig("mask.png") : toast("Generate the crop mask first.");
$("#clusterFig").onclick = () => S.study.results?.subregions ? openFig("clusters.png") : toast("Generate the clusters first.");

/* place, crop, mask source */
const fitBox = b => map.fitBounds([[b[1], b[0]], [b[3], b[2]]]);
function placeOpts(cont) {
  const s = S.study.settings, M = S.meta;
  cont = cont ?? s.continent ?? "";
  $("#continent").innerHTML = `<option value="">any</option>` + Object.keys(M.continents).map(c => `<option>${esc(c)}</option>`).join("");
  $("#continent").value = cont;
  const list = Object.entries(M.countries).filter(([, c]) => !cont || c.continent === cont);
  $("#country").innerHTML = `<option value="">auto (from the area)</option>` + list.map(([k, c]) =>
    `<option value="${k}">${esc(c.name)}${c.parcels ? " · parcels" : ""}</option>`).join("");
  $("#country").value = list.some(([k]) => k === s.country) ? s.country : "";
  if (!$("#cropType").options.length) {     // filled by srcInfo with the crops the mask source can isolate
    $("#cropType").innerHTML = Object.entries(M.crops).map(([k, c]) => `<option value="${k}">${esc(c.label)}</option>`).join("");
    $("#cropType").value = s.crop_type || "wheat" }
}
async function srcInfo() {
  try { const r = await api(`/api/studies/${S.sid}/masksource`), s = S.study.settings;
    // crops: only those the mask source can isolate (outside France: the WorldCereal groups)
    const allowed = r.allowed || Object.keys(S.meta.crops);
    $("#cropType").innerHTML = allowed.map(k => `<option value="${k}">${esc(S.meta.crops[k].label)}</option>`).join("");
    $("#cropType").value = r.crop.key;
    if (s.crop_type !== r.crop.key) { s.crop_type = r.crop.key;
      await api(`/api/studies/${S.sid}/settings`, { method: "POST", body: { crop_type: r.crop.key } }) }
    $("#srcInfo").innerHTML = `Mask: <b>${esc(r.label)}</b>` + (r.country ? ` · ${esc(S.meta.countries[r.country]?.name || r.country)}` : "") +
      ` · APSIM crop ${esc(r.crop.apsim)}` +
      (r.replaced ? `<br>${esc(S.meta.crops[r.replaced]?.label || r.replaced)} cannot be isolated here: ${esc(r.crop.label)} is used.` : "") +
      (r.kind === "worldcereal" ? `<br>Only the crops WorldCereal can isolate are listed. <a href="${r.annex}" target="_blank">What to know about WorldCereal</a>` : "");
    cultivarOpts(r) } catch (e) { $("#srcInfo").textContent = "" } }
// cultivars: those of the crop's growth habit when the mask fixes it (WorldCereal winter / spring cereals)
async function cultivarOpts(r) {
  const cv = r.cultivars || {}, groups = Object.entries(cv), s = S.study.settings, el = $("#cultivar");
  $("#cultivarRow").classList.toggle("hidden", !groups.length);
  $("#cultivarHint").textContent = !groups.length ? "" : groups.length === 1 ?
    `Only ${groups[0][0]} cultivars: the mask is ${groups[0][0]} cereals.` : "";
  el.innerHTML = `<option value="auto">auto (from the climate)</option>` + groups.map(([h, l]) =>
    `<optgroup label="${h[0].toUpperCase() + h.slice(1)} types">${l.map(c => `<option>${esc(c)}</option>`).join("")}</optgroup>`).join("");
  const ok = s.cultivar === "auto" || groups.some(([, l]) => l.includes(s.cultivar));
  el.value = ok ? s.cultivar : "auto";
  if (!ok && groups.length) { s.cultivar = "auto";
    await api(`/api/studies/${S.sid}/settings`, { method: "POST", body: { cultivar: "auto" } }) } }
async function cropCells() {
  // the cells are fetched and drawn again only when the mask raster changed (crop_key), not on every reload
  const key = S.sid + ":" + (S.study.crop_key || "");
  let gj = S.cropGj;
  if (key !== S.cropKey) {
    S.cropKey = key;
    gj = S.study.crop_key ? await api(`/api/studies/${S.sid}/cropcells`).catch(() => null) : null;
    if (S.cropKey !== key) return;                      // another study was opened meanwhile
    S.cropGj = gj && { n: gj.features.length, cell_ha: gj.cell_ha };
    layers.crop.clearLayers(); if (gj && gj.features.length) layers.crop.addData(gj);
    S.cropN = (S.cropN || 0) + 1;
    gj = S.cropGj;
  }
  layerVis();
  if (S.fitCrop && gj && gj.n) { S.fitCrop = false; map.fitBounds(layers.crop.getBounds(), { padding: [20, 20] }) }
  const r = S.study.results?.crop;
  if (r) $("#maskInfo").innerHTML = r.map(c => `${esc(c.region)}: <b>${fmt(c.crop_ha_soilgrid ?? c.crop_ha, 0)}</b> ha` +
    (c.source ? ` <span class="muted">· ${esc(c.source)}</span>` : "")).join("<br>") + (gj ? `<br><span class="muted">${gj.n} cells of ${fmt(gj.cell_ha, 2)} ha</span>` : "");
}
async function job(url, body) {
  try { await api(url, { method: "POST", body: body || {} }); watch() } catch (e) { toast(e.message) } }
$("#maskBtn").onclick = () => job(`/api/studies/${S.sid}/cropmask`);
$("#clusterBtn").onclick = () => job(`/api/studies/${S.sid}/clusters`, { k: +$('[data-k="subregion_k"]').value || 4 });
$("#maskCodes").onchange = async e => {
  const v = e.target.value.split(",").map(x => x.trim()).filter(Boolean);
  await api(`/api/studies/${S.sid}/settings`, { method: "POST", body: { mask_codes: v } }) };

/* ---------------------------------------------------------------- run */
/* hover on Build soils: the cultivar, sowing windows and period that the build will write (Defaults tab) */
async function runTip(show) {
  let t = $("#runTip");
  if (!show) { if (t) t.classList.add("hidden"); return }
  if (!t) { t = document.createElement("div"); t.id = "runTip"; t.className = "runtip hidden"; document.body.append(t) }
  try {
    const p = await api(`/api/studies/${S.sid}/sowing`), w = Object.entries(p.windows || {});
    t.innerHTML = `<b>Build soils will write</b>
      <div>Cultivar: <b>${esc(p.cultivar)}</b> · ${fmt(p.population, 0)} plants/m²</div>
      <div>Sowing: ${w.map(([k, v]) => `${k ? `<b>${esc(k)}</b> ` : ""}${esc(v)}`).join(" · ")}</div>
      <div>Period: ${esc(p.start)} → ${esc(p.end)}</div>
      ${(p.warnings || []).length ? `<div class="warn">⚠ ${p.warnings.length > 1 ? `${p.warnings.length} sowing windows` : "This sowing window"} cannot be harvested before ${esc(p.end)}: no yield. Lengthen the period (Start / End).</div>` : ""}
      <div class="hint">Change them in the Defaults tab (sowing_dates, cultivar) or step 5.</div>`;
    const r = $("#run").getBoundingClientRect();
    t.classList.remove("hidden");                  // above the button (it sits at the bottom of the sidebar)
    t.style.left = `${r.left}px`; t.style.top = `${Math.max(6, r.top - t.offsetHeight - 6)}px`;
  } catch (e) { t.classList.add("hidden") }
}
$("#run").addEventListener("mouseenter", () => runTip(true));
$("#run").addEventListener("mouseleave", () => runTip(false));
$("#run").onclick = async () => { runTip(false);
  try { await api(`/api/studies/${S.sid}/run`, { method: "POST", body: {} }); watch() } catch (e) { toast(e.message) } };
async function fetchLai() {
  try { S.job = { kind: "lai", state: "running", fraction: 0, message: "11 Sentinel-2 LAI · starting", t0: Date.now() };
    await api(`/api/studies/${S.sid}/lai`, { method: "POST" }); S.tab = "lai"; syncTabs(); render(); watch() }
  catch (e) { S.job = null; toast(e.message); render() } }
async function uploadDb(e) {
  const fd = new FormData(); [...e.target.files].forEach(f => fd.append("files", f));
  try { const r = await api(`/api/studies/${S.sid}/apsim_db`, { method: "POST", body: fd });
    toast(`Compared on ${r.pairs} date(s).`); S.tab = "lai"; syncTabs(); load() } catch (err) { toast(err.message) }
  e.target.value = "" }
async function cancelJob() {
  try { const j = await api(`/api/studies/${S.sid}/cancel`, { method: "POST" });
    // stopped at once on screen; the server ends the work in flight in the background
    $("#cancelJob").classList.add("hidden"); $("#bar").style.width = "0"; $("#runMsg").textContent = "Cancelled.";
    if (S.job) { Object.assign(S.job, j, { state: "cancelled" }); laiProgress() } } catch (e) { toast(e.message) } }
$("#cancelJob").onclick = cancelJob;
function watch() {
  const btns = ["#run", "#maskBtn", "#clusterBtn"].map(q => $(q));
  clearInterval(S.poll); btns.forEach(b => b.disabled = true); $("#cancelJob").classList.remove("hidden");
  S.poll = setInterval(async () => {
    const j = await api(`/api/studies/${S.sid}/status`);
    $("#cancelJob").classList.toggle("hidden", j.state !== "running");
    $("#bar").style.width = `${Math.round(100 * (j.fraction || 0))}%`;
    $("#runMsg").textContent = j.state === "error" ? `Error: ${j.error}` : j.message || "";
    if (j.kind === "lai" || (S.job?.kind === "lai" && j.kind !== "apsim")) { S.job = Object.assign({ t0: S.job?.t0 || Date.now() }, j, { kind: "lai" }); laiProgress() }
    if (j.kind === "apsim") { S.job = Object.assign({ t0: S.job?.kind === "apsim" && S.job.t0 || Date.now() }, j); apsimProgress() }
    if (j.state !== "running") { clearInterval(S.poll); btns.forEach(b => b.disabled = false);
      if (j.state === "error") toast(`Error: ${j.error}`);
      if (j.state === "cancelled") { $("#bar").style.width = "0"; $("#runMsg").textContent = "Cancelled."; toast("Cancelled."); load() }
      if (j.state === "done") { $("#bar").style.width = "100%"; S.fitCrop = ["mask", "clusters"].includes(j.kind);
        const what = { lai: "Sentinel-2 LAI fetched.", mask: "Crop mask ready.", clusters: "Clusters ready.", observed: "Observed yields fetched.",
          apsim: `APSIM done: ${j.info?.n_ok ?? "?"} / ${j.info?.n_files ?? "?"} file(s) with harvests, loaded in Yield.` }[j.kind] || "Soils built.";
        toast((j.warnings || []).length ? `${what} ${j.warnings.length} warning(s): ${j.warnings[0]}` : what); load() } }
  }, 700);
}

/* ---------------------------------------------------------------- results */
// result tabs (order, closed tabs): panels.js
const kept = () => (S.study?.results?.soils || []).filter(s => s.kept);
const plans = () => S.study?.results?.plans || {};
const checkOf = id => (S.study?.results?.checks || []).find(c => c.soil_id === id);
const tagFor = st => `<span class="tag ${st === "OK" ? "ok" : st === "ERROR" ? "err" : "warn"}">${st || "–"}</span>`;

function render() {
  const r = S.study?.results || {};
  layers.soils.clearLayers();
  kept().forEach(s => s.lat != null && L.circleMarker([s.lat, s.lon], { radius: 4 + 8 * Math.sqrt(s.weight), color: css("--dul"), weight: 1, fillOpacity: .35 })
    .bindTooltip(`${esc(s.soil_id)} · ${esc(s.soil_class)} · ${(100 * s.weight).toFixed(0)} %`).on("click", () => { S.soil = s.soil_id; S.tab = "profile"; syncTabs(); render() }).addTo(layers.soils));
  const subKey = r.subregions ? S.sid + ":" + r.subregions.map(x => x.region + x.crop_ha).join() : "";
  if (subKey !== S.subKey) {
    S.subKey = subKey; layers.subs.clearLayers();
    if (subKey) fetch(`/api/studies/${S.sid}/file?path=subregions.geojson&t=${Date.now()}`).then(x => x.ok ? x.json() : null)
      .then(gj => { if (gj && S.subKey === subKey) layers.subs.addData(gj) });
  }
  const out = $("#out");
  if (S.tab === "ranking") return out.innerHTML = rankingHtml();
  if (S.tab === "lai") { out.innerHTML = laiHtml(); return laiBind() }
  if (S.tab === "yield") { out.innerHTML = yieldHtml(); return yieldBind() }
  if (S.tab === "apsim") { out.innerHTML = apsimHtml(); return apsimBind() }
  if (S.tab === "inputs") return inputsTab(out);
  if (S.tab === "defaults") return defaultsTab(out);
  if (S.tab === "methods") return methodsTab(out);
  if (!r.soils) return out.innerHTML = `<p class="empty">No results yet. Choose an area, then <b>Build soils</b>.</p>`;
  out.innerHTML = { soils: soilsHtml, profile: profileHtml, ptf: ptfHtml, checks: checksHtml, files: filesHtml }[S.tab]();
  $$("tr[data-soil]", out).forEach(tr => tr.onclick = () => { S.soil = tr.dataset.soil; S.tab = "profile"; syncTabs(); render() });
  const sel = $("#soilSel"); if (sel) sel.onchange = e => { S.soil = e.target.value; render() };
}
const syncTabs = () => window.drawTabs ? drawTabs() : $$("#tabs button").forEach(x => x.classList.toggle("on", x.dataset.t === S.tab));

function soilsHtml() {
  const rows = kept(), P = plans(), log = S.study.results.log || {};
  const warn = (log.warnings || []).map(w => `<li>${esc(w)}</li>`).join("");
  const crop = (S.study.results.crop || []).map(c => `<tr><td>${esc(c.region)}</td><td class="num">${fmt(c.crop_ha_mask, 0)}</td>
    <td class="num">${fmt(c.crop_ha_soilgrid, 0)}</td><td class="num">${c.rel_error_pct == null ? "–" : fmt(c.rel_error_pct, 2) + " %"}</td><td>${esc(c.source)}</td><td>${esc(c.mask_origin || "")}</td></tr>`).join("");
  return `${warn ? `<ul class="reasons">${warn}</ul>` : ""}
  <table><thead><tr><th>Soil</th><th>Region</th><th>Class (0–30 / 30–100 cm)</th><th class="num">Crop ha</th><th class="num">Weight</th>
  <th>Primary PTF</th><th>Difficult</th><th class="num">PAW mm</th><th>Check</th></tr></thead><tbody>
  ${rows.map(s => { const p = P[s.soil_id] || {}; const paw = (S.study.results.layers || []).filter(l => l.soil_id === s.soil_id).reduce((a, l) => a + l.PAW_mm, 0);
    return `<tr class="click${S.soil === s.soil_id ? " sel" : ""}" data-soil="${s.soil_id}"><td><b>${s.soil_id}</b></td><td>${esc(s.region)}</td><td>${esc(s.soil_class)}</td>
    <td class="num">${fmt(s.crop_ha, 0)}</td><td class="num">${fmt(s.weight, 3)}</td><td>${esc(ptfName(p.primary_used))}</td>
    <td>${p.difficult && p.difficult !== "none" ? `<span class="tag warn">${esc(p.difficult)}</span>` : "–"}</td><td class="num">${fmt(paw, 0)}</td>
    <td>${tagFor(checkOf(s.soil_id)?.status)}</td></tr>` }).join("")}</tbody></table>
  ${subsHtml()}
  ${crop ? `<h2 style="margin-top:18px">Crop area check</h2><table><thead><tr><th>Region</th><th class="num">ha (mask)</th><th class="num">ha (soil grid)</th><th class="num">Δ</th><th>Source</th><th>Mask</th></tr></thead><tbody>${crop}</tbody></table>` : ""}`;
}

/* the Start / End of step 5 (sim_start / sim_end), "" when auto */
function simPeriod() {
  const s = S.study?.settings || {}, d = v => v && v !== "auto" ? String(v).slice(0, 10) : "";
  return [d(s.lai_start) || d(s.sim_start), d(s.lai_end) || d(s.sim_end)];
}
/* LAI tab header: Fetch Sentinel-2 LAI and Compare APSIM .db, with the period they use */
function laiActions() {
  const [a, b] = simPeriod(), busy = S.job?.kind === "lai" && S.job.state === "running";
  const per = a || b ? `${a || "simulation start"} → ${b || "simulation end"} (Start / End of step 5)` : "the simulation period of each region";
  return `<div class="laiact">
      <button id="laiFetch" class="primary" ${!S.hasSims ? "disabled title=\"Build soils first\"" : busy ? "disabled" : ""}>${busy ? "Fetching Sentinel-2 LAI…" : "Fetch Sentinel-2 LAI"}</button>
      <label class="file" title="The .db APSIM writes next to the .apsimx after Run">Compare APSIM .db<input id="laiDb" type="file" accept=".db" multiple hidden></label>
      <span class="hint">Sentinel-2 period: ${esc(per)}</span></div>
    <div id="laiProg" class="laiprog hidden"><div class="laiprog-top"><b id="laiPct">0 %</b><span id="laiMsg"></span><span id="laiTime" class="hint"></span>
      <button id="laiCancel" class="xbtn" title="Cancel the Sentinel-2 fetch">×</button></div>
      <div class="laiprog-bar"><div id="laiBar"></div></div></div>`;
}
/* the big progress bar of the LAI tab, fed by watch() */
function laiProgress() {
  const j = S.job, box = $("#laiProg"); if (!box || !j || j.kind !== "lai") return;
  const run = j.state === "running", pct = Math.round(100 * (run ? j.fraction || 0 : j.state === "done" ? 1 : j.fraction || 0));
  box.classList.toggle("hidden", !run && j.state !== "error");
  box.classList.toggle("err", j.state === "error");
  $("#laiBar").style.width = `${pct}%`;
  $("#laiPct").textContent = j.state === "error" ? "Error" : `${pct} %`;
  $("#laiMsg").textContent = j.state === "error" ? j.error || "" : (j.message || "").replace(/^11 Sentinel-2 LAI · /, "");
  const s = Math.round((Date.now() - (j.t0 || Date.now())) / 1000), el = `${Math.floor(s / 60)} min ${String(s % 60).padStart(2, "0")} s`;
  const dur = x => x >= 3600 ? `${Math.floor(x / 3600)} h ${String(Math.round(x % 3600 / 60)).padStart(2, "0")} min` : `${Math.max(1, Math.round(x / 60))} min`;
  // estimate from the server: seconds per date measured so far x dates left (regions not read yet included)
  const eta = j.eta != null ? j.eta : pct >= 3 ? s * (100 - pct) / pct : null;
  const left = run && eta != null ? ` · about ${dur(eta)} left (estimated total ${dur(s + eta)})` : run ? " · estimating time…" : "";
  $("#laiTime").textContent = run ? `${el} elapsed${left}` : "";
  const x = $("#laiCancel"); if (x) x.classList.toggle("hidden", !run);
  const f = $("#laiFetch"); if (f) { f.disabled = run || !S.hasSims; f.textContent = run ? "Fetching Sentinel-2 LAI…" : "Fetch Sentinel-2 LAI" }
}
function laiHtml() {
  const r = S.study?.results || {}, O = r.lai_obs || [], Sm = r.lai_sim || [], M = r.lai_metrics || [];
  if (!O.length && !Sm.length) return laiActions() + `<p class="empty">No LAI yet. After <b>Build soils</b>, click <b>Fetch Sentinel-2 LAI</b>: it reads every
    Sentinel-2 scene between the Start and End of step 5 (or of the simulation period) over the crop pixels of each region (or cluster).
    Then run the .apsimx in APSIM and load its <b>.db</b> with <b>Compare APSIM .db</b>: both curves are then drawn here.</p>`;
  const regs = [...new Set([...O.map(o => o.region), ...Sm.map(o => o.region)])];
  const dates = [...O.map(o => o.date), ...Sm.map(o => o.date)].sort();
  const [pa, pb] = simPeriod(), key = `${S.sid}|${pa}|${pb}`;
  if (S.lai && S.lai.key !== key) S.lai = null;       // Start / End changed: the chart follows them again
  const L_ = S.lai = Object.assign({ key, reg: regs[0], from: pa || dates[0], to: pb || dates[dates.length - 1], mode: "overlay" }, S.lai || {});
  if (!regs.includes(L_.reg)) L_.reg = regs[0];
  const inP = x => x.region === L_.reg && x.date >= L_.from && x.date <= L_.to;
  const o = O.filter(inP), sm = Sm.filter(inP), m = M.find(x => x.region === L_.reg);
  const legend = `<p class="hint"><span class="swatch" style="background:#2e8b57;border-radius:50%"></span>Sentinel-2 median LAI of the crop pixels (bar p25–p75, SNAP network as in vercye)
    &nbsp; <span class="swatch" style="background:#0072B2;height:3px"></span>APSIM simulated LAI (soils weighted)${!Sm.length ? " · <b>upload the APSIM .db to add the simulated curve</b>" : ""}${!O.length ? " · <b>fetch the Sentinel-2 LAI to add the observed curve</b>" : ""}</p>`;
  const charts = L_.mode === "side"
    ? `<div style="display:grid;grid-template-columns:1fr 1fr;gap:10px"><div><b>Sentinel-2</b>${laiSvg(o, [])}</div><div><b>APSIM</b>${laiSvg([], sm)}</div></div>`
    : laiSvg(o, sm);
  return laiActions() + `<div class="laidl">
      <select id="laiReg">${regs.map(x => `<option ${x === L_.reg ? "selected" : ""}>${esc(x)}</option>`).join("")}</select>
      <input id="laiFrom" type="date" value="${L_.from}"> → <input id="laiTo" type="date" value="${L_.to}">
      <select id="laiMode"><option value="overlay" ${L_.mode === "overlay" ? "selected" : ""}>overlaid</option><option value="side" ${L_.mode === "side" ? "selected" : ""}>side by side</option></select>
    </div>
    ${m ? `<p class="hint">${m.n_dates} matched dates · RMSE ${fmt(m.rmse, 2)} · bias ${fmt(m.bias, 2)}${m.r != null ? " · r " + fmt(m.r, 2) : ""} · peak obs ${fmt(m.obs_peak, 1)} / sim ${fmt(m.sim_peak, 1)}</p>` : ""}
    ${legend}${charts}
    <div class="laidl"><b>Download PNG</b>
      <button class="ghost small" data-lai="overlay">overlaid (1 chart)</button>
      <button class="ghost small" data-lai="side">side by side (1 image)</button>
      <button class="ghost small" data-lai="obs">Sentinel-2 only</button>
      <button class="ghost small" data-lai="sim">APSIM only</button>
      <button class="ghost small" data-lai="zip">both apart (.zip)</button>
      <b style="margin-left:8px">CSV</b><button class="ghost small" data-lai="csv">points of both curves</button></div>`;
}
function laiBind() {
  const f = $("#laiFetch"); if (f) f.onclick = fetchLai;
  const x = $("#laiCancel"); if (x) x.onclick = cancelJob;
  const db = $("#laiDb"); if (db) db.onchange = uploadDb;
  laiProgress();
  const L_ = S.lai; if (!L_ || !$("#laiReg")) return;
  $("#laiReg").onchange = e => { L_.reg = e.target.value; render() };
  $("#laiFrom").onchange = e => { L_.from = e.target.value; render() };
  $("#laiTo").onchange = e => { L_.to = e.target.value; render() };
  $("#laiMode").onchange = e => { L_.mode = e.target.value; render() };
  $$("[data-lai]").forEach(b => b.onclick = () => { const m = b.dataset.lai, q = `region=${encodeURIComponent(L_.reg)}&start=${L_.from}&end=${L_.to}`;
    window.open(`/api/studies/${S.sid}/figure/${m === "zip" ? "lai.zip" : m === "csv" ? "lai.csv" : "lai.png"}?${q}&mode=${["zip", "csv"].includes(m) ? "overlay" : m}`, "_blank") });
}

/* APSIM inputs: deduced from the data vs defaults */
async function inputsTab(out) {
  out.innerHTML = `<p class="hint">Loading…</p>`;
  let r; try { r = await api(`/api/studies/${S.sid}/inputs${S.inSim ? `?simulation=${encodeURIComponent(S.inSim)}` : ""}`) }
  catch (e) { return out.innerHTML = `<p class="empty">${esc(e.message)}</p>` }
  const tbl = (g, title, note) => { const rows = r.rows.filter(x => x.group === g);
    return `<div class="grp"><h2>${title}</h2><span class="tag ${g === "deduced" ? "ok" : "warn"}">${rows.length}</span><span class="hint">${note}</span></div>
    <table class="inputs"><thead><tr><th>Node</th><th>Parameter</th><th>Value</th><th>Unit</th><th>${g === "deduced" ? "Deduced / calculated from" : "Default"}</th></tr></thead><tbody>
    ${rows.map(x => `<tr><td class="muted">${esc(x.node)}</td><td><b>${esc(x.parameter)}</b></td><td class="v">${esc(String(x.value))}</td><td>${esc(x.unit || "")}</td>
      <td>${esc(x.source)}${x.setting ? ` <a href="#" data-def="${esc(x.setting.replace("apsim_defaults.", ""))}">edit</a>` : ""}</td></tr>`).join("")}</tbody></table>` };
  out.innerHTML = `<p>Simulation <select id="inSim">${r.simulations.map(n => `<option ${n === r.simulation ? "selected" : ""}>${esc(n)}</option>`).join("")}</select>
    <span class="hint">every input value of the generated .apsimx</span></p>` +
    tbl("deduced", "Deduced or calculated from the data", "SoilGrids, PTF, crop mask, weather, climate") +
    tbl("default", "Defaults", "values not taken from the data: editable in the Defaults tab when marked “edit”, else fixed by the APSIM template");
  $("#inSim").onchange = e => { S.inSim = e.target.value; inputsTab(out) };
  $$("[data-def]", out).forEach(a => a.onclick = ev => { ev.preventDefault(); S.defFocus = a.dataset.def; S.tab = "defaults"; syncTabs(); render() });
}
async function defaultsTab(out) {
  const d = await api(`/api/studies/${S.sid}/defaults`);
  presetList(d.presets, d.preset.id);
  const val = v => v !== null && typeof v === "object" && (!Array.isArray(v) || v.some(x => typeof x === "object")) ? JSON.stringify(v)
    : Array.isArray(v) ? v.join(", ") : v === null || v === undefined ? "null" : v;
  const sections = [...new Set(d.rows.map(x => x.section))];
  const tbl = sec => { const rows = d.rows.filter(x => x.section === sec), inP = rows.every(x => x.in_preset);
    return `<h2 style="margin-top:14px">${esc(sec)}${inP ? "" : '<small class="nopreset">not saved in presets</small>'}</h2>
    <table class="defs"><thead><tr><th>Parameter</th><th>APSIM</th><th style="width:34%">Value</th><th>Unit</th><th>Default</th><th>What it is</th></tr></thead><tbody>
    ${rows.map(x => `<tr class="${x.changed ? "changed" : ""}"><td><b>${esc(x.key)}</b></td><td class="muted">${esc(x.field)}</td>
      <td><input data-dk="${esc(x.key)}" value="${esc(String(val(x.value)))}"></td><td>${esc(x.unit)}</td><td class="muted">${esc(String(val(x.default)))}</td><td>${esc(x.help)}</td></tr>`).join("")}</tbody></table>` };
  const P = d.preset;
  out.innerHTML = `<div class="presetbar">
      <label>Preset</label><select id="defPreset">${d.presets.map(p => `<option value="${esc(p.id)}" ${p.id === P.id ? "selected" : ""}>${esc(p.label)}${p.user ? "" : " (built-in)"}</option>`).join("")}</select>
      ${P.crop ? `<span class="hint">Crop: <b>${esc(P.crop)}</b></span>` : ""}
      <button id="pApply" class="ghost small">Apply</button>
      ${P.modified && P.id !== "none" ? '<span class="tag">modified</span>' : ""}
      <button id="pSave" class="ghost small" ${P.user ? "" : "disabled title=\"built-in presets are read-only: save as new\""}>Save</button>
      <button id="pDel" class="ghost small" ${P.user ? "" : "disabled"}>Delete</button>
      <span class="sep"></span>
      <input id="pName" placeholder="New preset name"><button id="pNew" class="ghost small">Save as new preset</button>
    </div>
    <p class="hint">Every value the soil builder does not take from the data. Change one and press Enter; then <b>Build soils</b> again to write them into the .apsimx.
    A preset keeps the soil, management, PTF, layer and simulation settings (not the area, mask, clusters or Sentinel-2 options); your presets are shared by all the studies of this folder.
    Lists and dates: JSON, e.g. <code>{"Early": ["1-oct", "25-oct"]}</code>. Depth profiles: 7 values at 7.5, 22.5, 45, 75, 105, 135, 165 cm.</p>
    <p><button id="defReset" class="ghost small">Reset all to defaults</button></p>` + sections.map(tbl).join("");
  const act = async (body, msg) => { try { await api(`/api/studies/${S.sid}/preset`, { method: "POST", body }); toast(msg); await load() } catch (e) { toast(e.message) } };
  $("#pApply").onclick = () => act({ action: "apply", id: $("#defPreset").value }, "Preset applied: Build soils to write it into the .apsimx.");
  $("#pSave").onclick = () => act({ action: "save", id: P.id }, `Preset “${P.label}” saved.`);
  $("#pDel").onclick = () => { if (confirm(`Delete the preset “${P.label}”? The study keeps its values.`)) act({ action: "delete", id: P.id }, "Preset deleted.") };
  $("#pNew").onclick = () => act({ action: "save_new", name: $("#pName").value }, `Preset “${$("#pName").value}” saved.`);
  $$("[data-dk]", out).forEach(i => i.onchange = async () => {
    try { await api(`/api/studies/${S.sid}/defaults`, { method: "POST", body: { values: { [i.dataset.dk]: i.value } } }); toast(`${i.dataset.dk} saved: Build soils to apply.`); await load() }
    catch (e) { toast(e.message) } });
  $("#defReset").onclick = async () => { await api(`/api/studies/${S.sid}/defaults`, { method: "POST", body: { reset: true } }); toast("Defaults restored."); await load() };
  if (S.defFocus) { const i = $(`[data-dk="${S.defFocus}"]`, out); if (i) { i.focus(); i.scrollIntoView({ block: "center" }) } S.defFocus = null }
}

function laiSvg(o, s) {
  const W = 760, H = 220, P = { l: 34, r: 8, t: 8, b: 22 };
  const t = d => new Date(d).getTime(), all = [...o.map(x => t(x.date)), ...s.map(x => t(x.date))];
  if (!all.length) return `<p class="empty">No data in this period.</p>`;
  const x0 = Math.min(...all), x1 = Math.max(...all), ymax = Math.max(4, ...o.map(x => x.lai_p75 || 0), ...s.map(x => x.lai_sim || 0));
  const X = d => P.l + (t(d) - x0) / Math.max(1, x1 - x0) * (W - P.l - P.r), Y = v => H - P.b - v / ymax * (H - P.t - P.b);
  const grid = [0, 2, 4, 6, 8].filter(v => v <= ymax).map(v => `<line x1="${P.l}" x2="${W - P.r}" y1="${Y(v)}" y2="${Y(v)}" class="gl"/><text x="${P.l - 6}" y="${Y(v) + 4}" text-anchor="end">${v}</text>`).join("");
  const yrs = []; for (let y = new Date(x0).getFullYear() + 1; y <= new Date(x1).getFullYear(); y++) yrs.push(y);
  const xt = yrs.map(y => `<line x1="${X(y + "-01-01")}" x2="${X(y + "-01-01")}" y1="${P.t}" y2="${H - P.b}" class="gl"/><text x="${X(y + "-01-01")}" y="${H - 6}" text-anchor="middle">${y}</text>`).join("");
  const line = s.length ? `<path class="sim" d="${s.map((p, i) => (i ? "L" : "M") + X(p.date).toFixed(1) + " " + Y(p.lai_sim).toFixed(1)).join("")}"/>` : "";
  const pts = o.map(p => `<line class="obsr" x1="${X(p.date)}" x2="${X(p.date)}" y1="${Y(p.lai_p25)}" y2="${Y(p.lai_p75)}"/><circle class="obs" cx="${X(p.date)}" cy="${Y(p.lai_median)}" r="2.6"><title>${p.date}: LAI ${p.lai_median} (${Math.round(100 * p.clear_frac)} % clear)</title></circle>`).join("");
  return `<svg class="laichart" viewBox="0 0 ${W} ${H}">${grid}${xt}${line}${pts}</svg>`;
}

function subsHtml() {
  const R = S.study.results.subregions || []; if (!R.length) return "";
  const v = (x, k) => x[k] == null ? "–" : fmt(x[k], 0) + " %";
  return `<h2 style="margin-top:18px">Sub-regions (clusters)</h2><table><thead><tr><th>Sub-region</th><th>Region</th><th>Dominant texture</th>
  <th class="num">Clay 0–30</th><th class="num">Sand 0–30</th><th class="num">Clay 30–100</th><th class="num">Crop ha</th><th class="num">Share</th></tr></thead><tbody>
  ${R.map(x => `<tr><td><span class="swatch" style="background:${subColor(x.region)}"></span>${esc(x.region)}</td><td>${esc(x.parent_region)}</td><td>${esc(x.dominant_texture)}</td>
  <td class="num">${v(x, "clay_0-30_pct")}</td><td class="num">${v(x, "sand_0-30_pct")}</td><td class="num">${v(x, "clay_30-100_pct")}</td>
  <td class="num">${fmt(x.crop_ha, 0)}</td><td class="num">${fmt(100 * x.parent_share, 0)} %</td></tr>`).join("")}</tbody></table>`;
}

function profileHtml() {
  const ks = kept(); if (!ks.length) return `<p class="empty">No soil.</p>`;
  if (!ks.find(s => s.soil_id === S.soil)) S.soil = ks[0].soil_id;
  const id = S.soil, s = ks.find(k => k.soil_id === id), p = plans()[id] || {}, c = checkOf(id) || {};
  const L = (S.study.results.layers || []).filter(l => l.soil_id === id);
  const E = (S.study.results.ptf || []).filter(l => l.soil_id === id);
  const opts = ks.map(k => `<option value="${k.soil_id}"${k.soil_id === id ? " selected" : ""}>${k.soil_id} · ${esc(k.region)} · ${esc(k.soil_class)}</option>`).join("");
  return `<div class="grid2"><div>
    <select id="soilSel" style="margin-bottom:8px">${opts}</select>
    <div class="legend"><span><i style="background:var(--ll)"></i>LL15</span><span><i style="background:var(--dul)"></i>DUL</span>
    <span><i style="background:var(--sat)"></i>SAT</span><span class="muted">bands = PTF ensemble range</span></div>
    ${chart(L, E)}</div><div>
    <dl class="kv"><dt>Region</dt><dd>${esc(s.region)} · weight ${fmt(s.weight, 3)}</dd>
      <dt>PTF region</dt><dd>${esc(p.region)} ${p.country ? `(${esc(p.country)})` : ""} · confidence ${esc(p.confidence)}</dd>
      <dt>Primary</dt><dd><b>${esc(ptfName(p.primary_used))}</b> · DUL at ${p.dul_kpa} kPa</dd>
      <dt>Ensemble</dt><dd>${(p.ensemble_used || []).map(ptfName).map(esc).join(", ")}</dd>
      <dt>Difficult soil</dt><dd>${esc(p.difficult)} ${(p.difficult_reasons || []).map(esc).join("; ")}</dd>
      <dt>APSIM check</dt><dd>${tagFor(c.status)}</dd></dl>
    <ul class="reasons">${[...(p.reasons || []), ...(p.flags || []), ...(c.fixes || []), ...(c.warnings || []), ...(c.errors || [])].map(x => `<li>${esc(x)}</li>`).join("")}</ul>
  </div></div>
  <table style="margin-top:12px"><thead><tr><th>Layer (mm)</th><th class="num">BD</th><th class="num">AirDry</th><th class="num">LL15</th><th class="num">DUL</th>
  <th class="num">SAT</th><th class="num">KS mm/d</th><th class="num">KL</th><th class="num">C %</th><th class="num">pH</th><th class="num">Clay</th><th class="num">Sand</th><th class="num">PAW mm</th></tr></thead>
  <tbody>${L.map(l => `<tr><td>${l.top_mm}–${l.bottom_mm}</td><td class="num">${fmt(l.BD, 2)}</td><td class="num">${fmt(l.AirDry)}</td><td class="num">${fmt(l.LL15)}</td>
  <td class="num">${fmt(l.DUL)}</td><td class="num">${fmt(l.SAT)}</td><td class="num">${fmt(l.KS, 0)}</td><td class="num">${fmt(l.KL, 2)}</td><td class="num">${fmt(l.Carbon_pct, 2)}</td>
  <td class="num">${fmt(l.pH, 1)}</td><td class="num">${fmt(l.clay, 0)}</td><td class="num">${fmt(l.sand, 0)}</td><td class="num">${fmt(l.PAW_mm, 0)}</td></tr>`).join("")}</tbody></table>`;
}

function chart(L, E) {
  if (!L.length) return "";
  const W = 400, H = 300, m = { l: 44, r: 10, t: 22, b: 10 }, maxD = Math.max(...L.map(l => l.bottom_mm));
  const xMax = Math.min(0.7, Math.ceil(10 * Math.max(...L.map(l => l.SAT)) + 1) / 10);
  const x = v => m.l + (W - m.l - m.r) * v / xMax, y = d => m.t + (H - m.t - m.b) * d / maxD;
  const step = k => L.map(l => `${x(l[k])},${y(l.top_mm)} ${x(l[k])},${y(l.bottom_mm)}`).join(" ");
  const band = (k, col) => L.map(l => { const v = E.filter(e => e.top_cm * 10 === l.top_mm || (e.top_cm * 10 >= l.top_mm && e.bottom_cm * 10 <= l.bottom_mm)).map(e => e[k]);
    if (!v.length) return ""; const a = Math.min(...v), b = Math.max(...v);
    return `<rect x="${x(a)}" y="${y(l.top_mm)}" width="${Math.max(1, x(b) - x(a))}" height="${y(l.bottom_mm) - y(l.top_mm)}" fill="${col}" opacity=".16"/>` }).join("");
  let ticks = ""; for (let v = 0; v <= xMax + 1e-9; v += 0.1) ticks += `<line class="axis" x1="${x(v)}" x2="${x(v)}" y1="${m.t}" y2="${H - m.b}"/><text x="${x(v)}" y="${m.t - 8}" text-anchor="middle">${v.toFixed(1)}</text>`;
  let dt = ""; for (let d = 0; d <= maxD; d += maxD > 1000 ? 500 : 200) dt += `<text x="${m.l - 6}" y="${y(d) + 4}" text-anchor="end">${d}</text>`;
  return `<svg viewBox="0 0 ${W} ${H}" width="100%" role="img" aria-label="Water limits by depth">${ticks}${dt}
    ${band("LL15", css("--ll"))}${band("DUL", css("--dul"))}
    <polyline points="${step("LL15")}" fill="none" stroke="${css("--ll")}" stroke-width="2"/>
    <polyline points="${step("DUL")}" fill="none" stroke="${css("--dul")}" stroke-width="2"/>
    <polyline points="${step("SAT")}" fill="none" stroke="${css("--sat")}" stroke-width="1.5" stroke-dasharray="4 3"/>
    <text x="${m.l}" y="${H - 1}" font-size="10">depth (mm) · θ (m³/m³)</text></svg>`;
}

function ptfHtml() {
  const E = S.study.results.ptf || [], ids = [...new Set(E.map(e => e.ptf))], soils = [...new Set(E.map(e => e.soil_id))];
  const paw = (sid, pid) => E.filter(e => e.soil_id === sid && e.ptf === pid).reduce((a, e) => a + e.PAW_mm, 0);
  return `<p class="hint">Plant-available water of the profile (mm) for each PTF of the ensemble. The primary PTF is in bold. The spread is the soil uncertainty to propagate.</p>
  <table><thead><tr><th>Soil</th>${ids.map(i => `<th class="num">${esc(ptfName(i))}</th>`).join("")}<th class="num">spread</th></tr></thead><tbody>
  ${soils.map(s => { const v = ids.map(i => E.some(e => e.soil_id === s && e.ptf === i) ? paw(s, i) : null), ok = v.filter(x => x != null);
    const prim = plans()[s]?.primary_used;
    return `<tr class="click" data-soil="${s}"><td>${s}</td>${v.map((x, k) => `<td class="num">${ids[k] === prim ? "<b>" : ""}${fmt(x, 0)}${ids[k] === prim ? "</b>" : ""}</td>`).join("")}
    <td class="num">${ok.length ? fmt(Math.max(...ok) - Math.min(...ok), 0) : "–"}</td></tr>` }).join("")}</tbody></table>`;
}

function checksHtml() {
  const C = S.study.results.checks || [], T = S.study.results.trace || {};
  return `<table><thead><tr><th>Soil</th><th>Status</th><th>Fixes, warnings, errors</th></tr></thead><tbody>
  ${C.map(c => `<tr class="click" data-soil="${c.soil_id}"><td>${c.soil_id}</td><td>${tagFor(c.status)}</td><td style="white-space:normal">${[...c.errors, ...c.warnings, ...c.fixes].map(esc).join("<br>") || "–"}</td></tr>`).join("")}
  </tbody></table><h2 style="margin-top:18px">Traceability of APSIM parameters</h2>
  <table><thead><tr><th>Parameter</th><th>Source</th><th>Rule</th></tr></thead><tbody>
  ${Object.entries(T).map(([k, v]) => `<tr><td>${esc(k)}</td><td><span class="tag">${esc(v.source)}</span></td><td style="white-space:normal">${esc(v.rule)}</td></tr>`).join("")}</tbody></table>`;
}

function filesHtml() {
  const f = p => `<a href="/api/studies/${S.sid}/file?path=${encodeURIComponent(p)}">${esc(p)}</a>`;
  const ks = kept(), regions = [...new Set(ks.map(k => k.region))], safe = s => s.replace(/[^A-Za-z0-9_]+/g, "_").replace(/^_|_$/g, "");
  const sims = S.study.results.simulations || [];
  return `<p><a href="/api/studies/${S.sid}/zip?what=simulations"><b>APSIM simulations, ready to run (.zip)</b></a> · <a href="/api/studies/${S.sid}/zip">Everything (.zip)</a></p>
  <table><thead><tr><th>For</th><th>Files</th></tr></thead><tbody>
  ${sims.length ? `<tr><td>Run in APSIM</td><td style="white-space:normal">${[...new Set(sims.map(x => x.file))].map(x => f(`apsimx/simulations/${x}`)).join("<br>")}<br>${[...new Set(sims.map(x => x.weather).filter(x => x !== "template"))].map(x => f(`apsimx/simulations/${x}`)).join(" · ")}<br>${f("apsimx/simulations/legend.csv")}</td></tr>` : ""}
  <tr><td>vercye_ops, option 1</td><td style="white-space:normal">${regions.map(r => f(`apsimx/${safe(r)}_template.apsimx`)).join("<br>")}<br>${f("apsimx/vercye_template_paths.yaml")}</td></tr>
  <tr><td>vercye_ops, option 2</td><td style="white-space:normal">${ks.map(k => f(`apsimx/${safe(k.region)}__${k.soil_id}_template.apsimx`)).join("<br>")}<br>${f("apsimx/soil_weights.csv")}</td></tr>
  <tr><td>APSIM GUI</td><td style="white-space:normal">${regions.map(r => f(`apsimx/${safe(r)}_all_soils.apsimx`)).join("<br>")}</td></tr>
  <tr><td>Soil nodes</td><td>${f("apsim/soils.json")} · ${f("apsim/apsim_layers.csv")}</td></tr>
  <tr><td>Traceability</td><td>${f("ptf_plans.json")} · ${f("apsim/checks.json")} · ${f("apsim/traceability.json")} · ${f("run_log.json")}</td></tr>
  <tr><td>Intermediate</td><td>${f("soils_by_region.csv")} · ${f("soil_profiles.csv")} · ${f("ptf_layers.csv")} · ${f("paw_by_ptf.csv")}</td></tr>
  </tbody></table>`;
}

function rankingHtml() {
  const R = S.meta?.ranking || [];
  return `<p class="hint">From the workbook “PTF par région APSIM SoilGrids”. Executable = computed by this tool; the others are skipped, with the reason in each soil's plan.</p>
  ${S.meta?.euptf === "ok" ? `<p class="hint">euptfv2 (Europe): R + euptf2 found, used as first choice.</p>`
    : `<p class="hint">euptfv2 (Europe, 1st choice) needs ${S.meta?.euptf === "no_r" ? "R (cloud.r-project.org) and then" : ""} the R package euptf2: run <code>python -m soilbuilder setup-r</code>, then restart. Until then Europe uses the next executable PTF.</p>`}
  <table><thead><tr><th>Region</th><th>Rank</th><th>PTF</th><th class="num">Score /24</th><th>Executable</th><th>Remark</th></tr></thead><tbody>
  ${R.map(r => `<tr><td>${esc(r.region)}</td><td>${esc(r.rank)}</td><td>${esc(r.ptf)}</td><td class="num">${r.score ?? "–"}</td>
  <td>${r.executable ? '<span class="tag ok">yes</span>' : '<span class="tag">no</span>'}</td><td style="white-space:normal">${esc(r.remark)}</td></tr>`).join("")}</tbody></table>`;
}

$("#simAuto").onclick = async ev => { ev.preventDefault();
  try { await api(`/api/studies/${S.sid}/settings`, { method: "POST", body: { sim_start: "auto", sim_end: "auto" } }); await load() } catch (e) { toast(e.message) } };
$$('input[type="date"][data-k]').forEach(el => el.max = new Date().toISOString().slice(0, 10));
$("#toDefaults").onclick = ev => { ev.preventDefault(); S.tab = "defaults"; syncTabs(); render() };
/* preset list of the sidebar (built-in + the user's presets) */
function presetList(list, cur) {
  S.meta.presets = list;
  $("#preset").innerHTML = list.map(p => `<option value="${esc(p.id)}">${esc(p.label)}</option>`).join("");
  if (cur !== undefined) $("#preset").value = cur;
}
/* preset: what it sets, in one line under the list */
function presetHint(s) {
  const p = (S.meta.presets || []).find(x => x.id === s.preset);
  const sd = Object.entries(s.sowing_dates || {}).map(([k, [a]]) => `${k} ${a}`).join(", ");
  $("#presetHint").textContent = !p || p.id === "none" || p.id === "auto" ? "" :
    (p.crop ? `Crop: ${p.crop}. ` : "") + `Cultivar ${s.cultivar}, ${s.population} plants/m²; N ` + [[s.n_at_sowing, "at sowing"],
      [s.n_tillering, `on ${s.tillering_date} (tillering)`], [s.n_z31, "at Z31"], [s.n_z39, "at Z39"],
      [s.n_z40, "at Z40"]].filter(([v]) => +v > 0).map(([v, w]) => `${v} ${w}`).join(", ") + " kg/ha" +
    (sd ? `; sowing dates ${sd}` : "") + `; crop LL ${s.crop_ll === "depth" ? "rising with depth" : "= LL15"}` +
    (s.indicators_report ? "; Indicators report (fAPAR, NDVI, ET, PAW, GDD)" : "") + ".";
}

/* ---------------------------------------------------------------- Methods: every choice, why, source, reliability */
S.mOpen = new Set(); S.mQuery = "";
const showVal = v => v === null || v === undefined || v === "" ? "–" : typeof v === "object" ? JSON.stringify(v) : String(v);
async function methodsTab(out) {
  let M;
  try { M = await api(`/api/methods?sid=${encodeURIComponent(S.sid)}`) } catch (e) { out.innerHTML = `<p class="empty">${esc(e.message)}</p>`; return }
  if (S.tab !== "methods") return;
  const card = e => {
    const vals = Object.entries(e.values || {});
    const src = e.source.map(s => `<a href="${esc(s.url)}" target="_blank" rel="noopener">${esc(s.label)}</a>`).join(" · ");
    const hay = [e.title, e.used, e.why, e.reliability, e.group, ...e.settings].join(" ").toLowerCase();
    return `<details class="mcard" id="m-${esc(e.id)}" data-mid="${esc(e.id)}" data-hay="${esc(hay)}" ${S.mOpen.has(e.id) ? "open" : ""}>
      <summary><span class="mtitle">${esc(e.title)}</span><span class="mused">${esc(e.used)}</span></summary>
      <dl class="mkv"><dt>What is used</dt><dd>${esc(e.used)}</dd>
        <dt>Why</dt><dd>${esc(e.why)}</dd>
        <dt>Reliability</dt><dd>${esc(e.reliability)}</dd>
        ${src ? `<dt>Sources</dt><dd>${src}</dd>` : ""}
        ${vals.length ? `<dt>In this study</dt><dd class="mvals">${vals.map(([k, v]) => `<code title="setting, editable in the Defaults tab">${esc(k)} = ${esc(showVal(v))}</code>`).join(" ")}</dd>` : ""}
      </dl></details>`;
  };
  out.innerHTML = `<div class="mtop"><input id="mSearch" type="search" placeholder="Search the methods (e.g. weather, LAI, DUL)" value="${esc(S.mQuery)}">
      <a href="#" id="mAll">expand all</a> · <a href="#" id="mNone">collapse all</a></div>
    <p class="hint">Every choice the tool makes, why it was made, where the data come from and how far to trust them. The values are those of this study; change them in <a href="#" data-tab="defaults">Defaults</a>.</p>
    ${M.groups.map(g => { const E = M.entries.filter(e => e.group === g); return E.length ? `<div class="mgroup"><h3>${esc(g)}</h3>${E.map(card).join("")}</div>` : "" }).join("")}
    <p class="empty hidden" id="mNo">No method matches.</p>`;
  const filter = () => { const q = S.mQuery.trim().toLowerCase(); let n = 0;
    $$(".mcard", out).forEach(c => { const on = !q || c.dataset.hay.includes(q); c.classList.toggle("hidden", !on); n += on });
    $$(".mgroup", out).forEach(g => g.classList.toggle("hidden", !$$(".mcard:not(.hidden)", g).length));
    $("#mNo").classList.toggle("hidden", n > 0) };
  $("#mSearch").oninput = e => { S.mQuery = e.target.value; filter() };
  $$(".mcard", out).forEach(c => c.addEventListener("toggle", () => c.open ? S.mOpen.add(c.dataset.mid) : S.mOpen.delete(c.dataset.mid)));
  const all = on => e => { e.preventDefault(); $$(".mcard:not(.hidden)", out).forEach(c => c.open = on) };
  $("#mAll").onclick = all(true); $("#mNone").onclick = all(false);
  filter();
  if (S.mFocus) { const c = $(`#m-${CSS.escape(S.mFocus)}`, out); S.mFocus = null;
    if (c) { c.open = true; c.classList.add("flash"); out.scrollTop += c.getBoundingClientRect().top - out.getBoundingClientRect().top - 8; setTimeout(() => c.classList.remove("flash"), 1600) } }
}
// "?" links next to a step, a layer or a hint: open the Methods tab on that choice
function openMethod(id) {
  if (id === "mask") id = (S.study?.settings?.country || "").toUpperCase() === "FR" ? "mask_fr" : "mask_world";
  S.mFocus = id; S.mQuery = ""; S.tab = "methods"; syncTabs(); render();
}
document.addEventListener("click", e => {
  const w = e.target.closest("[data-why]"); if (w) { e.preventDefault(); e.stopPropagation(); return openMethod(w.dataset.why) }
  const t = e.target.closest("#out [data-tab]"); if (t) { e.preventDefault(); S.tab = t.dataset.tab; syncTabs(); render() }
}, true);   // capture: the map controls stop clicks from bubbling

/* ---------------------------------------------------------------- start */
(async () => {
  S.meta = await api("/api/meta");
  presetList(S.meta.presets || []);
  route();
})();
