// Selangor Road & Critical Infrastructure Flood Exposure Overlay
// Highlights affected major highway corridors (green clear -> lime -> yellow -> orange -> red core)
// plus nearby/exposed hospitals, Bomba fire stations, and PPS relief schools/halls from OpenStreetMap.
(() => {
  if (document.getElementById('selangor-road-impact-btn')) return;

  const RI_SRC_ID = 'selangor-road-impact-src';
  const RI_CORR_GLOW_ID = 'selangor-road-impact-corr-glow';
  const RI_CORR_LINE_ID = 'selangor-road-impact-corr-line';
  const RI_GLOW_ID = 'selangor-road-impact-glow';
  const RI_LINE_ID = 'selangor-road-impact-line';
  const RI_FAC_ID = 'selangor-road-impact-fac';
  const RI_FAC_LBL_ID = 'selangor-road-impact-fac-lbl';
  const RI_BASE_SRC_ID = 'selangor-infra-base-src';
  const RI_BASE_LAYER_ID = 'selangor-infra-base-layer';

  const style = document.createElement('style');
  style.id = 'selangor-road-impact-style';
  style.textContent = `
    #selangor-road-impact-btn {
      display: inline-flex;
      align-items: center;
      gap: 6px;
      border-radius: .45rem;
      padding: .36rem .68rem;
      cursor: pointer;
      font: 12px/1.45 system-ui, -apple-system, sans-serif;
      font-weight: 500;
      white-space: nowrap;
      border: 1px solid #0891b2;
      background: #0b2530;
      color: #cffafe;
      transition: background 140ms ease, border-color 140ms ease, box-shadow 140ms ease;
    }
    #selangor-road-impact-btn:hover { background: #103747; border-color: #22d3ee; }
    #selangor-road-impact-btn[aria-pressed="true"] {
      background: #0e7490;
      border-color: #67e8f9;
      color: #ffffff;
      box-shadow: 0 0 14px rgba(34, 211, 238, 0.45);
    }
    #selangor-road-impact-card[hidden],
    #selangor-road-impact-popup[hidden] { display: none !important; }
    #selangor-road-impact-card {
      position: fixed;
      left: 14px;
      bottom: max(5.4rem, calc(env(safe-area-inset-bottom) + 5.4rem));
      z-index: 997;
      width: min(24rem, calc(100vw - 28px));
      padding: 10px 12px;
      border-radius: 12px;
      border: 1px solid rgba(34, 211, 238, 0.42);
      background: rgba(11, 19, 32, 0.95);
      backdrop-filter: blur(10px);
      -webkit-backdrop-filter: blur(10px);
      box-shadow: 0 14px 36px rgba(0, 0, 0, 0.58);
      color: #e2e8f0;
      font: 11.5px/1.4 system-ui, -apple-system, sans-serif;
      display: flex;
      flex-direction: column;
      gap: 7px;
    }
    .ri-head {
      display: flex;
      align-items: flex-start;
      justify-content: space-between;
      gap: 8px;
      cursor: grab;
      user-select: none;
      -webkit-user-select: none;
      touch-action: none;
    }
    .ri-head:active { cursor: grabbing; }
    .ri-title { display: flex; flex-direction: column; gap: 1px; }
    .ri-title strong { font-size: 12.5px; color: #f8fafc; }
    .ri-sub { font-size: 9.8px; color: #94a3b8; }
    .ri-head-btns { display: flex; gap: 4px; }
    .ri-head-btns button {
      border: 1px solid #334155;
      border-radius: 5px;
      background: #1e293b;
      color: #cbd5e1;
      padding: 2px 7px;
      font: 10.5px/1.3 system-ui, sans-serif;
      cursor: pointer;
    }
    .ri-head-btns button:hover { border-color: #22d3ee; color: #ffffff; }
    .ri-modes {
      display: grid;
      grid-template-columns: repeat(3, 1fr);
      gap: 4px;
      background: rgba(15, 23, 42, 0.85);
      padding: 3px;
      border-radius: 8px;
      border: 1px solid #26384f;
    }
    .ri-modes button {
      border: 1px solid transparent;
      border-radius: 6px;
      background: transparent;
      color: #94a3b8;
      padding: 4px 5px;
      font: 10.5px/1.25 system-ui, sans-serif;
      font-weight: 600;
      cursor: pointer;
      white-space: nowrap;
    }
    .ri-modes button[aria-pressed="true"] {
      background: #0e7490;
      border-color: #67e8f9;
      color: #ffffff;
    }
    .ri-stats {
      display: grid;
      grid-template-columns: repeat(3, 1fr);
      gap: 6px;
    }
    .ri-stat {
      padding: 6px 7px;
      border-radius: 8px;
      background: rgba(30, 41, 59, 0.72);
      border: 1px solid #334155;
      display: flex;
      flex-direction: column;
      gap: 1px;
    }
    .ri-stat strong { font-size: 13px; color: #f8fafc; line-height: 1.2; }
    .ri-stat span { font-size: 9.2px; color: #94a3b8; line-height: 1.2; }
    .ri-stat.danger strong { color: #f87171; }
    .ri-stat.warn strong { color: #facc15; }
    .ri-list {
      display: flex;
      flex-direction: column;
      gap: 4px;
      max-height: 195px;
      overflow-y: auto;
    }
    .ri-item {
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 6px;
      padding: 4px 7px;
      border-radius: 6px;
      background: rgba(15, 23, 42, 0.76);
      border: 1px solid #233349;
      cursor: pointer;
      font-size: 10.5px;
    }
    .ri-item:hover { border-color: #22d3ee; background: rgba(14, 116, 144, 0.22); }
    .ri-item-name { font-weight: 600; color: #f1f5f9; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
    .ri-item-sub { font-size: 9.3px; color: #94a3b8; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
    .ri-pill {
      flex-shrink: 0;
      padding: 2px 6px;
      border-radius: 5px;
      font-size: 9.5px;
      font-weight: 700;
      white-space: nowrap;
    }
    .ri-pill-red { background: rgba(239, 68, 68, 0.22); border: 1px solid rgba(248, 113, 113, 0.55); color: #fca5a5; }
    .ri-pill-orange { background: rgba(249, 115, 22, 0.22); border: 1px solid rgba(251, 146, 60, 0.55); color: #fdba74; }
    .ri-pill-yellow { background: rgba(234, 179, 8, 0.22); border: 1px solid rgba(250, 204, 21, 0.55); color: #fde047; }
    .ri-legend {
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 6px;
      font-size: 9.5px;
      color: #cbd5e1;
      flex-wrap: wrap;
    }
    .ri-leg-item { display: inline-flex; align-items: center; gap: 4px; }
    .ri-dot { width: 8px; height: 8px; border-radius: 999px; display: inline-block; }
    .ri-foot {
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 8px;
      font-size: 10px;
      color: #cbd5e1;
    }
    .ri-chk { display: inline-flex; align-items: center; gap: 4px; cursor: pointer; user-select: none; }
    .ri-chk input { accent-color: #22d3ee; margin: 0; cursor: pointer; }
    .ri-note { font-size: 9.2px; color: #64748b; line-height: 1.3; }
    #selangor-road-impact-popup {
      position: fixed;
      z-index: 1045;
      max-width: 285px;
      padding: 8px 10px;
      border-radius: 9px;
      border: 1px solid rgba(34, 211, 238, 0.55);
      background: rgba(11, 19, 32, 0.96);
      backdrop-filter: blur(8px);
      color: #e2e8f0;
      font: 11px/1.45 system-ui, sans-serif;
      box-shadow: 0 10px 28px rgba(0, 0, 0, 0.62);
    }
    .rip-head { display: flex; justify-content: space-between; align-items: flex-start; gap: 8px; margin-bottom: 3px; }
    .rip-close { border: none; background: transparent; color: #94a3b8; font-size: 14px; line-height: 1; cursor: pointer; padding: 0 2px; }
    .rip-close:hover { color: #ffffff; }
  `;
  (document.head || document.documentElement).appendChild(style);

  const riBtn = document.createElement('button');
  riBtn.id = 'selangor-road-impact-btn';
  riBtn.type = 'button';
  riBtn.setAttribute('aria-pressed', 'false');
  riBtn.title = 'Highlight Selangor highways, hospitals, Bomba & PPS shelters intersecting active flood/runoff zones';
  riBtn.innerHTML = '<span>Road Exposure</span>';

  function mountButton() {
    const dock = document.getElementById('selangor-rain-tools-dock');
    if (dock) {
      if (!dock.contains(riBtn)) dock.appendChild(riBtn);
      return true;
    }
    return false;
  }
  if (!mountButton()) {
    let tries = 0;
    const t = setInterval(() => {
      tries += 1;
      if (mountButton() || tries >= 25) {
        clearInterval(t);
        if (!document.body.contains(riBtn)) {
          const fallback = document.createElement('div');
          fallback.id = 'selangor-rain-tools-dock';
          fallback.style.cssText = 'position:fixed;left:8.8rem;bottom:max(2.25rem,env(safe-area-inset-bottom));z-index:998;display:flex;gap:7px;';
          fallback.appendChild(riBtn);
          (document.body || document.documentElement).appendChild(fallback);
        }
      }
    }, 250);
  }

  const card = document.createElement('div');
  card.id = 'selangor-road-impact-card';
  card.hidden = true;
  card.innerHTML = `
    <div class="ri-head" title="Drag to move Road & Facility Exposure panel">
      <div class="ri-title">
        <strong><span style="color:#64748b;margin-right:4px;">⋮⋮</span>Road &amp; Facility Exposure</strong>
        <span class="ri-sub" data-ri-source-lbl>Selangor OSM highways · hospitals · Bomba · PPS</span>
      </div>
      <div class="ri-head-btns">
        <button type="button" data-ri-refresh title="Re-evaluate exposure now">↻</button>
        <button type="button" data-ri-close>Close</button>
      </div>
    </div>
    <div class="ri-modes" role="group" aria-label="Flood layer source">
      <button type="button" data-ri-mode="simulate" aria-pressed="false">Simulate Rain</button>
      <button type="button" data-ri-mode="live" aria-pressed="true">Live Runoff</button>
      <button type="button" data-ri-mode="forecast" aria-pressed="false">Flood Forecast</button>
    </div>
    <div class="ri-stats">
      <div class="ri-stat warn"><strong data-ri-km>0.0 km</strong><span>Roads in Zone</span></div>
      <div class="ri-stat danger"><strong data-ri-high>0.0 km</strong><span>High-Risk Core</span></div>
      <div class="ri-stat"><strong data-ri-fac>0 · 0</strong><span>Hosp/Bomba · PPS</span></div>
    </div>
    <div class="ri-list" data-ri-list></div>
    <div class="ri-legend">
      <span class="ri-leg-item"><span class="ri-dot" style="background:#22c55e;"></span>Clear Hwy</span>
      <span class="ri-leg-item"><span class="ri-dot" style="background:#facc15;"></span>Low</span>
      <span class="ri-leg-item"><span class="ri-dot" style="background:#f97316;"></span>Moderate</span>
      <span class="ri-leg-item"><span class="ri-dot" style="background:#ef4444;"></span>High Core</span>
    </div>
    <div class="ri-foot">
      <label class="ri-chk" title="Show all 117 Selangor hospitals & 66 Bomba stations even on dry days">
        <input type="checkbox" data-ri-base-chk>
        <span>Show all Hospitals &amp; Bomba</span>
      </label>
      <span data-ri-bridges style="color:#67e8f9;font-size:9.5px;"></span>
    </div>
    <div class="ri-note">Spatial terrain exposure (30m DEM + OSM). Shows affected stretches &amp; nearby facilities — not official road closures.</div>
  `;

  const popup = document.createElement('div');
  popup.id = 'selangor-road-impact-popup';
  popup.hidden = true;
  (document.body || document.documentElement).append(card, popup);

  const srcLblEl = card.querySelector('[data-ri-source-lbl]');
  const kmEl = card.querySelector('[data-ri-km]');
  const highEl = card.querySelector('[data-ri-high]');
  const facEl = card.querySelector('[data-ri-fac]');
  const listEl = card.querySelector('[data-ri-list]');
  const bridgesEl = card.querySelector('[data-ri-bridges]');
  const baseChk = card.querySelector('[data-ri-base-chk]');
  const modeBtns = Array.from(card.querySelectorAll('[data-ri-mode]'));
  const refreshBtn = card.querySelector('[data-ri-refresh]');
  const closeBtn = card.querySelector('[data-ri-close]');

  let enabled = false;
  let activeMode = 'live';
  let showBaseFacilities = false;
  let baseFacGeoJson = null;
  let lastGeoJson = null;
  let mapBound = null;
  let customPos = null;
  const POS_KEY = 'selangor_road_impact_card_pos_v1';

  function getMap() {
    return window.__selangorDashboardViz?.getMap?.() || null;
  }

  function clearLayers() {
    popup.hidden = true;
    const map = getMap();
    if (!map) return;
    try {
      for (const lid of [RI_FAC_LBL_ID, RI_FAC_ID, RI_LINE_ID, RI_GLOW_ID, RI_CORR_LINE_ID, RI_CORR_GLOW_ID]) {
        if (map.getLayer?.(lid)) map.removeLayer(lid);
      }
      if (map.getSource?.(RI_SRC_ID)) map.removeSource(RI_SRC_ID);
    } catch {}
  }

  function clearBaseLayer() {
    const map = getMap();
    if (!map) return;
    try {
      if (map.getLayer?.(RI_BASE_LAYER_ID)) map.removeLayer(RI_BASE_LAYER_ID);
      if (map.getSource?.(RI_BASE_SRC_ID)) map.removeSource(RI_BASE_SRC_ID);
    } catch {}
  }

  function showPopup(ev, props) {
    const kind = props.kind;
    if (kind === 'road') {
      const col = props.color || '#facc15';
      popup.style.borderColor = col;
      popup.innerHTML =
        `<div class="rip-head"><strong style="color:${col};">${props.name}</strong>` +
        `<button type="button" class="rip-close" aria-label="Close">×</button></div>` +
        `<div style="font-weight:700;color:${col};">${props.status_text || `${props.tier} Exposure`}</div>` +
        `<div style="color:#cbd5e1;">~${props.length_km} km stretch in runoff zone (${props.highway} · ${props.district})</div>` +
        `<div style="color:#94a3b8;font-size:9.8px;margin-top:3px;">30m DEM terrain overlap only — watch for pooling; not an official road closure.</div>`;
    } else if (kind === 'corridor') {
      const col = props.color || '#22c55e';
      const zLbl = props.zone === 'Near' ? 'Near Flood Zone'
        : (props.zone === 'Approach' ? 'Approaching Affected Area'
          : (props.zone === 'Transition' ? 'Highway Corridor Ahead' : 'Clear Highway Section'));
      popup.style.borderColor = col;
      popup.innerHTML =
        `<div class="rip-head"><strong style="color:${col};">${props.name}</strong>` +
        `<button type="button" class="rip-close" aria-label="Close">×</button></div>` +
        `<div style="font-weight:700;color:${col};">${zLbl}</div>` +
        `<div style="color:#cbd5e1;">~${props.dist_km} km from affected stretch (${props.district})</div>` +
        `<div style="color:#94a3b8;font-size:9.8px;margin-top:3px;">Green → yellow → orange → red shows the affected highway corridor.</div>`;
    } else {
      const fLabel = props.ftype === 'hospital' ? 'Hospital' : (props.ftype === 'bomba' ? 'Bomba / Fire Rescue' : 'PPS Relief School / Hall');
      const col = props.color || '#38bdf8';
      popup.style.borderColor = col;
      popup.innerHTML =
        `<div class="rip-head"><strong>${props.name}</strong>` +
        `<button type="button" class="rip-close" aria-label="Close">×</button></div>` +
        `<div style="color:${col};font-weight:700;">${fLabel}${props.status ? ` · ${props.status}` : ''}</div>` +
        `<div style="color:#cbd5e1;">${props.district}${props.detail ? ` · ${props.detail}` : ''}</div>`;
    }
    popup.hidden = false;
    popup.querySelector('.rip-close')?.addEventListener('click', () => { popup.hidden = true; });
    const pt = ev.originalEvent || {};
    const cx = pt.clientX ?? window.innerWidth * 0.5;
    const cy = pt.clientY ?? window.innerHeight * 0.45;
    popup.style.left = `${Math.max(12, Math.min(window.innerWidth - 300, cx + 12))}px`;
    popup.style.top = `${Math.max(12, Math.min(window.innerHeight - 170, cy - 20))}px`;
  }

  function bindMapEvents(map) {
    if (mapBound === map) return;
    mapBound = map;
    const clickLayers = [RI_FAC_ID, RI_LINE_ID, RI_CORR_LINE_ID, RI_BASE_LAYER_ID];
    for (const lid of clickLayers) {
      map.on('click', lid, (ev) => {
        if (lid === RI_CORR_LINE_ID) {
          const topHits = map.queryRenderedFeatures?.(ev.point, { layers: [RI_FAC_ID, RI_LINE_ID].filter((x) => map.getLayer?.(x)) }) || [];
          if (topHits.length) return;
        }
        const f = ev.features?.[0];
        if (f?.properties) showPopup(ev, f.properties);
      });
      map.on('mouseenter', lid, () => { if (map.getCanvas?.()) map.getCanvas().style.cursor = 'pointer'; });
      map.on('mouseleave', lid, () => { if (map.getCanvas?.()) map.getCanvas().style.cursor = ''; });
    }
    map.on('styledata', () => {
      if (enabled && lastGeoJson && !map.getSource(RI_SRC_ID)) drawOverlay(lastGeoJson);
      if (enabled && showBaseFacilities && baseFacGeoJson && !map.getSource(RI_BASE_SRC_ID)) drawBaseFacilities(baseFacGeoJson);
    });
  }

  function isStyleReady(map) {
    if (!map) return false;
    if (map.isStyleLoaded?.()) return true;
    try {
      const st = map.getStyle?.();
      return Boolean(st && Array.isArray(st.layers) && st.layers.length > 0);
    } catch {
      return false;
    }
  }

  function drawBaseFacilities(fc) {
    const map = getMap();
    if (!map || !fc) return;
    baseFacGeoJson = fc;
    if (!isStyleReady(map)) {
      setTimeout(() => { if (showBaseFacilities && baseFacGeoJson) drawBaseFacilities(baseFacGeoJson); }, 250);
      return;
    }
    try {
      if (map.getSource?.(RI_BASE_SRC_ID)) {
        map.getSource(RI_BASE_SRC_ID).setData(fc);
      } else {
        map.addSource(RI_BASE_SRC_ID, { type: 'geojson', data: fc });
      }
    } catch {
      setTimeout(() => { if (showBaseFacilities && baseFacGeoJson) drawBaseFacilities(baseFacGeoJson); }, 250);
      return;
    }
    if (!map.getLayer(RI_BASE_LAYER_ID)) {
      map.addLayer({
        id: RI_BASE_LAYER_ID,
        type: 'circle',
        source: RI_BASE_SRC_ID,
        paint: {
          'circle-radius': 4.5,
          'circle-color': ['match', ['get', 'ftype'], 'hospital', '#ef4444', 'bomba', '#f97316', '#38bdf8'],
          'circle-opacity': 0.85,
          'circle-stroke-color': '#ffffff',
          'circle-stroke-width': 1.3,
        },
      });
    }
    bindMapEvents(map);
  }

  function drawOverlay(fc) {
    const map = getMap();
    if (!map || !fc) return;
    lastGeoJson = fc;
    if (!isStyleReady(map)) {
      setTimeout(() => { if (enabled && lastGeoJson) drawOverlay(lastGeoJson); }, 250);
      return;
    }
    try {
      if (map.getSource?.(RI_SRC_ID)) {
        map.getSource(RI_SRC_ID).setData(fc);
      } else {
        map.addSource(RI_SRC_ID, { type: 'geojson', data: fc });
      }
    } catch {
      setTimeout(() => { if (enabled && lastGeoJson) drawOverlay(lastGeoJson); }, 250);
      return;
    }

    if (!map.getLayer(RI_CORR_GLOW_ID)) {
      map.addLayer({
        id: RI_CORR_GLOW_ID,
        type: 'line',
        source: RI_SRC_ID,
        filter: ['==', ['get', 'kind'], 'corridor'],
        layout: { 'line-join': 'round', 'line-cap': 'round' },
        paint: {
          'line-color': ['coalesce', ['get', 'color'], '#22c55e'],
          'line-width': ['interpolate', ['linear'], ['coalesce', ['get', 'zone_rank'], 0], 0, 5.5, 3, 8.0],
          'line-opacity': ['interpolate', ['linear'], ['coalesce', ['get', 'zone_rank'], 0], 0, 0.22, 3, 0.36],
          'line-blur': 2.5,
        },
      });
    }
    if (!map.getLayer(RI_CORR_LINE_ID)) {
      map.addLayer({
        id: RI_CORR_LINE_ID,
        type: 'line',
        source: RI_SRC_ID,
        filter: ['==', ['get', 'kind'], 'corridor'],
        layout: { 'line-join': 'round', 'line-cap': 'round' },
        paint: {
          'line-color': ['coalesce', ['get', 'color'], '#22c55e'],
          'line-width': ['interpolate', ['linear'], ['coalesce', ['get', 'zone_rank'], 0], 0, 2.3, 2, 3.0, 3, 3.5],
          'line-opacity': ['interpolate', ['linear'], ['coalesce', ['get', 'zone_rank'], 0], 0, 0.72, 2, 0.88, 3, 0.94],
        },
      });
    }
    if (!map.getLayer(RI_GLOW_ID)) {
      map.addLayer({
        id: RI_GLOW_ID,
        type: 'line',
        source: RI_SRC_ID,
        filter: ['==', ['get', 'kind'], 'road'],
        layout: { 'line-join': 'round', 'line-cap': 'round' },
        paint: {
          'line-color': ['coalesce', ['get', 'color'], '#facc15'],
          'line-width': ['match', ['get', 'tier'], 'High', 9.5, 'Moderate', 7.5, 6.0],
          'line-opacity': 0.34,
          'line-blur': 3,
        },
      });
    }
    if (!map.getLayer(RI_LINE_ID)) {
      map.addLayer({
        id: RI_LINE_ID,
        type: 'line',
        source: RI_SRC_ID,
        filter: ['==', ['get', 'kind'], 'road'],
        layout: { 'line-join': 'round', 'line-cap': 'round' },
        paint: {
          'line-color': ['coalesce', ['get', 'color'], '#facc15'],
          'line-width': ['match', ['get', 'tier'], 'High', 4.0, 'Moderate', 3.2, 2.6],
          'line-opacity': 0.96,
        },
      });
    }
    if (!map.getLayer(RI_FAC_ID)) {
      map.addLayer({
        id: RI_FAC_ID,
        type: 'circle',
        source: RI_SRC_ID,
        filter: ['==', ['get', 'kind'], 'facility'],
        paint: {
          'circle-radius': ['match', ['get', 'ftype'], 'hospital', 8.5, 'bomba', 7.5, 6.0],
          'circle-color': ['coalesce', ['get', 'color'], '#ef4444'],
          'circle-stroke-color': '#ffffff',
          'circle-stroke-width': 2.0,
        },
      });
    }
    if (!map.getLayer(RI_FAC_LBL_ID)) {
      map.addLayer({
        id: RI_FAC_LBL_ID,
        type: 'symbol',
        source: RI_SRC_ID,
        filter: ['==', ['get', 'kind'], 'facility'],
        layout: {
          'text-field': ['get', 'badge'],
          'text-size': 10,
          'text-font': ['Open Sans Bold', 'Arial Unicode MS Bold'],
          'text-allow-overlap': true,
        },
        paint: { 'text-color': '#ffffff' },
      });
    }
    bindMapEvents(map);
  }

  function detectPreferredMode() {
    const simSt = window.__selangorRainSim?.getState?.();
    if (simSt && (simSt.spotCount || 0) > 0) return 'simulate';
    const lrSt = window.__selangorLiveRunoff?.getState?.();
    if (lrSt && lrSt.enabled) return 'live';
    const ffSt = window.__selangorDashboardViz?.getFloodForecastState?.();
    if (ffSt && ffSt.visible) return 'forecast';
    return activeMode || 'live';
  }

  function buildApiUrl(mode) {
    if (mode === 'simulate') {
      const simSt = window.__selangorRainSim?.getState?.() || {};
      const spots = (simSt.spots || []).map((s) => `${s.lon.toFixed(5)},${s.lat.toFixed(5)},${s.rain}`).join(';');
      return `/full/api/road-impact?mode=simulate&spots=${encodeURIComponent(spots)}&wetness=${encodeURIComponent(simSt.wetness || 'live')}&horizon=${encodeURIComponent(simSt.horizon ?? 3)}`;
    }
    if (mode === 'forecast') {
      const ffSt = window.__selangorDashboardViz?.getFloodForecastState?.() || {};
      return `/full/api/road-impact?mode=forecast&horizon=${encodeURIComponent(ffSt.horizon ?? 3)}`;
    }
    const lrSt = window.__selangorLiveRunoff?.getState?.() || {};
    return `/full/api/road-impact?mode=live&metric=${encodeURIComponent(lrSt.metric || '1h')}&min_mm=${encodeURIComponent(lrSt.minMm ?? 11)}`;
  }

  function syncModeButtons() {
    modeBtns.forEach((b) => b.setAttribute('aria-pressed', String(b.dataset.riMode === activeMode)));
  }

  async function refreshImpact() {
    if (!enabled) return;
    syncModeButtons();
    listEl.innerHTML = '<div style="color:#94a3b8;font-size:10.5px;padding:4px 2px;">Checking Selangor roads &amp; facilities in flood zone…</div>';
    try {
      const res = await fetch(buildApiUrl(activeMode), { cache: 'no-store' });
      if (!res.ok) throw new Error('HTTP ' + res.status);
      const data = await res.json();
      if (!data?.ready) {
        listEl.innerHTML = `<div style="color:#fca5a5;font-size:10.5px;">${data?.error || 'Road exposure unavailable.'}</div>`;
        return;
      }
      const s = data.summary || {};
      srcLblEl.textContent = data.source_label || 'Selangor OSM highways · hospitals · Bomba · PPS';
      kmEl.textContent = `${Number(s.exposed_km || 0).toFixed(1)} km`;
      highEl.textContent = `${Number(s.high_km || 0).toFixed(1)} km`;
      facEl.textContent = `${(s.hospitals_exposed || 0) + (s.bomba_exposed || 0)} · ${s.shelters_exposed || 0}`;
      bridgesEl.textContent = s.elevated_bridges_clear > 0 ? `${s.elevated_bridges_clear} elevated bridge(s) skipped` : '';

      drawOverlay(data.geojson);

      listEl.innerHTML = '';
      const roads = data.affected_roads || [];
      const facs = data.affected_facilities || [];
      if (!roads.length && !facs.length) {
        const hint = activeMode === 'simulate'
          ? 'Open <strong>Simulate Rain</strong> and drop a rain spot on the map to highlight affected Selangor highways &amp; facilities!'
          : (activeMode === 'live'
            ? 'No Selangor highways fall inside active live runoff zones right now. Try <strong>Simulate Rain</strong> to preview a storm!'
            : 'No highways fall inside the current 1–6h Flood Forecast zones.');
        listEl.innerHTML = `<div style="padding:6px 8px;border-radius:7px;background:rgba(30,41,59,0.65);border:1px solid #334155;font-size:10.5px;color:#cbd5e1;">${hint}</div>`;
        return;
      }

      const map = getMap();
      for (const r of roads.slice(0, 10)) {
        const row = document.createElement('div');
        row.className = 'ri-item';
        const pillCls = r.tier === 'High' ? 'ri-pill-red' : (r.tier === 'Moderate' ? 'ri-pill-orange' : 'ri-pill-yellow');
        row.innerHTML =
          `<div style="min-width:0;"><div class="ri-item-name">${r.name}</div><div class="ri-item-sub">${r.district} · ${r.exposed_km} km in zone (${r.highway})</div></div>` +
          `<span class="ri-pill ${pillCls}">${r.tier} Zone</span>`;
        row.addEventListener('click', () => {
          map?.easeTo?.({ center: [r.lon, r.lat], zoom: Math.max(map.getZoom(), 12.6), duration: 650 });
        });
        listEl.appendChild(row);
      }
      for (const f of facs.slice(0, 8)) {
        const row = document.createElement('div');
        row.className = 'ri-item';
        const icon = f.type === 'hospital' ? '🏥' : (f.type === 'bomba' ? '🚒' : '🏫');
        const pillCls = f.status_rank >= 2 ? 'ri-pill-red' : 'ri-pill-yellow';
        row.innerHTML =
          `<div style="min-width:0;"><div class="ri-item-name">${icon} ${f.name}</div><div class="ri-item-sub">${f.district} · ${f.detail}</div></div>` +
          `<span class="ri-pill ${pillCls}">${f.status}</span>`;
        row.addEventListener('click', () => {
          map?.easeTo?.({ center: [f.lon, f.lat], zoom: Math.max(map.getZoom(), 13.0), duration: 650 });
        });
        listEl.appendChild(row);
      }
    } catch {
      listEl.innerHTML = '<div style="color:#fca5a5;font-size:10.5px;">Could not load Road Exposure — please refresh or check local server.</div>';
    }
  }

  async function toggleBaseFacilities(on) {
    showBaseFacilities = Boolean(on);
    if (!showBaseFacilities) {
      clearBaseLayer();
      return;
    }
    if (baseFacGeoJson) {
      drawBaseFacilities(baseFacGeoJson);
      return;
    }
    try {
      const res = await fetch('/full/api/road-impact?mode=facilities', { cache: 'no-store' });
      const data = await res.json();
      if (data?.geojson) drawBaseFacilities(data.geojson);
    } catch {}
  }

  function applyPos(pos) {
    if (!pos) return;
    const r = card.getBoundingClientRect();
    const left = Math.round(Math.max(8, Math.min(window.innerWidth - (r.width || 355) - 8, pos.left)));
    const top = Math.round(Math.max(8, Math.min(window.innerHeight - (r.height || 300) - 8, pos.top)));
    customPos = { left, top };
    card.style.left = `${left}px`;
    card.style.top = `${top}px`;
    card.style.bottom = 'auto';
  }
  try {
    const saved = JSON.parse(localStorage.getItem(POS_KEY) || 'null');
    if (saved && Number.isFinite(saved.left) && Number.isFinite(saved.top)) customPos = saved;
  } catch {}

  const headEl = card.querySelector('.ri-head');
  if (headEl) {
    let dragging = false, offX = 0, offY = 0;
    headEl.addEventListener('pointerdown', (ev) => {
      if (ev.button !== 0 || ev.target.closest('button')) return;
      const r = card.getBoundingClientRect();
      dragging = true;
      offX = ev.clientX - r.left;
      offY = ev.clientY - r.top;
      headEl.setPointerCapture?.(ev.pointerId);
      ev.preventDefault();
    });
    headEl.addEventListener('pointermove', (ev) => {
      if (!dragging) return;
      applyPos({ left: ev.clientX - offX, top: ev.clientY - offY });
    });
    const endDrag = (ev) => {
      if (!dragging) return;
      dragging = false;
      try { headEl.releasePointerCapture?.(ev.pointerId); } catch {}
      if (customPos) { try { localStorage.setItem(POS_KEY, JSON.stringify(customPos)); } catch {} }
    };
    headEl.addEventListener('pointerup', endDrag);
    headEl.addEventListener('pointercancel', endDrag);
  }

  function setEnabled(next) {
    enabled = Boolean(next);
    riBtn.setAttribute('aria-pressed', String(enabled));
    card.hidden = !enabled;
    if (!enabled) {
      clearLayers();
      clearBaseLayer();
      return;
    }
    activeMode = detectPreferredMode();
    if (customPos) applyPos(customPos);
    void refreshImpact();
    if (showBaseFacilities) void toggleBaseFacilities(true);
  }

  riBtn.addEventListener('click', () => setEnabled(!enabled));
  closeBtn.addEventListener('click', () => setEnabled(false));
  refreshBtn.addEventListener('click', () => void refreshImpact());
  baseChk.addEventListener('change', () => void toggleBaseFacilities(baseChk.checked));
  modeBtns.forEach((b) => {
    b.addEventListener('click', () => {
      activeMode = b.dataset.riMode;
      void refreshImpact();
    });
  });

  window.addEventListener('selangor:rain-sim-updated', () => {
    if (!enabled) return;
    const simSt = window.__selangorRainSim?.getState?.();
    if ((simSt?.spotCount || 0) > 0) activeMode = 'simulate';
    if (activeMode === 'simulate') void refreshImpact();
  });
  window.addEventListener('selangor:live-runoff-updated', () => {
    if (enabled && activeMode === 'live') void refreshImpact();
  });
  window.addEventListener('selangor:flood-forecast-state', () => {
    if (enabled && activeMode === 'forecast') void refreshImpact();
  });
})();
