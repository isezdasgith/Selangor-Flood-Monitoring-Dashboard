// Toggleable Selangor Flood-Prone Hotspots layer (HAND + TWI from 30m Copernicus DEM + PostGIS JPS/News History)
// with dedicated bottom-dock button, 3-mode switcher, live hover/click inspector, and clickable district rankings.
(() => {
  if (document.getElementById('selangor-hotspots-btn')) return;

  const HS_SOURCE_ID = 'selangor-flood-hotspots-src';
  const HS_LAYER_ID = 'selangor-flood-hotspots-layer';
  const HS_PIN_SRC_ID = 'selangor-flood-hotspots-pin-src';
  const HS_PIN_LAYER_ID = 'selangor-flood-hotspots-pin-layer';
  const HS_COORDS = [
    [100.76, 3.92],
    [102.00, 3.92],
    [102.00, 2.55],
    [100.76, 2.55],
  ];

  const style = document.createElement('style');
  style.id = 'selangor-hotspots-style';
  style.textContent = `
    #selangor-hotspots-btn {
      border: 1px solid #9f1239;
      border-radius: .45rem;
      background: #2c1020;
      color: #ffe4e6;
      padding: .36rem .68rem;
      cursor: pointer;
      font: 12px/1.45 system-ui, -apple-system, sans-serif;
      font-weight: 600;
      white-space: nowrap;
      transition: background 140ms ease, border-color 140ms ease, box-shadow 140ms ease;
    }
    #selangor-hotspots-btn:hover {
      background: #42142e;
      border-color: #fb7185;
    }
    #selangor-hotspots-btn[aria-pressed="true"] {
      background: #be123c;
      border-color: #fda4af;
      color: #ffffff;
      box-shadow: 0 0 14px rgba(244, 63, 94, 0.45);
    }
    #selangor-hotspots-card[hidden] { display: none !important; }
    #selangor-hotspots-card {
      position: fixed;
      left: 14px;
      bottom: max(5.2rem, calc(env(safe-area-inset-bottom) + 5.2rem));
      z-index: 996;
      width: min(23.5rem, calc(100vw - 28px));
      max-height: min(74vh, 520px);
      padding: 10px 12px;
      border-radius: 12px;
      border: 1px solid rgba(251, 113, 133, 0.38);
      background: rgba(13, 20, 34, 0.94);
      backdrop-filter: blur(10px);
      -webkit-backdrop-filter: blur(10px);
      box-shadow: 0 14px 36px rgba(0, 0, 0, 0.56);
      color: #e2e8f0;
      font: 11.5px/1.4 system-ui, -apple-system, sans-serif;
      display: flex;
      flex-direction: column;
      gap: 7px;
      overflow: hidden;
    }
    .hs-head {
      display: flex;
      align-items: flex-start;
      justify-content: space-between;
      gap: 8px;
      cursor: grab;
      user-select: none;
      -webkit-user-select: none;
      touch-action: none;
    }
    .hs-head:active { cursor: grabbing; }
    .hs-grip { color: #64748b; margin-right: 4px; font-size: 12px; letter-spacing: -1px; }
    .hs-title { display: flex; flex-direction: column; gap: 1px; }
    .hs-title strong { font-size: 12.5px; color: #f8fafc; }
    .hs-sub { font-size: 10px; color: #94a3b8; }
    .hs-actions { display: flex; gap: 4px; }
    .hs-actions button {
      border: 1px solid #334155;
      border-radius: 5px;
      background: #1e293b;
      color: #cbd5e1;
      padding: 2px 7px;
      font: 10.5px/1.3 system-ui, sans-serif;
      cursor: pointer;
    }
    .hs-actions button:hover { border-color: #fb7185; color: #ffffff; }
    .hs-modes {
      display: grid;
      grid-template-columns: 1.25fr 1fr 1fr;
      gap: 4px;
      padding: 2px;
      border-radius: 7px;
      background: rgba(15, 23, 42, 0.78);
      border: 1px solid rgba(100, 116, 139, 0.35);
    }
    .hs-modes button {
      border: 1px solid transparent;
      border-radius: 5px;
      background: transparent;
      color: #94a3b8;
      padding: 4px 4px;
      font: 600 10px/1.15 system-ui, sans-serif;
      cursor: pointer;
      display: flex;
      flex-direction: column;
      align-items: center;
      gap: 1px;
    }
    .hs-modes button small { font-size: 8.5px; font-weight: 500; opacity: 0.82; }
    .hs-modes button[aria-pressed="true"][data-hs-mode="combined"] {
      background: linear-gradient(135deg, #be123c, #ea580c);
      border-color: #fda4af;
      color: #ffffff;
    }
    .hs-modes button[aria-pressed="true"][data-hs-mode="terrain"] {
      background: linear-gradient(135deg, #b45309, #ca8a04);
      border-color: #fde047;
      color: #ffffff;
    }
    .hs-modes button[aria-pressed="true"][data-hs-mode="history"] {
      background: linear-gradient(135deg, #7e22ce, #db2777);
      border-color: #f0abfc;
      color: #ffffff;
    }
    .hs-ramp-wrap { display: flex; flex-direction: column; gap: 3px; }
    .hs-ramp {
      height: 7px;
      border-radius: 999px;
      border: 1px solid rgba(255, 255, 255, 0.14);
      background: linear-gradient(90deg, rgba(56,189,248,0.28) 0%, #facc15 36%, #f97316 68%, #e11d48 100%);
    }
    .hs-ramp.history-ramp {
      background: linear-gradient(90deg, rgba(139,92,246,0.25) 0%, #c026d3 42%, #f43f5e 75%, #ff73af 100%);
    }
    .hs-ticks {
      display: flex;
      justify-content: space-between;
      font-size: 9.5px;
      color: #94a3b8;
    }
    .hs-opacity-row {
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 8px;
      font-size: 10px;
      color: #cbd5e1;
    }
    .hs-opacity-row label { display: inline-flex; align-items: center; gap: 5px; }
    .hs-opacity-row input[type="range"] { width: 82px; accent-color: #f43f5e; cursor: pointer; }
    .hs-inspect {
      padding: 7px 9px;
      border-radius: 8px;
      background: rgba(30, 41, 59, 0.78);
      border: 1px solid #334155;
      font-size: 10.8px;
      color: #cbd5e1;
      line-height: 1.42;
    }
    .hs-inspect-top {
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 6px;
      margin-bottom: 3px;
    }
    .hs-inspect-top strong { color: #f8fafc; font-size: 11.3px; }
    .hs-pill {
      padding: 1px 7px;
      border-radius: 999px;
      font-size: 9.8px;
      font-weight: 700;
      white-space: nowrap;
    }
    .hs-tier-Low { background: rgba(56, 189, 248, 0.16); border: 1px solid rgba(56, 189, 248, 0.4); color: #7dd3fc; }
    .hs-tier-Moderate { background: rgba(250, 204, 21, 0.18); border: 1px solid rgba(250, 204, 21, 0.45); color: #fde047; }
    .hs-tier-High { background: rgba(249, 115, 22, 0.22); border: 1px solid rgba(251, 146, 60, 0.5); color: #fdba74; }
    .hs-tier-Very { background: rgba(225, 29, 72, 0.28); border: 1px solid rgba(251, 113, 133, 0.6); color: #fda4af; }
    .hs-metrics {
      display: grid;
      grid-template-columns: repeat(3, 1fr);
      gap: 4px;
      margin: 4px 0;
    }
    .hs-metric {
      background: rgba(15, 23, 42, 0.7);
      border: 1px solid rgba(100, 116, 139, 0.24);
      border-radius: 6px;
      padding: 3px 5px;
      text-align: center;
    }
    .hs-metric b { display: block; color: #f8fafc; font-size: 11px; }
    .hs-metric span { font-size: 8.8px; color: #94a3b8; }
    .hs-reason { font-size: 9.8px; color: #cbd5e1; }
    .hs-pin-note { font-size: 9.3px; color: #94a3b8; margin-top: 2px; display: flex; justify-content: space-between; align-items: center; }
    .hs-unpin {
      border: none;
      background: transparent;
      color: #fda4af;
      cursor: pointer;
      font-size: 9.5px;
      padding: 0;
      text-decoration: underline;
    }
    .hs-list-head {
      display: flex;
      justify-content: space-between;
      align-items: center;
      font-size: 10px;
      color: #94a3b8;
    }
    .hs-list-head strong { color: #e2e8f0; font-size: 10.5px; }
    .hs-list {
      display: flex;
      flex-direction: column;
      gap: 4px;
      max-height: 140px;
      overflow-y: auto;
      padding-right: 2px;
    }
    .hs-row {
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 6px;
      width: 100%;
      text-align: left;
      border: 1px solid rgba(71, 85, 105, 0.45);
      border-radius: 7px;
      background: rgba(15, 23, 42, 0.72);
      color: #e2e8f0;
      padding: 4px 7px;
      cursor: pointer;
      font: 10.5px/1.3 system-ui, sans-serif;
    }
    .hs-row:hover { border-color: #fb7185; background: rgba(30, 41, 59, 0.9); }
    .hs-row-sub { display: block; font-size: 9.2px; color: #94a3b8; }
    .hs-foot {
      font-size: 9.3px;
      color: #64748b;
      line-height: 1.3;
      border-top: 1px solid rgba(148, 163, 184, 0.16);
      padding-top: 4px;
    }
  `;
  (document.head || document.documentElement).appendChild(style);

  // Dedicated bottom-dock button (mounted automatically by dashboard_startup.js inside #selangor-main-dock).
  const btn = document.createElement('button');
  btn.id = 'selangor-hotspots-btn';
  btn.type = 'button';
  btn.textContent = 'Flood Hotspots';
  btn.title = 'Selangor Flood-Prone Hotspots (30m DEM HAND + TWI + PostGIS JPS/News Flood History)';
  btn.setAttribute('aria-pressed', 'false');

  // Floating draggable Flood Hotspots card.
  const card = document.createElement('div');
  card.id = 'selangor-hotspots-card';
  card.hidden = true;
  card.innerHTML = `
    <div class="hs-head" title="Drag to move Flood Hotspots panel">
      <div class="hs-title">
        <strong><span class="hs-grip" aria-hidden="true">⋮⋮</span>Flood-Prone Hotspots</strong>
        <span class="hs-sub">HAND + TWI (30m DEM) · PostGIS Flood History</span>
      </div>
      <div class="hs-actions">
        <button type="button" data-hs-refresh title="Refresh PostGIS JPS & flood news history">↻</button>
        <button type="button" data-hs-close>Close</button>
      </div>
    </div>
    <div class="hs-modes" role="group" aria-label="Flood Hotspots layer mode">
      <button type="button" data-hs-mode="combined" aria-pressed="true" title="Multi-factor susceptibility combining HAND, TWI, and observed PostGIS JPS/news flood history"><span>Combined</span><small>HAND + TWI + Hist</small></button>
      <button type="button" data-hs-mode="terrain" aria-pressed="false" title="Pure 30m Copernicus DEM terrain hydrology (HAND + TWI)"><span>Terrain Only</span><small>HAND + TWI</small></button>
      <button type="button" data-hs-mode="history" aria-pressed="false" title="Pure PostGIS observed JPS Alert/Warning/Danger exceedances & flood news density"><span>History Only</span><small>JPS + News</small></button>
    </div>
    <div class="hs-ramp-wrap">
      <div class="hs-ramp" data-hs-ramp aria-hidden="true"></div>
      <div class="hs-ticks">
        <span>Low (&lt;38)</span>
        <span>Moderate</span>
        <span>High (56+)</span>
        <span>Very High (74+)</span>
      </div>
    </div>
    <div class="hs-opacity-row">
      <label>Opacity <input type="range" min="25" max="95" value="78" data-hs-opacity aria-label="Flood Hotspots opacity"></label>
      <span data-hs-hist-badge style="color:#94a3b8;">Loading PostGIS history…</span>
    </div>
    <div class="hs-inspect" data-hs-inspect>
      Hover or click anywhere inside Selangor to inspect exact <strong>HAND</strong>, <strong>TWI</strong>, and nearby historical flood alerts.
    </div>
    <div class="hs-list-head">
      <strong>Most Flood-Prone Districts</strong>
      <span>Click to fly to peak bowl</span>
    </div>
    <div class="hs-list" data-hs-list></div>
    <div class="hs-foot">
      Terrain + observed susceptibility (Nobre 2011 HAND · Beven &amp; Kirkby 1979 TWI). Not an official JPS 100-yr ARI map; excludes underground drains &amp; pumps.
    </div>
  `;

  (document.body || document.documentElement).append(btn, card);

  const modeBtns = Array.from(card.querySelectorAll('[data-hs-mode]'));
  const rampEl = card.querySelector('[data-hs-ramp]');
  const opacityEl = card.querySelector('[data-hs-opacity]');
  const histBadgeEl = card.querySelector('[data-hs-hist-badge]');
  const inspectEl = card.querySelector('[data-hs-inspect]');
  const listEl = card.querySelector('[data-hs-list]');
  const refreshBtn = card.querySelector('[data-hs-refresh]');
  const closeBtn = card.querySelector('[data-hs-close]');

  let enabled = false;
  let mode = 'combined';
  let cacheBust = 0;
  let summaryData = null;
  let pinnedPoint = null;
  let mapBound = null;
  let lastHoverAt = 0;
  let hoverTimer = null;
  let customPos = null;
  const POS_KEY = 'selangor_hotspots_card_pos_v1';

  function clampPos(left, top) {
    const r = card.getBoundingClientRect();
    const w = r.width || 340;
    const h = r.height || 380;
    return {
      left: Math.round(Math.min(Math.max(8, window.innerWidth - w - 8), Math.max(8, left))),
      top: Math.round(Math.min(Math.max(8, window.innerHeight - h - 8), Math.max(8, top))),
    };
  }
  function applyPos(pos) {
    if (!pos) return;
    customPos = clampPos(pos.left, pos.top);
    card.style.left = `${customPos.left}px`;
    card.style.top = `${customPos.top}px`;
    card.style.bottom = 'auto';
    card.style.right = 'auto';
  }
  try {
    const saved = JSON.parse(localStorage.getItem(POS_KEY) || 'null');
    if (saved && Number.isFinite(saved.left) && Number.isFinite(saved.top)) customPos = saved;
  } catch {}

  const headEl = card.querySelector('.hs-head');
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
      if (customPos) try { localStorage.setItem(POS_KEY, JSON.stringify(customPos)); } catch {}
    };
    headEl.addEventListener('pointerup', endDrag);
    headEl.addEventListener('pointercancel', endDrag);
  }

  function getMap() {
    return window.__selangorDashboardViz?.getMap?.() || null;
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

  function findInsertBeforeId(map) {
    const layers = map?.getStyle?.()?.layers || [];
    const prefixes = [
      'selangor-storm-watch-fill',
      'layer-selangor-state-mask',
      'selangor-live-runoff-fill',
      'selangor-storm-watch-dem-fill',
      'selangor-rain-sim-fill',
      'selangor-road-impact-glow',
      'layer-selangor-flood-forecast-districts',
      'layer-selangor-jps-rivers',
      'layer-selangor-district-boundaries',
      'layer-selangor-jps-rain',
      'layer-selangor-jps-water',
    ];
    for (const pref of prefixes) {
      const hit = layers.find((l) => l.id && l.id.startsWith(pref));
      if (hit) return hit.id;
    }
    return undefined;
  }

  function overlayUrl(forceRefresh = false) {
    return `/full/api/flood-hotspots/overlay.png?mode=${encodeURIComponent(mode)}&v=${cacheBust}${forceRefresh ? '&refresh=1' : ''}`;
  }

  function clearPin() {
    pinnedPoint = null;
    const map = getMap();
    if (!map) return;
    try {
      if (map.getLayer?.(HS_PIN_LAYER_ID)) map.removeLayer(HS_PIN_LAYER_ID);
      if (map.getSource?.(HS_PIN_SRC_ID)) map.removeSource(HS_PIN_SRC_ID);
    } catch {}
  }

  function drawPin(lon, lat) {
    const map = getMap();
    if (!map || !isStyleReady(map)) return;
    const fc = {
      type: 'FeatureCollection',
      features: [{
        type: 'Feature',
        geometry: { type: 'Point', coordinates: [lon, lat] },
        properties: {},
      }],
    };
    try {
      if (map.getSource(HS_PIN_SRC_ID)) {
        map.getSource(HS_PIN_SRC_ID).setData(fc);
      } else {
        map.addSource(HS_PIN_SRC_ID, { type: 'geojson', data: fc });
      }
      if (!map.getLayer(HS_PIN_LAYER_ID)) {
        map.addLayer({
          id: HS_PIN_LAYER_ID,
          type: 'circle',
          source: HS_PIN_SRC_ID,
          paint: {
            'circle-radius': 7.5,
            'circle-color': '#f43f5e',
            'circle-stroke-color': '#ffffff',
            'circle-stroke-width': 2.2,
          },
        });
      }
    } catch {}
  }

  function removeLayer() {
    clearPin();
    const map = getMap();
    if (!map) return;
    try {
      if (map.getLayer?.(HS_LAYER_ID)) map.removeLayer(HS_LAYER_ID);
      if (map.getSource?.(HS_SOURCE_ID)) map.removeSource(HS_SOURCE_ID);
    } catch {}
  }

  function ensureLayer(forceUrlReload = false) {
    if (!enabled) {
      removeLayer();
      return true;
    }
    const map = getMap();
    if (!map || !isStyleReady(map)) return false;
    const beforeId = findInsertBeforeId(map);
    const coords = summaryData?.bounds || HS_COORDS;
    const url = overlayUrl(false);
    try {
      if (forceUrlReload && map.getSource(HS_SOURCE_ID)) {
        if (map.getLayer(HS_LAYER_ID)) map.removeLayer(HS_LAYER_ID);
        map.removeSource(HS_SOURCE_ID);
      }
      if (!map.getSource(HS_SOURCE_ID)) {
        map.addSource(HS_SOURCE_ID, { type: 'image', url, coordinates: coords });
      }
      if (!map.getLayer(HS_LAYER_ID)) {
        map.addLayer({
          id: HS_LAYER_ID,
          type: 'raster',
          source: HS_SOURCE_ID,
          paint: {
            'raster-opacity': Number(opacityEl.value) / 100,
            'raster-fade-duration': 150,
            'raster-resampling': 'linear',
          },
          layout: { visibility: 'visible' },
        }, beforeId);
      } else {
        map.setLayoutProperty(HS_LAYER_ID, 'visibility', 'visible');
        map.setPaintProperty(HS_LAYER_ID, 'raster-opacity', Number(opacityEl.value) / 100);
        if (beforeId) {
          const ids = (map.getStyle?.()?.layers || []).map((l) => l.id);
          const myIdx = ids.indexOf(HS_LAYER_ID);
          const tIdx = ids.indexOf(beforeId);
          if (myIdx > tIdx && tIdx >= 0) {
            try { map.moveLayer(HS_LAYER_ID, beforeId); } catch {}
          }
        }
      }
      if (pinnedPoint) drawPin(pinnedPoint.lon, pinnedPoint.lat);
    } catch {
      return false;
    }
    if (mapBound !== map) {
      mapBound = map;
      map.on('styledata', () => {
        if (!enabled) return;
        if (!map.getLayer(HS_LAYER_ID)) ensureLayer(false);
      });
      map.on('mousemove', (ev) => {
        if (!enabled || pinnedPoint || !ev?.lngLat) return;
        const { lng, lat } = ev.lngLat;
        const now = Date.now();
        if (now - lastHoverAt >= 150) {
          lastHoverAt = now;
          void inspectAt(lng, lat, false);
        } else {
          clearTimeout(hoverTimer);
          hoverTimer = setTimeout(() => {
            lastHoverAt = Date.now();
            void inspectAt(lng, lat, false);
          }, 160);
        }
      });
      map.on('click', (ev) => {
        if (!enabled || !ev?.lngLat) return;
        // Ignore clicks if Simulate Rain / Pothole pick mode is active.
        if (document.getElementById('selangor-rain-pick-toast') && !document.getElementById('selangor-rain-pick-toast').hidden) return;
        const { lng, lat } = ev.lngLat;
        void inspectAt(lng, lat, true);
      });
    }
    return true;
  }

  function renderInspect(d, pinned) {
    if (!d || !d.ready) {
      inspectEl.innerHTML = 'Flood Hotspots data unavailable.';
      return;
    }
    if (!d.inside) {
      if (!pinned) {
        inspectEl.innerHTML = '<span style="color:#94a3b8;">Hover or click inside Selangor to inspect HAND, TWI, and historical flood alerts.</span>';
      }
      return;
    }
    const tierCls = 'hs-tier-' + String(d.tier || 'Low').split(' ')[0];
    const histBits = [];
    if (d.nearby_jps?.length) {
      const top = d.nearby_jps[0];
      histBits.push(`${d.nearby_jps.length} JPS alert stn (${top.name}, ${top.distance_km} km)`);
    }
    if (d.nearby_news_count > 0) histBits.push(`${d.nearby_news_count} news`);
    if (d.nearby_x_count > 0) histBits.push(`${d.nearby_x_count} X`);
    const histLine = histBits.length ? histBits.join(' · ') : 'No archived JPS/news flood events within 5.5 km';

    inspectEl.innerHTML =
      `<div class="hs-inspect-top">` +
      `<strong>${d.district} · ${d.score.toFixed(0)} / 100</strong>` +
      `<span class="hs-pill ${tierCls}">${d.tier}</span>` +
      `</div>` +
      `<div class="hs-metrics">` +
      `<div class="hs-metric"><b>${d.hand_m.toFixed(1)} m</b><span>HAND (drain)</span></div>` +
      `<div class="hs-metric"><b>${d.twi.toFixed(1)}</b><span>TWI (pooling)</span></div>` +
      `<div class="hs-metric"><b>${d.elevation_m.toFixed(1)} m</b><span>Elevation</span></div>` +
      `</div>` +
      `<div class="hs-reason">${d.reason}</div>` +
      `<div class="hs-pin-note">` +
      `<span>History: ${histLine}</span>` +
      `${pinned ? '<button type="button" class="hs-unpin" data-hs-unpin>Unpin</button>' : ''}` +
      `</div>`;

    if (pinned) {
      inspectEl.querySelector('[data-hs-unpin]')?.addEventListener('click', () => {
        clearPin();
        inspectEl.innerHTML = 'Hover or click anywhere inside Selangor to inspect <strong>HAND</strong>, <strong>TWI</strong>, and nearby historical flood alerts.';
      });
    }
  }

  async function inspectAt(lon, lat, pin = false) {
    if (lon < 100.76 || lon > 102.00 || lat < 2.55 || lat > 3.92) {
      if (!pin) renderInspect({ ready: true, inside: false }, false);
      return;
    }
    try {
      const res = await fetch(`/full/api/flood-hotspots/inspect?lon=${lon.toFixed(4)}&lat=${lat.toFixed(4)}&mode=${encodeURIComponent(mode)}`);
      if (!res.ok) return;
      const data = await res.json();
      if (pin && data.inside) {
        pinnedPoint = { lon, lat };
        drawPin(lon, lat);
      }
      renderInspect(data, pin && data.inside);
    } catch {}
  }

  function renderRankings(data) {
    if (!data?.ready) {
      listEl.innerHTML = '<div style="color:#94a3b8;font-size:10px;">Could not load district rankings.</div>';
      return;
    }
    const hs = data.history_stats || {};
    histBadgeEl.textContent = `${hs.jps_stations || 0} JPS stns · ${hs.news_reports || 0} news`;

    const rows = (data.district_rankings || []).slice(0, 11);
    listEl.innerHTML = rows.map((r) => {
      const tierCls = 'hs-tier-' + String(r.tier || 'Low').split(' ')[0];
      const jpsTag = r.jps_alert_stations > 0 ? ` · ${r.jps_alert_stations} JPS alert stn` : '';
      return `<button type="button" class="hs-row" data-lon="${r.peak_lon}" data-lat="${r.peak_lat}">` +
        `<span><strong>${r.district}</strong><span class="hs-row-sub">${r.high_risk_pct}% High+ area · avg HAND ${r.mean_hand_m}m${jpsTag}</span></span>` +
        `<span class="hs-pill ${tierCls}">${Math.round(r.peak_score)}</span>` +
        `</button>`;
    }).join('');

    listEl.querySelectorAll('.hs-row').forEach((rowBtn) => {
      rowBtn.addEventListener('click', () => {
        const lo = Number(rowBtn.dataset.lon);
        const la = Number(rowBtn.dataset.lat);
        if (!Number.isFinite(lo) || !Number.isFinite(la)) return;
        const map = getMap();
        map?.easeTo?.({ center: [lo, la], zoom: Math.max(map.getZoom?.() || 10, 11.8), duration: 750 });
        void inspectAt(lo, la, true);
      });
    });
  }

  async function loadSummary(forceRefresh = false) {
    try {
      const res = await fetch(`/full/api/flood-hotspots/summary${forceRefresh ? '?refresh=1' : ''}`, { cache: 'no-store' });
      if (!res.ok) return;
      summaryData = await res.json();
      renderRankings(summaryData);
    } catch {}
  }

  function setMode(nextMode) {
    if (!nextMode || nextMode === mode) return;
    mode = nextMode;
    cacheBust += 1;
    modeBtns.forEach((b) => b.setAttribute('aria-pressed', String(b.dataset.hsMode === mode)));
    rampEl.classList.toggle('history-ramp', mode === 'history');
    ensureLayer(true);
    if (pinnedPoint) void inspectAt(pinnedPoint.lon, pinnedPoint.lat, true);
  }

  function setEnabled(next) {
    enabled = Boolean(next);
    btn.setAttribute('aria-pressed', String(enabled));
    card.hidden = !enabled;
    if (enabled && customPos) applyPos(customPos);
    if (!enabled) {
      removeLayer();
      return;
    }
    if (!summaryData) void loadSummary(false);
    if (!ensureLayer(false)) {
      let tries = 0;
      const retry = setInterval(() => {
        tries += 1;
        if (ensureLayer(false) || tries >= 20) clearInterval(retry);
      }, 300);
    }
  }

  btn.addEventListener('click', () => setEnabled(!enabled));
  closeBtn.addEventListener('click', () => setEnabled(false));
  refreshBtn.addEventListener('click', async () => {
    histBadgeEl.textContent = 'Refreshing PostGIS…';
    await loadSummary(true);
    cacheBust += 1;
    ensureLayer(true);
    if (pinnedPoint) void inspectAt(pinnedPoint.lon, pinnedPoint.lat, true);
  });
  modeBtns.forEach((b) => b.addEventListener('click', () => setMode(b.dataset.hsMode)));
  opacityEl.addEventListener('input', () => {
    const map = getMap();
    if (map?.getLayer?.(HS_LAYER_ID)) {
      map.setPaintProperty(HS_LAYER_ID, 'raster-opacity', Number(opacityEl.value) / 100);
    }
  });
})();
