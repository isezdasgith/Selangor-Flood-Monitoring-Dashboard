// Bottom Flood Outlook time-horizon bar (Now / +1h / +3h / +6h) + Multi-Point Interactive Rainfall Simulator
// (combines live JPS rain, 7-day ground wetness, nearby live rivers, D8 downhill routing & 30m Copernicus DEM).
(() => {
  if (document.getElementById('selangor-flood-outlook-bar')) return;

  const SIM_SOURCE_ID = 'selangor-rain-sim-src';
  const SIM_FILL_LAYER_ID = 'selangor-rain-sim-fill';
  const SIM_FLOW_LAYER_ID = 'selangor-rain-sim-flow';
  const SIM_PIN_LAYER_ID = 'selangor-rain-sim-pin';
  const SIM_LABEL_LAYER_ID = 'selangor-rain-sim-label';

  const style = document.createElement('style');
  style.id = 'selangor-flood-outlook-style';
  style.textContent = `
    #selangor-flood-outlook-bar {
      position: fixed;
      left: 50%;
      bottom: max(5.2rem, calc(env(safe-area-inset-bottom) + 5.2rem));
      transform: translateX(-50%);
      z-index: 42;
      display: flex;
      align-items: center;
      gap: 6px;
      padding: 6px 12px;
      border-radius: 10px;
      border: 1px solid #3c536a;
      background: rgba(16, 24, 35, 0.92);
      backdrop-filter: blur(8px);
      color: #e6eff8;
      font: 12px/1.3 system-ui, -apple-system, sans-serif;
      box-shadow: 0 10px 28px rgba(0, 0, 0, 0.48);
      white-space: nowrap;
      max-width: calc(100vw - 24px);
      overflow-x: auto;
    }
    #selangor-flood-outlook-bar[hidden],
    #selangor-rain-sim-card[hidden],
    #selangor-rain-pick-toast[hidden],
    #selangor-accuracy-card[hidden] { display: none !important; }
    #selangor-flood-outlook-bar button.outlook-acc-btn {
      margin-left: 4px;
      border-color: #2c6e68;
      background: #102a2a;
      color: #5eead4;
      font-size: 11px;
      padding: 4px 8px;
    }
    #selangor-flood-outlook-bar button.outlook-acc-btn:hover {
      background: #163b3b;
      border-color: #2dd4bf;
    }
    #selangor-flood-outlook-bar button.outlook-acc-btn[aria-pressed="true"] {
      background: #0f766e;
      border-color: #5eead4;
      color: #ffffff;
    }
    #selangor-accuracy-card {
      position: fixed;
      left: 50%;
      bottom: max(8.3rem, calc(env(safe-area-inset-bottom) + 8.3rem));
      transform: translateX(-50%);
      z-index: 46;
      width: min(28rem, calc(100vw - 24px));
      padding: 10px 12px;
      border-radius: 10px;
      border: 1px solid rgba(45, 212, 191, 0.45);
      background: rgba(13, 21, 33, 0.96);
      backdrop-filter: blur(10px);
      color: #e6eff8;
      font: 11px/1.4 system-ui, -apple-system, sans-serif;
      box-shadow: 0 12px 32px rgba(0, 0, 0, 0.58);
      display: flex;
      flex-direction: column;
      gap: 8px;
    }
    .acc-head { display: flex; justify-content: space-between; align-items: center; gap: 8px; }
    .acc-head strong { font-size: 12px; color: #f8fafc; }
    .acc-head button { border: 1px solid #3c536a; background: #1c2b3c; color: #cbd5e1; border-radius: 5px; padding: 2px 7px; font-size: 10.5px; cursor: pointer; }
    .acc-tide-box {
      padding: 6px 8px;
      border-radius: 7px;
      background: rgba(15, 118, 110, 0.16);
      border: 1px solid rgba(45, 212, 191, 0.35);
      font-size: 10.8px;
      color: #ccfbf1;
    }
    .acc-tbl { width: 100%; border-collapse: collapse; font-size: 10.5px; }
    .acc-tbl th { text-align: left; color: #94a3b8; font-weight: 600; padding: 3px 4px; border-bottom: 1px solid #263547; }
    .acc-tbl td { padding: 4px 4px; border-bottom: 1px solid rgba(51, 65, 85, 0.45); color: #e2e8f0; }
    .acc-good { color: #34d399; font-weight: 700; }
    .acc-note { font-size: 9.8px; color: #94a3b8; line-height: 1.35; }
    #selangor-flood-outlook-bar .outlook-label {
      color: #c2d4e6;
      font-weight: 600;
      margin-right: 2px;
    }
    #selangor-flood-outlook-bar button {
      border: 1px solid #415870;
      border-radius: 6px;
      background: #1c2b3c;
      color: #d7e4f2;
      font: inherit;
      font-weight: 600;
      padding: 4px 10px;
      cursor: pointer;
      transition: background 120ms ease, border-color 120ms ease;
    }
    #selangor-flood-outlook-bar button:hover {
      background: #273c54;
      border-color: #668db3;
    }
    #selangor-flood-outlook-bar button[aria-pressed="true"] {
      background: #2563eb;
      border-color: #60a5fa;
      color: #ffffff;
    }
    #selangor-flood-outlook-bar button.outlook-demo-btn {
      margin-left: 4px;
      border-color: #8a6532;
      background: #2d2111;
      color: #fde68a;
    }
    #selangor-flood-outlook-bar button.outlook-demo-btn:hover {
      background: #423018;
      border-color: #f59e0b;
    }
    #selangor-flood-outlook-bar button.outlook-demo-btn[aria-pressed="true"] {
      background: #d97706;
      border-color: #fcd34d;
      color: #ffffff;
    }
    #selangor-flood-outlook-bar button:disabled {
      opacity: 0.65;
      cursor: wait;
    }
    #selangor-flood-outlook-bar .outlook-note {
      color: #93abc2;
      font-size: 11px;
      margin-left: 4px;
    }
    #selangor-rain-sim-card {
      position: fixed;
      left: 50%;
      bottom: max(5.3rem, calc(env(safe-area-inset-bottom) + 5.3rem));
      transform: translateX(-50%);
      z-index: 44;
      width: min(26.5rem, calc(100vw - 24px));
      padding: 10px 12px;
      border-radius: 10px;
      border: 1px solid rgba(245, 158, 11, 0.45);
      background: rgba(15, 23, 35, 0.95);
      backdrop-filter: blur(10px);
      color: #e6eff8;
      font: 11.5px/1.4 system-ui, -apple-system, sans-serif;
      box-shadow: 0 12px 32px rgba(0, 0, 0, 0.56);
      display: flex;
      flex-direction: column;
      gap: 7px;
    }
    .rsim-head {
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 8px;
      cursor: grab;
      user-select: none;
      -webkit-user-select: none;
      touch-action: none;
    }
    .rsim-head:active { cursor: grabbing; }
    .rsim-head strong { font-size: 12px; color: #fef3c7; }
    .rsim-head button {
      border: 1px solid #475569;
      border-radius: 5px;
      background: #1e293b;
      color: #cbd5e1;
      padding: 2px 7px;
      cursor: pointer;
      font: 11px/1.3 system-ui, sans-serif;
    }
    .rsim-actions {
      display: flex;
      gap: 6px;
      flex-wrap: wrap;
    }
    .rsim-actions button {
      border: 1px solid #415870;
      border-radius: 6px;
      background: #1c2b3c;
      color: #e2e8f0;
      padding: 4px 9px;
      font: 11px/1.3 system-ui, sans-serif;
      font-weight: 600;
      cursor: pointer;
    }
    .rsim-actions button.primary {
      background: #0f766e;
      border-color: #5eead4;
      color: #ffffff;
    }
    .rsim-actions button.primary[aria-pressed="true"] {
      background: #d97706;
      border-color: #fcd34d;
    }
    .rsim-actions button.demo-city[aria-pressed="true"] {
      background: #2563eb;
      border-color: #60a5fa;
      color: #ffffff;
    }
    .rsim-spots {
      display: flex;
      flex-wrap: wrap;
      gap: 5px;
      max-height: 4.5rem;
      overflow-y: auto;
    }
    .rsim-spots:empty { display: none; }
    .rsim-chip {
      display: inline-flex;
      align-items: center;
      gap: 4px;
      padding: 2px 7px;
      border-radius: 999px;
      border: 1px solid #475569;
      background: #1e293b;
      color: #e2e8f0;
      font-size: 10.5px;
      cursor: pointer;
    }
    .rsim-chip.active {
      border-color: #fcd34d;
      background: #423018;
      color: #fef3c7;
    }
    .rsim-chip .rm {
      color: #94a3b8;
      font-weight: 700;
      margin-left: 2px;
      padding: 0 2px;
    }
    .rsim-chip .rm:hover { color: #f87171; }
    .rsim-row {
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 8px;
    }
    .rsim-row input[type="range"] {
      flex: 1;
      accent-color: #f59e0b;
      cursor: pointer;
    }
    .rsim-row select {
      background: #1e293b;
      color: #f1f5f9;
      border: 1px solid #475569;
      border-radius: 5px;
      padding: 2px 6px;
      font: 11px/1.3 system-ui, sans-serif;
    }
    .rsim-presets {
      display: flex;
      gap: 5px;
      flex-wrap: wrap;
    }
    .rsim-presets button {
      border: 1px solid #334155;
      border-radius: 999px;
      background: #162230;
      color: #cbd5e1;
      padding: 2px 8px;
      font: 10.5px/1.3 system-ui, sans-serif;
      cursor: pointer;
    }
    .rsim-presets button:hover { border-color: #f59e0b; color: #fef3c7; }
    .rsim-status {
      padding: 6px 8px;
      border-radius: 6px;
      background: rgba(30, 41, 59, 0.78);
      border: 1px solid #334155;
      font-size: 11px;
      color: #cbd5e1;
      line-height: 1.45;
    }
    .rsim-status strong { color: #f8fafc; }
    .rsim-risk-Critical { color: #f87171 !important; }
    .rsim-risk-High { color: #fb923c !important; }
    .rsim-risk-Elevated { color: #facc15 !important; }
    .rsim-risk-Low { color: #5eead4 !important; }
    #selangor-rain-pick-toast {
      position: fixed;
      top: 4.2rem;
      left: 50%;
      transform: translateX(-50%);
      z-index: 1050;
      padding: 7px 14px;
      border-radius: 999px;
      border: 1px solid #fcd34d;
      background: rgba(120, 53, 15, 0.94);
      color: #fffbeb;
      font: 12px/1.3 system-ui, sans-serif;
      font-weight: 600;
      box-shadow: 0 8px 24px rgba(0, 0, 0, 0.45);
    }
    @media (max-width: 720px) {
      #selangor-flood-outlook-bar { left: 50%; bottom: 56px; padding: 5px 8px; gap: 4px; font-size: 11px; }
      #selangor-flood-outlook-bar .outlook-note { display: none; }
      #selangor-rain-sim-card { left: 50%; bottom: 102px; }
    }
  `;
  (document.head || document.documentElement).appendChild(style);

  const bar = document.createElement('div');
  bar.id = 'selangor-flood-outlook-bar';
  bar.setAttribute('role', 'region');
  bar.setAttribute('aria-label', 'Flood risk outlook horizon');
  bar.hidden = true;

  const label = document.createElement('span');
  label.className = 'outlook-label';
  label.textContent = 'Flood Outlook:';
  bar.append(label);

  const horizons = [
    { value: 0, text: 'Now' },
    { value: 1, text: '+1h' },
    { value: 3, text: '+3h' },
    { value: 6, text: '+6h' },
  ];
  let activeHorizon = 3;
  let activeDemo = false;
  let simOpen = false;
  let pickingSpot = false;
  let placedSpots = []; // [{ lon, lat, rain }]
  let selectedIdx = -1;
  let lastSimGeoJson = null;
  let simDebounce = null;
  let mapBoundForSim = null;
  let activeClickHandler = null;
  const buttons = new Map();

  function getMap() {
    return window.__selangorDashboardViz?.getMap?.() || null;
  }

  function findSimInsertBefore(map) {
    const layers = map?.getStyle?.()?.layers || [];
    const prefixes = [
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

  function clearSimOverlay() {
    const map = getMap();
    lastSimGeoJson = null;
    if (!map) return;
    try {
      for (const lid of [SIM_LABEL_LAYER_ID, SIM_PIN_LAYER_ID, SIM_FLOW_LAYER_ID, SIM_FILL_LAYER_ID]) {
        if (map.getLayer?.(lid)) map.removeLayer(lid);
      }
      if (map.getSource?.(SIM_SOURCE_ID)) map.removeSource(SIM_SOURCE_ID);
    } catch {}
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

  function drawSimOverlay(fc) {
    const map = getMap();
    if (!map || !fc) return;
    lastSimGeoJson = fc;
    if (!isStyleReady(map)) return;
    try {
      if (!map.getSource(SIM_SOURCE_ID)) {
        map.addSource(SIM_SOURCE_ID, { type: 'geojson', data: fc });
      } else {
        map.getSource(SIM_SOURCE_ID).setData(fc);
      }
    } catch {
      return;
    }
    const beforeId = findSimInsertBefore(map);
    if (!map.getLayer(SIM_FILL_LAYER_ID)) {
      map.addLayer(
        {
          id: SIM_FILL_LAYER_ID,
          type: 'fill',
          source: SIM_SOURCE_ID,
          filter: ['==', ['get', 'kind'], 'flood'],
          paint: {
            'fill-color': ['coalesce', ['get', 'fill'], '#f97316'],
            'fill-opacity': ['coalesce', ['get', 'fill_opacity'], 0.25],
          },
        },
        beforeId,
      );
    }
    if (!map.getLayer(SIM_FLOW_LAYER_ID)) {
      map.addLayer({
        id: SIM_FLOW_LAYER_ID,
        type: 'line',
        source: SIM_SOURCE_ID,
        filter: ['==', ['get', 'kind'], 'flow'],
        paint: {
          'line-color': '#38bdf8',
          'line-width': 2.2,
          'line-dasharray': [2, 2],
          'line-opacity': 0.9,
        },
      });
    }
    if (!map.getLayer(SIM_PIN_LAYER_ID)) {
      map.addLayer({
        id: SIM_PIN_LAYER_ID,
        type: 'circle',
        source: SIM_SOURCE_ID,
        filter: ['==', ['get', 'kind'], 'center'],
        paint: {
          'circle-radius': 9,
          'circle-color': ['coalesce', ['get', 'color'], '#f97316'],
          'circle-stroke-color': '#ffffff',
          'circle-stroke-width': 2.2,
        },
      });
    }
    if (!map.getLayer(SIM_LABEL_LAYER_ID)) {
      map.addLayer({
        id: SIM_LABEL_LAYER_ID,
        type: 'symbol',
        source: SIM_SOURCE_ID,
        filter: ['==', ['get', 'kind'], 'center'],
        layout: {
          'text-field': ['coalesce', ['get', 'label'], ''],
          'text-size': 11,
          'text-allow-overlap': true,
        },
        paint: {
          'text-color': '#ffffff',
          'text-halo-color': '#0f172a',
          'text-halo-width': 1,
        },
      });
    }
    if (mapBoundForSim !== map) {
      mapBoundForSim = map;
      map.on('styledata', () => {
        if (lastSimGeoJson && !map.getSource(SIM_SOURCE_ID)) {
          drawSimOverlay(lastSimGeoJson);
        }
      });
    }
  }

  function notifySimState() {
    window.dispatchEvent(new CustomEvent('selangor:rain-sim-state', {
      detail: { open: simOpen, activeDemo, spotCount: placedSpots.length },
    }));
  }

  let lastCountHorizon = null;
  let lastCountSummary = null; // { rain, tide }

  function applyZoneCountNote(summary) {
    if (!note || !summary) return;
    const rain = summary.rain || 0;
    const tide = summary.tide || 0;
    if (rain === 0 && tide === 0) {
      note.textContent = '· All clear (0 active zones)';
      note.style.color = '#34d399';
      note.title = 'No active rain-flood or coastal high-tide alerts.';
    } else if (rain === 0 && tide > 0) {
      note.textContent = `· 0 rain floods · ${tide} coastal high-tide (dry)`;
      note.style.color = '#38bdf8';
      note.title = 'Blue dots are coastal sluice gates raised by Port Klang ocean high tide with no local rain (not rain flooding). Click Accuracy & Tide to view high-tide times.';
    } else if (rain > 0 && tide > 0) {
      note.textContent = `· ${rain} flood zone${rain === 1 ? '' : 's'} · ${tide} high-tide (dry)`;
      note.style.color = '#fbbf24';
      note.title = 'Yellow/orange/red zones are active rain or river flood alerts; cyan/blue dots are dry coastal ocean high-tide alerts.';
    } else {
      note.textContent = `· ${rain} active flood zone${rain === 1 ? '' : 's'}`;
      note.style.color = '#fbbf24';
      note.title = 'Active rain or rising-river flood zones.';
    }
  }

  async function refreshZoneCount(h) {
    try {
      const res = await fetch(`/map/flood-forecast-stations.geojson?horizon=${encodeURIComponent(h)}`, { cache: 'no-store' });
      if (!res.ok) return;
      const gj = await res.json();
      const feats = Array.isArray(gj?.features) ? gj.features : [];
      let rain = 0;
      let tide = 0;
      for (const f of feats) {
        if (f?.properties?.dry_tidal) tide += 1;
        else rain += 1;
      }
      lastCountHorizon = Number(h);
      lastCountSummary = { rain, tide };
      if (Number(h) === activeHorizon && note && placedSpots.length === 0) {
        applyZoneCountNote(lastCountSummary);
      }
    } catch {}
  }

  function renderActive(horizon, demo = activeDemo) {
    activeHorizon = Number(horizon);
    activeDemo = Boolean(demo);
    for (const [val, btn] of buttons.entries()) {
      btn.setAttribute('aria-pressed', String(val === activeHorizon));
    }
    if (note) {
      if (placedSpots.length > 0) {
        note.textContent = `· ${placedSpots.length} rain spot${placedSpots.length > 1 ? 's' : ''}`;
        note.style.color = '#fde68a';
        note.title = '';
      } else if (lastCountHorizon === activeHorizon && lastCountSummary !== null) {
        applyZoneCountNote(lastCountSummary);
      } else {
        note.textContent = '· Tide-aware ML v2';
        note.style.color = '#93abc2';
        note.title = '';
        void refreshZoneCount(activeHorizon);
      }
    }
    notifySimState();
  }

  async function applyForecast(h, demo) {
    const bridge = window.__selangorDashboardViz;
    if (!bridge?.setFloodForecast) return;
    lastCountHorizon = null;
    renderActive(h, demo);
    for (const b of buttons.values()) b.disabled = true;
    note.textContent = '· Updating…';
    note.style.color = '#93abc2';
    try {
      await bridge.setFloodForecast(true, h, demo);
      if (placedSpots.length > 0) void runMultiSimulation();
      renderActive(h, demo);
      void refreshZoneCount(h);
    } catch {
      note.textContent = '· Refresh failed';
      note.style.color = '#fca5a5';
    } finally {
      for (const b of buttons.values()) b.disabled = false;
    }
  }

  for (const h of horizons) {
    const btn = document.createElement('button');
    btn.type = 'button';
    btn.textContent = h.text;
    btn.setAttribute('aria-pressed', String(h.value === activeHorizon));
    btn.addEventListener('click', () => void applyForecast(h.value, activeDemo));
    buttons.set(h.value, btn);
    bar.append(btn);
  }

  const accBtn = document.createElement('button');
  accBtn.type = 'button';
  accBtn.className = 'outlook-acc-btn';
  accBtn.setAttribute('aria-pressed', 'false');
  accBtn.textContent = 'Accuracy & Tide';
  accBtn.title = 'View Port Klang live tide status and verified chronological holdout forecast accuracy';
  bar.append(accBtn);

  const note = document.createElement('span');
  note.className = 'outlook-note';
  note.textContent = '· Tide-aware ML v2';
  bar.append(note);

  const accCard = document.createElement('div');
  accCard.id = 'selangor-accuracy-card';
  accCard.hidden = true;
  accCard.innerHTML = `
    <div class="acc-head">
      <strong>Forecast Verification &amp; Port Klang Tide</strong>
      <button type="button" data-acc-close>Close</button>
    </div>
    <div class="acc-tide-box" data-acc-tide>Loading live Port Klang tide…</div>
    <div data-acc-body style="color:#94a3b8;font-size:10.5px;">Loading holdout verification metrics…</div>
    <div class="acc-note">Evaluated on a strict 25% chronological holdout of live Selangor PostGIS JPS readings (no test leakage). Coastal gauges are auto-coupled to Port Klang sea level to suppress dry high-tide false alarms.</div>
  `;

  const simCard = document.createElement('div');
  simCard.id = 'selangor-rain-sim-card';
  simCard.hidden = true;
  simCard.innerHTML = `
    <div class="rsim-head" title="Drag to move Rainfall Simulator">
      <strong><span style="color:#94a3b8;margin-right:4px;">⋮⋮</span>Multi-Spot Rainfall Simulator (Live JPS + 30m DEM)</strong>
      <button type="button" data-rsim-close>Close</button>
    </div>
    <div class="rsim-actions">
      <button type="button" class="primary" data-rsim-pick aria-pressed="false">+ Add rain spot</button>
      <button type="button" data-rsim-clear>Clear all</button>
    </div>
    <div class="rsim-spots" data-rsim-spots></div>
    <div class="rsim-row">
      <span data-rsim-lbl>Selected rain: <strong data-rsim-val>+45 mm/hr</strong> <span data-rsim-cat style="color:#93c5fd;font-size:10.5px;">(JPS Heavy)</span></span>
      <input type="range" min="0" max="100" step="1" value="45" data-rsim-slider aria-label="Simulated rainfall mm per hour">
    </div>
    <div class="rsim-presets" title="Official Public InfoBanjir / JPS Selangor hourly rainfall intensity scale">
      <button type="button" data-preset="5" title="JPS Light: 1–10 mm/h">Light · 5</button>
      <button type="button" data-preset="20" title="JPS Moderate: 11–30 mm/h">Moderate · 20</button>
      <button type="button" data-preset="45" title="JPS Heavy: 31–60 mm/h">Heavy · 45</button>
      <button type="button" data-preset="75" title="JPS Very Heavy: >60 mm/h">Very Heavy · 75</button>
    </div>
    <div class="rsim-row">
      <span>Ground wetness:</span>
      <select data-rsim-wetness aria-label="Ground wetness condition">
        <option value="live" selected>Live from JPS (real 7d)</option>
        <option value="dry">Dry ground</option>
        <option value="moist">Moist ground</option>
        <option value="wet">Wet ground</option>
        <option value="saturated">Saturated (soaked)</option>
      </select>
    </div>
    <div class="rsim-status" data-rsim-status>
      Click <strong>+ Add rain spot</strong> to drop 1 or multiple rainfall points anywhere in Selangor. Hilltop rain automatically drains downhill (cyan line) into real valleys, and nearby spots merge!
    </div>
  `;

  const pickToast = document.createElement('div');
  pickToast.id = 'selangor-rain-pick-toast';
  pickToast.hidden = true;
  pickToast.textContent = 'Click anywhere on the map to add a rain spot (click Done or press Esc to stop)';

  (document.body || document.documentElement).append(bar, simCard, accCard, pickToast);

  const accTideEl = accCard.querySelector('[data-acc-tide]');
  const accBodyEl = accCard.querySelector('[data-acc-body]');
  const accCloseBtn = accCard.querySelector('[data-acc-close]');
  let accOpen = false;

  async function refreshAccuracyCard() {
    try {
      const res = await fetch('/full/api/forecast-accuracy', { cache: 'no-store' });
      if (!res.ok) throw new Error('HTTP ' + res.status);
      const data = await res.json();
      const td = data?.tide || {};
      const md = data?.model || {};
      if (td.ready) {
        const king = td.is_king_tide ? ' · <strong style="color:#fbbf24;">King Tide Watch</strong>' : '';
        const nh = td.next_high ? `Next High: <strong>${td.next_high.time_myt}</strong> (${td.next_high.height_m >= 0 ? '+' : ''}${td.next_high.height_m.toFixed(2)} m)` : '';
        const nl = td.next_low ? `Next Low: ${td.next_low.time_myt} (${td.next_low.height_m >= 0 ? '+' : ''}${td.next_low.height_m.toFixed(2)} m)` : '';
        accTideEl.innerHTML =
          `<strong>Port Klang Tide:</strong> ${td.state} (${td.height_m >= 0 ? '+' : ''}${td.height_m.toFixed(2)} m MSL, ${td.rate_m_hr >= 0 ? '+' : ''}${td.rate_m_hr.toFixed(2)} m/h)${king}<br>` +
          `<span style="color:#99f6e4;">${nh}${nh && nl ? ' · ' : ''}${nl} · ${md.tidal_station_count || 0} Selangor gauges tide-coupled</span>`;
      } else {
        accTideEl.textContent = 'Port Klang live tide feed unavailable — using cached harmonic fallback.';
      }
      const hs = md.horizons || {};
      const rows = ['1', '3', '6'].filter((k) => hs[k]).map((k) => {
        const h = hs[k];
        const nc = h.new_crossings || {};
        const precStr = nc.precision != null ? `${Math.round(nc.precision * 100)}% / ${Math.round(nc.recall * 100)}%` : '—';
        return (
          `<tr>` +
          `<td><strong>+${k}h</strong></td>` +
          `<td><strong>${h.model_rmse_cm} cm</strong> <span style="color:#94a3b8;">(vs ${h.persist_rmse_cm})</span></td>` +
          `<td class="acc-good">+${h.skill_pct}%</td>` +
          `<td>${h.tidal_rmse_cm} / ${h.inland_rmse_cm} cm</td>` +
          `<td>${precStr}</td>` +
          `</tr>`
        );
      }).join('');
      accBodyEl.innerHTML = rows
        ? `<table class="acc-tbl"><thead><tr><th>Lead</th><th>RMSE (All)</th><th>Skill</th><th>Tidal / Inland</th><th>Alert P / R</th></tr></thead><tbody>${rows}</tbody></table>` +
          `<div style="margin-top:4px;font-size:9.8px;color:#94a3b8;">Trained: ${md.trained_at_myt || '—'} · Test samples: ${hs['1']?.test_samples?.toLocaleString() || '—'} (+1h)</div>`
        : '<div style="color:#fca5a5;">Model verification metrics unavailable.</div>';
    } catch {
      accBodyEl.textContent = 'Could not load forecast verification metrics.';
    }
  }

  function setAccOpen(next) {
    accOpen = Boolean(next);
    accBtn.setAttribute('aria-pressed', String(accOpen));
    accCard.hidden = !accOpen;
    if (accOpen) void refreshAccuracyCard();
  }
  accBtn.addEventListener('click', () => setAccOpen(!accOpen));
  accCloseBtn.addEventListener('click', () => setAccOpen(false));

  const pickBtn = simCard.querySelector('[data-rsim-pick]');
  const clearBtn = simCard.querySelector('[data-rsim-clear]');
  const closeBtn = simCard.querySelector('[data-rsim-close]');
  const spotsHost = simCard.querySelector('[data-rsim-spots]');
  const slider = simCard.querySelector('[data-rsim-slider]');
  const valLabel = simCard.querySelector('[data-rsim-val]');
  const catLabel = simCard.querySelector('[data-rsim-cat]');
  const wetnessSel = simCard.querySelector('[data-rsim-wetness]');
  const statusBox = simCard.querySelector('[data-rsim-status]');

  function jpsRainTag(mm) {
    const v = Number(mm) || 0;
    if (v <= 0) return 'No rain';
    if (v <= 10) return 'JPS Light: 1–10';
    if (v <= 30) return 'JPS Moderate: 11–30';
    if (v <= 60) return 'JPS Heavy: 31–60';
    return 'JPS Very Heavy: >60';
  }

  function updateSliderReadout(val) {
    const v = Number(val) || 0;
    valLabel.textContent = `+${v} mm/hr`;
    if (catLabel) catLabel.textContent = `(${jpsRainTag(v)})`;
  }
  updateSliderReadout(slider.value);

  function stopPicking() {
    pickingSpot = false;
    pickToast.hidden = true;
    pickBtn.setAttribute('aria-pressed', 'false');
    pickBtn.textContent = '+ Add rain spot';
    const map = getMap();
    if (map && activeClickHandler) {
      map.off('click', activeClickHandler);
      activeClickHandler = null;
    }
    if (map?.getCanvas?.()) map.getCanvas().style.cursor = '';
  }

  function renderSpotChips() {
    spotsHost.innerHTML = '';
    placedSpots.forEach((sp, idx) => {
      const chip = document.createElement('span');
      chip.className = 'rsim-chip' + (idx === selectedIdx ? ' active' : '');
      chip.innerHTML = `Spot ${idx + 1} (+${sp.rain} mm/h)<span class="rm" title="Remove spot">×</span>`;
      chip.addEventListener('click', (ev) => {
        if (ev.target.classList.contains('rm')) {
          placedSpots.splice(idx, 1);
          selectedIdx = Math.min(selectedIdx, placedSpots.length - 1);
          if (selectedIdx >= 0) {
            slider.value = String(placedSpots[selectedIdx].rain);
            updateSliderReadout(slider.value);
          }
          renderSpotChips();
          if (placedSpots.length === 0) {
            clearSimOverlay();
            statusBox.innerHTML = 'All spots cleared. Click <strong>+ Add rain spot</strong> to place rainfall points.';
            renderActive(activeHorizon, activeDemo);
          } else {
            void runMultiSimulation();
          }
          return;
        }
        selectedIdx = idx;
        slider.value = String(sp.rain);
        updateSliderReadout(sp.rain);
        renderSpotChips();
      });
      spotsHost.appendChild(chip);
    });
  }

  async function runMultiSimulation() {
    if (placedSpots.length === 0) return;
    const spotsParam = placedSpots.map((s) => `${s.lon.toFixed(5)},${s.lat.toFixed(5)},${s.rain}`).join(';');
    const wetness = wetnessSel.value;
    statusBox.textContent = `Simulating ${placedSpots.length} spot(s) on 30m Copernicus DEM…`;
    try {
      const qs = `spots=${encodeURIComponent(spotsParam)}&wetness=${encodeURIComponent(wetness)}&horizon=${activeHorizon}`;
      const res = await fetch(`/full/api/simulate-rain?${qs}`, { cache: 'no-store' });
      if (!res.ok) throw new Error('HTTP ' + res.status);
      const payload = await res.json();
      if (payload?.geojson) drawSimOverlay(payload.geojson);
      const s = payload?.summary;
      if (s) {
        const curSpot = (s.spots && s.spots[selectedIdx]) || s.spots?.[0];
        const extras = [];
        if (s.merged_basins > 0) extras.push(`<strong>${s.merged_basins} basin merge</strong> (compounded depth!)`);
        if (s.downhill_routed_spots > 0) extras.push(`drains downhill into valley`);
        if (s.river_interactions?.length) extras.push(`interacts with live ${s.river_interactions[0]}`);
        const elevLine = curSpot && curSpot.ground_elev_m !== null
          ? `Spot ${curSpot.index}: ${curSpot.ground_elev_m}m → valley ${curSpot.valley_elev_m ?? curSpot.ground_elev_m}m ASL · Live rain ${curSpot.live_rain_1h_mm} + Sim +${curSpot.extra_rain_mm_hr} mm/h`
          : '';
        statusBox.innerHTML =
          `<strong>Risk: <span class="rsim-risk-${s.risk_level}">${s.risk_level}</span></strong> · ` +
          `Flash flood: <strong>${s.flash_flood_prob_pct}%</strong> · ` +
          `Terrain spread: <strong>~${s.flooded_area_km2} km²</strong> (${s.spot_count} spot${s.spot_count > 1 ? 's' : ''})<br>` +
          `${elevLine}<br>` +
          `${extras.length ? extras.join(' · ') : `Ground: ${s.effective_api_text}`}`;
      }
      renderActive(activeHorizon, activeDemo);
      window.dispatchEvent(new CustomEvent('selangor:rain-sim-updated', {
        detail: { spots: placedSpots.map((sp) => ({ ...sp })), wetness: wetnessSel.value, horizon: activeHorizon },
      }));
    } catch {
      statusBox.textContent = 'Simulation failed — please check local server connection.';
    }
  }

  function scheduleSimUpdate() {
    updateSliderReadout(slider.value);
    if (selectedIdx >= 0 && placedSpots[selectedIdx]) {
      placedSpots[selectedIdx].rain = Number(slider.value);
      renderSpotChips();
    }
    if (placedSpots.length === 0) return;
    clearTimeout(simDebounce);
    simDebounce = setTimeout(() => void runMultiSimulation(), 160);
  }

  let simCardDragged = false;
  function positionSimCard() {
    if (simCardDragged) return;
    simCard.style.bottom = bar.hidden
      ? 'max(5.2rem, calc(env(safe-area-inset-bottom) + 5.2rem))'
      : 'max(8.3rem, calc(env(safe-area-inset-bottom) + 8.3rem))';
  }

  function setSimOpen(next) {
    simOpen = Boolean(next);
    simCard.hidden = !simOpen;
    if (simOpen) positionSimCard();
    if (!simOpen) stopPicking();
    renderActive(activeHorizon, activeDemo);
  }

  // Allow dragging the Rainfall Simulator card anywhere on screen.
  const simHead = simCard.querySelector('.rsim-head');
  if (simHead) {
    let dragging = false, offX = 0, offY = 0;
    simHead.addEventListener('pointerdown', (ev) => {
      if (ev.button !== 0 || ev.target.closest('button')) return;
      const r = simCard.getBoundingClientRect();
      dragging = true;
      offX = ev.clientX - r.left;
      offY = ev.clientY - r.top;
      simHead.setPointerCapture?.(ev.pointerId);
      ev.preventDefault();
    });
    simHead.addEventListener('pointermove', (ev) => {
      if (!dragging) return;
      const r = simCard.getBoundingClientRect();
      const left = Math.max(8, Math.min(window.innerWidth - (r.width || 360) - 8, ev.clientX - offX));
      const top = Math.max(8, Math.min(window.innerHeight - (r.height || 300) - 8, ev.clientY - offY));
      simCardDragged = true;
      simCard.style.left = `${Math.round(left)}px`;
      simCard.style.top = `${Math.round(top)}px`;
      simCard.style.bottom = 'auto';
      simCard.style.transform = 'none';
    });
    const endDrag = (ev) => {
      if (!dragging) return;
      dragging = false;
      try { simHead.releasePointerCapture?.(ev.pointerId); } catch {}
    };
    simHead.addEventListener('pointerup', endDrag);
    simHead.addEventListener('pointercancel', endDrag);
  }

  window.__selangorRainSim = {
    toggle: () => setSimOpen(!simOpen),
    setOpen: setSimOpen,
    getState: () => ({
      open: simOpen,
      activeDemo,
      spotCount: placedSpots.length,
      spots: placedSpots.map((sp) => ({ ...sp })),
      wetness: wetnessSel.value,
      horizon: activeHorizon,
    }),
  };

  closeBtn.addEventListener('click', () => setSimOpen(false));

  pickBtn.addEventListener('click', () => {
    const map = getMap();
    if (!map) {
      statusBox.textContent = 'Map is still loading — try again in a second.';
      return;
    }
    if (pickingSpot) {
      stopPicking();
      return;
    }
    pickingSpot = true;
    pickToast.hidden = false;
    pickBtn.setAttribute('aria-pressed', 'true');
    pickBtn.textContent = 'Done placing spots';
    if (map.getCanvas?.()) map.getCanvas().style.cursor = 'crosshair';
    activeClickHandler = (ev) => {
      if (!pickingSpot || !ev?.lngLat) return;
      if (placedSpots.length >= 12) {
        stopPicking();
        return;
      }
      placedSpots.push({ lon: ev.lngLat.lng, lat: ev.lngLat.lat, rain: Number(slider.value) });
      selectedIdx = placedSpots.length - 1;
      renderSpotChips();
      void runMultiSimulation();
    };
    map.on('click', activeClickHandler);
  });

  window.addEventListener('keydown', (ev) => {
    if (ev.key === 'Escape' && pickingSpot) stopPicking();
  });

  clearBtn.addEventListener('click', () => {
    stopPicking();
    placedSpots = [];
    selectedIdx = -1;
    renderSpotChips();
    clearSimOverlay();
    statusBox.innerHTML = 'Cleared. Click <strong>+ Add rain spot</strong> to drop rainfall points anywhere in Selangor.';
    if (activeDemo) void applyForecast(activeHorizon, false);
    else renderActive(activeHorizon, false);
    window.dispatchEvent(new CustomEvent('selangor:rain-sim-updated', {
      detail: { spots: [], wetness: wetnessSel.value, horizon: activeHorizon },
    }));
  });

  slider.addEventListener('input', scheduleSimUpdate);
  wetnessSel.addEventListener('change', scheduleSimUpdate);
  simCard.querySelectorAll('[data-preset]').forEach((pBtn) => {
    pBtn.addEventListener('click', () => {
      slider.value = pBtn.dataset.preset;
      scheduleSimUpdate();
    });
  });

  function syncState(detail) {
    if (detail && typeof detail.visible === 'boolean') {
      bar.hidden = !detail.visible;
      if (!detail.visible && accOpen) setAccOpen(false);
      positionSimCard();
      if (Number.isFinite(detail.horizon)) {
        renderActive(detail.horizon, typeof detail.demo === 'boolean' ? detail.demo : activeDemo);
      }
      return;
    }
    const bridge = window.__selangorDashboardViz;
    if (bridge?.getFloodForecastState) {
      const st = bridge.getFloodForecastState();
      bar.hidden = !st.visible;
      positionSimCard();
      if (Number.isFinite(st.horizon)) renderActive(st.horizon, Boolean(st.demo));
    }
  }

  window.addEventListener('selangor:flood-forecast-state', (ev) => syncState(ev.detail));
  setInterval(() => syncState(), 1200);
})();
