// Always-visible front-page dock: [Live Rain Runoff · N] + [Simulate Rain]
// Live Rain Runoff automatically reads every active raining JPS gauge's actual sensor reading,
// routes downhill on the 30m ESA Copernicus DEM, and merges overlapping storm basins in real time.
(() => {
  if (document.getElementById('selangor-rain-tools-dock')) return;

  const LR_SRC_ID = 'selangor-live-runoff-src';
  const LR_FILL_ID = 'selangor-live-runoff-fill';
  const LR_FLOW_ID = 'selangor-live-runoff-flow';
  const LR_PIN_ID = 'selangor-live-runoff-pin';
  const LR_LBL_ID = 'selangor-live-runoff-label';

  const style = document.createElement('style');
  style.id = 'selangor-live-runoff-style';
  style.textContent = `
    #selangor-rain-tools-dock {
      position: fixed;
      z-index: 998;
      left: 8.8rem;
      bottom: max(2.25rem, env(safe-area-inset-bottom));
      display: flex;
      align-items: center;
      gap: 7px;
      pointer-events: none;
    }
    #selangor-rain-tools-dock > * { pointer-events: auto; }
    .lr-dock-btn {
      display: inline-flex;
      align-items: center;
      gap: 6px;
      border-radius: .45rem;
      padding: .36rem .68rem;
      cursor: pointer;
      font: 12px/1.45 system-ui, -apple-system, sans-serif;
      font-weight: 500;
      white-space: nowrap;
      transition: background 140ms ease, border-color 140ms ease, box-shadow 140ms ease;
    }
    #selangor-live-runoff-btn {
      border: 1px solid #0284c7;
      background: #0c2238;
      color: #e0f2fe;
    }
    #selangor-live-runoff-btn:hover { background: #123352; border-color: #38bdf8; }
    #selangor-live-runoff-btn[aria-pressed="true"] {
      background: #0284c7;
      border-color: #7dd3fc;
      color: #ffffff;
      box-shadow: 0 0 14px rgba(56, 189, 248, 0.45);
    }
    #selangor-sim-rain-front-btn {
      border: 1px solid #b45309;
      background: #2b1d0d;
      color: #fef3c7;
    }
    #selangor-sim-rain-front-btn:hover { background: #3f2a12; border-color: #f59e0b; }
    #selangor-sim-rain-front-btn[aria-pressed="true"] {
      background: #d97706;
      border-color: #fcd34d;
      color: #ffffff;
      box-shadow: 0 0 14px rgba(245, 158, 11, 0.42);
    }
    .lr-badge {
      display: inline-flex;
      align-items: center;
      justify-content: center;
      min-width: 18px;
      height: 17px;
      padding: 0 5px;
      border-radius: 999px;
      font-size: 10px;
      font-weight: 700;
      background: rgba(15, 23, 42, 0.72);
      color: #7dd3fc;
      border: 1px solid rgba(125, 211, 252, 0.35);
    }
    .lr-badge.hot {
      background: #ea580c;
      color: #ffffff;
      border-color: #fed7aa;
    }
    .lr-badge.amber {
      background: rgba(15, 23, 42, 0.72);
      color: #fcd34d;
      border-color: rgba(252, 211, 77, 0.4);
    }
    #selangor-live-runoff-card[hidden],
    #selangor-live-runoff-popup[hidden] { display: none !important; }
    #selangor-live-runoff-card {
      position: fixed;
      left: 14px;
      bottom: max(5.4rem, calc(env(safe-area-inset-bottom) + 5.4rem));
      z-index: 996;
      width: min(23.5rem, calc(100vw - 28px));
      padding: 10px 12px;
      border-radius: 12px;
      border: 1px solid rgba(56, 189, 248, 0.40);
      background: rgba(12, 21, 35, 0.95);
      backdrop-filter: blur(10px);
      -webkit-backdrop-filter: blur(10px);
      box-shadow: 0 14px 36px rgba(0, 0, 0, 0.56);
      color: #e2e8f0;
      font: 11.5px/1.4 system-ui, -apple-system, sans-serif;
      display: flex;
      flex-direction: column;
      gap: 7px;
    }
    .lr-head {
      display: flex;
      align-items: flex-start;
      justify-content: space-between;
      gap: 8px;
      cursor: grab;
      user-select: none;
      -webkit-user-select: none;
      touch-action: none;
    }
    .lr-head:active { cursor: grabbing; }
    .lr-title { display: flex; flex-direction: column; gap: 1px; }
    .lr-title strong { font-size: 12.5px; color: #f8fafc; }
    .lr-sub { font-size: 10px; color: #94a3b8; }
    .lr-head-btns { display: flex; gap: 4px; }
    .lr-head-btns button {
      border: 1px solid #334155;
      border-radius: 5px;
      background: #1e293b;
      color: #cbd5e1;
      padding: 2px 7px;
      font: 10.5px/1.3 system-ui, sans-serif;
      cursor: pointer;
    }
    .lr-head-btns button:hover { border-color: #38bdf8; color: #ffffff; }
    .lr-seg {
      display: grid;
      grid-template-columns: 1fr 1fr;
      gap: 5px;
      background: rgba(15, 23, 42, 0.85);
      padding: 3px;
      border-radius: 8px;
      border: 1px solid #26384f;
    }
    .lr-seg button {
      border: 1px solid transparent;
      border-radius: 6px;
      background: transparent;
      color: #94a3b8;
      padding: 4px 6px;
      font: 11px/1.3 system-ui, sans-serif;
      font-weight: 600;
      cursor: pointer;
    }
    .lr-seg button[aria-pressed="true"] {
      background: #0284c7;
      border-color: #7dd3fc;
      color: #ffffff;
    }
    .lr-thresh {
      display: flex;
      gap: 5px;
      align-items: center;
      flex-wrap: wrap;
    }
    .lr-thresh span { font-size: 10.5px; color: #94a3b8; margin-right: 2px; }
    .lr-thresh button {
      border: 1px solid #334155;
      border-radius: 999px;
      background: #162233;
      color: #cbd5e1;
      padding: 2px 8px;
      font: 10.5px/1.3 system-ui, sans-serif;
      cursor: pointer;
    }
    .lr-thresh button[aria-pressed="true"] {
      background: #0369a1;
      border-color: #7dd3fc;
      color: #ffffff;
      font-weight: 600;
    }
    .lr-summary {
      padding: 6px 8px;
      border-radius: 7px;
      background: rgba(30, 41, 59, 0.74);
      border: 1px solid #334155;
      font-size: 11px;
      color: #cbd5e1;
      line-height: 1.45;
    }
    .lr-summary strong { color: #f8fafc; }
    .lr-risk-Critical { color: #f87171 !important; }
    .lr-risk-High { color: #fb923c !important; }
    .lr-risk-Elevated { color: #facc15 !important; }
    .lr-risk-Low { color: #5eead4 !important; }
    .lr-list {
      max-height: 7.4rem;
      overflow-y: auto;
      display: flex;
      flex-direction: column;
      gap: 4px;
    }
    .lr-list:empty { display: none; }
    .lr-item {
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 6px;
      padding: 4px 7px;
      border-radius: 6px;
      border: 1px solid #263549;
      background: rgba(15, 23, 42, 0.72);
      cursor: pointer;
      font-size: 10.5px;
    }
    .lr-item:hover { border-color: #38bdf8; background: rgba(14, 116, 144, 0.25); }
    .lr-item-name { color: #e2e8f0; font-weight: 600; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
    .lr-item-dist { color: #94a3b8; font-size: 9.5px; }
    .lr-item-val { font-weight: 700; white-space: nowrap; color: #7dd3fc; }
    .lr-foot {
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 8px;
    }
    .lr-zoom-btn {
      flex: 1;
      border: 1px solid #0284c7;
      border-radius: 7px;
      background: #0e2d48;
      color: #e0f2fe;
      padding: 5px 8px;
      font: 11px/1.3 system-ui, sans-serif;
      font-weight: 600;
      cursor: pointer;
    }
    .lr-zoom-btn:hover { background: #0369a1; border-color: #7dd3fc; color: #ffffff; }
    .lr-flow-chk {
      display: inline-flex;
      align-items: center;
      gap: 4px;
      font-size: 10px;
      color: #cbd5e1;
      cursor: pointer;
      white-space: nowrap;
      user-select: none;
    }
    .lr-flow-chk input { accent-color: #38bdf8; margin: 0; cursor: pointer; }
    .lr-note {
      font-size: 9.5px;
      color: #64748b;
      display: flex;
      justify-content: space-between;
      gap: 6px;
    }
    #selangor-live-runoff-popup {
      position: fixed;
      z-index: 1040;
      max-width: 290px;
      padding: 8px 10px;
      border-radius: 9px;
      border: 1px solid rgba(56, 189, 248, 0.55);
      background: rgba(12, 21, 35, 0.96);
      backdrop-filter: blur(8px);
      color: #e2e8f0;
      font: 11px/1.45 system-ui, sans-serif;
      box-shadow: 0 10px 28px rgba(0, 0, 0, 0.6);
    }
    #selangor-live-runoff-popup .lrp-head {
      display: flex;
      justify-content: space-between;
      align-items: flex-start;
      gap: 8px;
      margin-bottom: 4px;
    }
    #selangor-live-runoff-popup .lrp-close {
      border: none;
      background: transparent;
      color: #94a3b8;
      font-size: 14px;
      line-height: 1;
      cursor: pointer;
      padding: 0 2px;
    }
    #selangor-live-runoff-popup .lrp-close:hover { color: #ffffff; }
    @media (max-width: 900px) {
      #selangor-rain-tools-dock { left: 10px; bottom: 56px; }
    }
  `;
  (document.head || document.documentElement).appendChild(style);

  // Front-page always-visible 2-button dock: [Live Rain Runoff · N] [Simulate Rain]
  const dock = document.createElement('div');
  dock.id = 'selangor-rain-tools-dock';

  const liveBtn = document.createElement('button');
  liveBtn.id = 'selangor-live-runoff-btn';
  liveBtn.className = 'lr-dock-btn';
  liveBtn.type = 'button';
  liveBtn.setAttribute('aria-pressed', 'false');
  liveBtn.title = 'Live 30m DEM terrain runoff from all currently raining JPS gauges (auto-merges overlapping basins)';
  liveBtn.innerHTML = '<span>Live Rain Runoff</span><span class="lr-badge" data-lr-badge>0</span>';

  const simFrontBtn = document.createElement('button');
  simFrontBtn.id = 'selangor-sim-rain-front-btn';
  simFrontBtn.className = 'lr-dock-btn';
  simFrontBtn.type = 'button';
  simFrontBtn.setAttribute('aria-pressed', 'false');
  simFrontBtn.title = 'Interactive multi-spot what-if rainfall simulator on 30m Copernicus DEM';
  simFrontBtn.innerHTML = '<span>Simulate Rain</span><span class="lr-badge amber" data-sim-badge hidden>0</span>';

  dock.append(liveBtn, simFrontBtn);

  // Draggable Live Rain Runoff control card.
  const card = document.createElement('div');
  card.id = 'selangor-live-runoff-card';
  card.hidden = true;
  card.innerHTML = `
    <div class="lr-head" title="Drag to move Live Rain Runoff panel">
      <div class="lr-title">
        <strong><span style="color:#64748b;margin-right:4px;">⋮⋮</span>Live Rain Runoff · 30m DEM</strong>
        <span class="lr-sub">Actual JPS rain gauges · auto-merged valleys</span>
      </div>
      <div class="lr-head-btns">
        <button type="button" data-lr-refresh title="Refresh live JPS runoff now">↻</button>
        <button type="button" data-lr-close>Close</button>
      </div>
    </div>
    <div class="lr-seg" role="group" aria-label="Rainfall accumulation window">
      <button type="button" data-lr-metric="1h" aria-pressed="true">Last 1h (mm/hr)</button>
      <button type="button" data-lr-metric="today" aria-pressed="false">Today Total (mm)</button>
    </div>
    <div class="lr-thresh" data-lr-thresh></div>
    <div class="lr-summary" data-lr-summary>Loading live JPS rain gauges…</div>
    <div class="lr-list" data-lr-list></div>
    <div class="lr-foot">
      <button type="button" class="lr-zoom-btn" data-lr-zoom>Zoom to Active Rain</button>
      <label class="lr-flow-chk" title="Show downhill runoff paths into valleys">
        <input type="checkbox" checked data-lr-flow-chk>
        <span>→ Flow</span>
      </label>
    </div>
    <div class="lr-note">
      <span data-lr-updated>Updated: —</span>
      <span>Terrain estimate · excludes city drains</span>
    </div>
  `;

  // Floating clickable detail popup for runoff polygons & gauge pins.
  const popup = document.createElement('div');
  popup.id = 'selangor-live-runoff-popup';
  popup.hidden = true;

  (document.body || document.documentElement).append(dock, card, popup);

  const badgeEl = liveBtn.querySelector('[data-lr-badge]');
  const simBadgeEl = simFrontBtn.querySelector('[data-sim-badge]');
  const metricBtns = Array.from(card.querySelectorAll('[data-lr-metric]'));
  const threshHost = card.querySelector('[data-lr-thresh]');
  const summaryEl = card.querySelector('[data-lr-summary]');
  const listEl = card.querySelector('[data-lr-list]');
  const zoomBtn = card.querySelector('[data-lr-zoom]');
  const flowChk = card.querySelector('[data-lr-flow-chk]');
  const updatedEl = card.querySelector('[data-lr-updated]');
  const refreshBtn = card.querySelector('[data-lr-refresh]');
  const closeBtn = card.querySelector('[data-lr-close]');

  let enabled = false;
  let metric = '1h';
  let minMm = 11;
  let showFlow = true;
  let lastPayload = null;
  let mapBound = null;
  let autoTimer = null;
  let customPos = null;
  const POS_KEY = 'selangor_live_runoff_card_pos_v1';

  const THRESH_OPTIONS = {
    '1h': [
      { val: 5,  label: 'All (≥5)',     tip: 'Show all raining gauges ≥ 5 mm/hr (Light, Moderate, Heavy & Very Heavy)' },
      { val: 11, label: 'Mod+ (≥11)',   tip: 'Show JPS Moderate and heavier gauges ≥ 11 mm/hr' },
      { val: 31, label: 'Heavy+ (≥31)', tip: 'Show only JPS Heavy & Very Heavy storm cores ≥ 31 mm/hr' },
    ],
    today: [
      { val: 10, label: 'All (≥10mm)',    tip: 'Show all gauges with ≥ 10 mm accumulated today' },
      { val: 20, label: 'Mod+ (≥20mm)',   tip: 'Show gauges with ≥ 20 mm accumulated today' },
      { val: 40, label: 'Heavy+ (≥40mm)', tip: 'Show gauges with ≥ 40 mm accumulated today' },
    ],
  };

  function getMap() {
    return window.__selangorDashboardViz?.getMap?.() || null;
  }

  function findInsertBefore(map) {
    const layers = map?.getStyle?.()?.layers || [];
    const prefixes = [
      'selangor-rain-sim-fill',
      'layer-selangor-jps-rivers',
      'layer-selangor-district-boundaries',
      'layer-selangor-jps-rain',
      'layer-selangor-jps-water',
      'layer-selangor-flood-forecast-stations',
    ];
    for (const pref of prefixes) {
      const hit = layers.find((l) => l.id && l.id.startsWith(pref));
      if (hit) return hit.id;
    }
    return undefined;
  }

  function clearLayers() {
    popup.hidden = true;
    const map = getMap();
    if (!map) return;
    try {
      for (const lid of [LR_LBL_ID, LR_PIN_ID, LR_FLOW_ID, LR_FILL_ID]) {
        if (map.getLayer?.(lid)) map.removeLayer(lid);
      }
      if (map.getSource?.(LR_SRC_ID)) map.removeSource(LR_SRC_ID);
    } catch {}
  }

  function showFeaturePopup(ev, props, kind) {
    const x = Math.min(window.innerWidth - 305, Math.max(12, (ev.originalEvent?.clientX || 200) + 12));
    const y = Math.min(window.innerHeight - 210, Math.max(12, (ev.originalEvent?.clientY || 200) - 20));
    popup.style.left = `${Math.round(x)}px`;
    popup.style.top = `${Math.round(y)}px`;
    if (kind === 'gauge') {
      popup.innerHTML =
        `<div class="lrp-head"><strong>${props.name}</strong><button type="button" class="lrp-close" aria-label="Close">×</button></div>` +
        `<div style="color:#94a3b8;font-size:10px;margin-bottom:4px;">${props.district} · Live JPS Rain Gauge</div>` +
        `<div>Live 1h rain: <strong>${props.rain_1h} mm/hr</strong> · Today: <strong>${props.rain_today} mm</strong></div>` +
        `<div>Category: <strong class="lr-risk-${props.risk_level}">${props.jps_category}</strong></div>` +
        `<div>Ground: ${props.wetness}${props.elev_m != null ? ` · Elev ~${props.elev_m}m ASL` : ''}</div>`;
    } else {
      const mergeLine = Number(props.merged_basins) > 0
        ? `<div style="color:#fcd34d;"><strong>${props.merged_basins} merged valley overlap(s)</strong> (compounded depth)</div>`
        : '';
      popup.innerHTML =
        `<div class="lrp-head"><strong>${props.cluster_title}</strong><button type="button" class="lrp-close" aria-label="Close">×</button></div>` +
        `<div>Risk: <strong class="lr-risk-${props.risk_level}">${props.risk_level}</strong> · Spread: <strong>~${props.area_km2} km²</strong> (30m DEM)</div>` +
        `<div>Peak reading: <strong>${props.peak_mm} ${props.unit}</strong> (${props.jps_category})</div>` +
        mergeLine +
        `<div style="margin-top:3px;color:#cbd5e1;font-size:10px;"><strong>Live gauges:</strong> ${props.gauges_text}</div>` +
        `<div style="color:#94a3b8;font-size:10px;margin-top:2px;">Ground: ${props.wetness} · River: ${props.river_note}</div>`;
    }
    popup.hidden = false;
    popup.querySelector('.lrp-close')?.addEventListener('click', () => { popup.hidden = true; });
  }

  function drawOverlay(fc) {
    const map = getMap();
    if (!map || !map.isStyleLoaded?.() || !fc) return;
    if (!map.getSource(LR_SRC_ID)) {
      map.addSource(LR_SRC_ID, { type: 'geojson', data: fc });
    } else {
      map.getSource(LR_SRC_ID).setData(fc);
    }
    const beforeId = findInsertBefore(map);
    if (!map.getLayer(LR_FILL_ID)) {
      map.addLayer({
        id: LR_FILL_ID,
        type: 'fill',
        source: LR_SRC_ID,
        filter: ['==', ['get', 'kind'], 'flood'],
        paint: {
          'fill-color': ['coalesce', ['get', 'fill'], '#38bdf8'],
          'fill-opacity': ['coalesce', ['get', 'fill_opacity'], 0.28],
        },
      }, beforeId);
    }
    if (!map.getLayer(LR_FLOW_ID)) {
      map.addLayer({
        id: LR_FLOW_ID,
        type: 'line',
        source: LR_SRC_ID,
        filter: ['==', ['get', 'kind'], 'flow'],
        layout: { visibility: showFlow ? 'visible' : 'none' },
        paint: { 'line-color': '#38bdf8', 'line-width': 2.0, 'line-dasharray': [2, 2], 'line-opacity': 0.88 },
      });
    } else {
      map.setLayoutProperty(LR_FLOW_ID, 'visibility', showFlow ? 'visible' : 'none');
    }
    if (!map.getLayer(LR_PIN_ID)) {
      map.addLayer({
        id: LR_PIN_ID,
        type: 'circle',
        source: LR_SRC_ID,
        filter: ['==', ['get', 'kind'], 'gauge'],
        paint: {
          'circle-radius': 8.5,
          'circle-color': ['coalesce', ['get', 'color'], '#38bdf8'],
          'circle-stroke-color': '#ffffff',
          'circle-stroke-width': 2,
        },
      });
    }
    if (!map.getLayer(LR_LBL_ID)) {
      map.addLayer({
        id: LR_LBL_ID,
        type: 'symbol',
        source: LR_SRC_ID,
        filter: ['==', ['get', 'kind'], 'gauge'],
        layout: {
          'text-field': ['coalesce', ['get', 'label'], ''],
          'text-size': 9.5,
          'text-allow-overlap': true,
        },
        paint: { 'text-color': '#ffffff', 'text-halo-color': '#0f172a', 'text-halo-width': 1 },
      });
    }
    if (mapBound !== map) {
      mapBound = map;
      map.on('styledata', () => {
        if (enabled && lastPayload?.geojson && !map.getSource(LR_SRC_ID)) {
          drawOverlay(lastPayload.geojson);
        }
      });
      map.on('click', LR_PIN_ID, (ev) => {
        const f = ev.features?.[0];
        if (f?.properties) showFeaturePopup(ev, f.properties, 'gauge');
      });
      map.on('click', LR_FILL_ID, (ev) => {
        // Don't double-trigger if user clicked directly on a gauge pin.
        const pinHits = map.queryRenderedFeatures?.(ev.point, { layers: [LR_PIN_ID] }) || [];
        if (pinHits.length) return;
        const f = ev.features?.[0];
        if (f?.properties) showFeaturePopup(ev, f.properties, 'flood');
      });
      for (const lid of [LR_PIN_ID, LR_FILL_ID]) {
        map.on('mouseenter', lid, () => { if (map.getCanvas?.()) map.getCanvas().style.cursor = 'pointer'; });
        map.on('mouseleave', lid, () => { if (map.getCanvas?.()) map.getCanvas().style.cursor = ''; });
      }
    }
  }

  function renderThreshPills() {
    threshHost.innerHTML = '<span title="Minimum rainfall cutoff (includes all gauges at or above this level)">Min:</span>';
    const opts = THRESH_OPTIONS[metric] || THRESH_OPTIONS['1h'];
    if (!opts.some((o) => o.val === minMm)) minMm = opts[1].val;
    opts.forEach((o) => {
      const b = document.createElement('button');
      b.type = 'button';
      b.textContent = o.label;
      if (o.tip) b.title = o.tip;
      b.setAttribute('aria-pressed', String(o.val === minMm));
      b.addEventListener('click', () => {
        minMm = o.val;
        window.__selangorLiveRunoff = {
    getState: () => ({ enabled, metric, minMm }),
  };

  renderThreshPills();
        if (enabled) void fetchRunoff();
      });
      threshHost.appendChild(b);
    });
  }

  async function refreshLiveBadge() {
    try {
      const res = await fetch('/full/api/live-rain-runoff?metric=1h&min_mm=11&count_only=1', { cache: 'no-store' });
      if (!res.ok) return;
      const d = await res.json();
      const cnt = Number(d?.badge_count_1h_mod || 0);
      const heavy = Number(d?.badge_count_1h_heavy || 0);
      badgeEl.textContent = String(cnt);
      badgeEl.classList.toggle('hot', heavy > 0 || cnt >= 4);
      liveBtn.title = cnt > 0
        ? `${cnt} JPS rain gauge(s) currently ≥11 mm/hr (${heavy} Heavy ≥31 mm/hr). Click to view merged 30m DEM runoff.`
        : 'No JPS gauges ≥11 mm/hr right now (click to view ≥5 mm/hr or Today Total runoff).';
    } catch {}
  }

  async function fetchRunoff() {
    summaryEl.textContent = 'Computing live 30m DEM runoff across active JPS rain gauges…';
    try {
      const url = `/full/api/live-rain-runoff?metric=${encodeURIComponent(metric)}&min_mm=${encodeURIComponent(minMm)}`;
      const res = await fetch(url, { cache: 'no-store' });
      if (!res.ok) throw new Error('HTTP ' + res.status);
      const data = await res.json();
      lastPayload = data;
      updatedEl.textContent = `Updated: ${data.updated_myt || '—'}`;

      if (!data.active_gauge_count) {
        clearLayers();
        listEl.innerHTML = '';
        summaryEl.innerHTML =
          `<strong>No live JPS gauges ≥ ${minMm} ${data.unit || 'mm'}</strong> right now.<br>` +
          `<span style="color:#94a3b8;font-size:10.5px;">Try switching to <strong>${metric === 'today' ? 'All (≥10mm)' : 'All (≥5)'}</strong> or <strong>${metric === 'today' ? 'Last 1h' : 'Today Total'}</strong> to inspect other rainfall.</span>`;
        zoomBtn.disabled = true;
        return;
      }

      zoomBtn.disabled = false;
      drawOverlay(data.geojson);
      window.dispatchEvent(new CustomEvent('selangor:live-runoff-updated', { detail: { enabled, metric, minMm } }));

      const mergeTxt = data.merged_basins > 0
        ? ` · <strong style="color:#fcd34d;">${data.merged_basins} merged valley(s)</strong>`
        : '';
      summaryEl.innerHTML =
        `<strong>Risk: <span class="lr-risk-${data.overall_risk}">${data.overall_risk}</span></strong> · ` +
        `<strong>${data.active_gauge_count}</strong> live gauge${data.active_gauge_count > 1 ? 's' : ''} ` +
        `(${data.cluster_count} zone${data.cluster_count > 1 ? 's' : ''})<br>` +
        `Terrain spread: <strong>~${data.total_area_km2} km²</strong>${mergeTxt}`;

      listEl.innerHTML = '';
      (data.top_gauges || []).forEach((g) => {
        const row = document.createElement('div');
        row.className = 'lr-item';
        row.innerHTML =
          `<div style="min-width:0;"><div class="lr-item-name">${g.name}</div><div class="lr-item-dist">${g.district} · ${g.jps_category}</div></div>` +
          `<div class="lr-item-val lr-risk-${g.risk_level}">${g.value_mm} ${data.unit}</div>`;
        row.addEventListener('click', () => {
          const map = getMap();
          if (map?.easeTo) map.easeTo({ center: [g.lon, g.lat], zoom: Math.max(map.getZoom(), 11.8), duration: 650 });
        });
        listEl.appendChild(row);
      });
    } catch {
      summaryEl.textContent = 'Could not load live JPS runoff — check local dashboard server.';
    }
  }

  function zoomToActive() {
    const map = getMap();
    const gauges = lastPayload?.top_gauges || [];
    if (!map || !gauges.length) return;
    if (gauges.length === 1) {
      map.easeTo?.({ center: [gauges[0].lon, gauges[0].lat], zoom: 12.0, duration: 700 });
      return;
    }
    let minLon = Infinity, maxLon = -Infinity, minLat = Infinity, maxLat = -Infinity;
    for (const g of gauges) {
      if (g.lon < minLon) minLon = g.lon;
      if (g.lon > maxLon) maxLon = g.lon;
      if (g.lat < minLat) minLat = g.lat;
      if (g.lat > maxLat) maxLat = g.lat;
    }
    map.fitBounds?.([[minLon - 0.04, minLat - 0.04], [maxLon + 0.04, maxLat + 0.04]], {
      padding: { top: 60, bottom: 90, left: 260, right: 260 },
      maxZoom: 12.2,
      duration: 750,
    });
  }

  // Draggable Live Rain Runoff card with persisted viewport-clamped position.
  function applyPos(pos) {
    if (!pos) return;
    const r = card.getBoundingClientRect();
    const left = Math.round(Math.max(8, Math.min(window.innerWidth - (r.width || 340) - 8, pos.left)));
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

  const headEl = card.querySelector('.lr-head');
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
      if (customPos) {
        try { localStorage.setItem(POS_KEY, JSON.stringify(customPos)); } catch {}
      }
    };
    headEl.addEventListener('pointerup', endDrag);
    headEl.addEventListener('pointercancel', endDrag);
  }

  function setEnabled(next) {
    enabled = Boolean(next);
    liveBtn.setAttribute('aria-pressed', String(enabled));
    card.hidden = !enabled;
    if (!enabled) {
      if (autoTimer) { clearInterval(autoTimer); autoTimer = null; }
      clearLayers();
      return;
    }
    if (customPos) applyPos(customPos);
    void fetchRunoff();
    if (!autoTimer) {
      autoTimer = setInterval(() => {
        if (enabled && !document.hidden) void fetchRunoff();
      }, 60_000);
    }
  }

  liveBtn.addEventListener('click', () => setEnabled(!enabled));
  closeBtn.addEventListener('click', () => setEnabled(false));
  refreshBtn.addEventListener('click', () => void fetchRunoff());
  zoomBtn.addEventListener('click', zoomToActive);
  flowChk.addEventListener('change', () => {
    showFlow = Boolean(flowChk.checked);
    const map = getMap();
    if (map?.getLayer?.(LR_FLOW_ID)) {
      map.setLayoutProperty(LR_FLOW_ID, 'visibility', showFlow ? 'visible' : 'none');
    }
  });

  metricBtns.forEach((btn) => {
    btn.addEventListener('click', () => {
      metric = btn.dataset.lrMetric;
      metricBtns.forEach((b) => b.setAttribute('aria-pressed', String(b === btn)));
      window.__selangorLiveRunoff = {
    getState: () => ({ enabled, metric, minMm }),
  };

  renderThreshPills();
      if (enabled) void fetchRunoff();
    });
  });

  // Wire front-page [Simulate Rain] button directly to forecast_bar.js's simulator!
  simFrontBtn.addEventListener('click', () => {
    window.__selangorRainSim?.toggle?.();
  });
  function syncSimBtn(detail) {
    const st = detail || window.__selangorRainSim?.getState?.();
    if (!st) return;
    const active = Boolean(st.open || st.activeDemo || (st.spotCount || 0) > 0);
    simFrontBtn.setAttribute('aria-pressed', String(active));
    if ((st.spotCount || 0) > 0) {
      simBadgeEl.hidden = false;
      simBadgeEl.textContent = String(st.spotCount);
    } else {
      simBadgeEl.hidden = true;
    }
  }
  window.addEventListener('selangor:rain-sim-state', (ev) => syncSimBtn(ev.detail));

  window.__selangorLiveRunoff = {
    getState: () => ({ enabled, metric, minMm }),
  };

  renderThreshPills();
  void refreshLiveBadge();
  setInterval(() => { if (!document.hidden) void refreshLiveBadge(); }, 60_000);
  setTimeout(() => syncSimBtn(), 500);
})();
