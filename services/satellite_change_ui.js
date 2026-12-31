// Selangor / KL / Putrajaya Satellite Change Detection (Sentinel-2 Optical + Sentinel-1 SAR Radar)
// Features:
// 1. Scan any of 11 Selangor/KL corridors OR scan the current map view over 3M / 6M / 12M
// 2. Multi-sensor overlay (Optical+Radar Confirmed / Optical Only / Radar Under Clouds) + scan box outline + numbered pins
// 3. Interactive Before vs. After 10m Satellite Viewer (Side-by-Side OR Draggable Swipe Slider) for both Sentinel-2 RGB & Sentinel-1 SAR!
(() => {
  if (document.getElementById('selangor-satchange-btn')) return;

  const SC_BOX_SRC = 'selangor-satchange-box-src';
  const SC_BOX_LINE = 'selangor-satchange-box-line';
  const SC_RASTER_SRC = 'selangor-satchange-raster-src';
  const SC_RASTER_LAYER = 'selangor-satchange-raster-layer';
  const SC_SITES_SRC = 'selangor-satchange-sites-src';
  const SC_SITES_HALO = 'selangor-satchange-sites-halo';
  const SC_SITES_LAYER = 'selangor-satchange-sites-layer';
  const SC_SITES_LABEL = 'selangor-satchange-sites-label';
  const SC_PATCH_SRC = 'selangor-satchange-patch-src';
  const SC_PATCH_LINE = 'selangor-satchange-patch-line';

  const esc = (s) => String(s ?? '')
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#39;');

  const bboxToCorners = (b) => {
    const [w, s, e, n] = b;
    return [[w, n], [e, n], [e, s], [w, s]];
  };

  const bboxToPolygon = (b) => {
    const [w, s, e, n] = b;
    return {
      type: 'FeatureCollection',
      features: [{
        type: 'Feature',
        geometry: {
          type: 'Polygon',
          coordinates: [[[w, s], [e, s], [e, n], [w, n], [w, s]]],
        },
        properties: {},
      }],
    };
  };

  const style = document.createElement('style');
  style.id = 'selangor-satchange-style';
  style.textContent = `
    #selangor-satchange-btn {
      border: 1px solid #0d9488 !important;
      border-radius: 7px;
      background: #0d2b2a !important;
      color: #ccfbf1 !important;
      cursor: pointer;
      white-space: nowrap;
      transition: background 140ms ease, border-color 140ms ease, box-shadow 140ms ease;
    }
    #selangor-satchange-btn:hover {
      background: #13403e !important;
      border-color: #2dd4bf !important;
    }
    #selangor-satchange-btn[aria-pressed="true"] {
      background: #0f766e !important;
      border-color: #5eead4 !important;
      color: #ffffff !important;
      box-shadow: 0 0 14px rgba(20, 184, 166, 0.48) !important;
    }
    #selangor-satchange-card[hidden],
    #selangor-satchange-popup[hidden] { display: none !important; }

    #selangor-satchange-card {
      position: fixed;
      left: 14px;
      bottom: max(5.2rem, calc(env(safe-area-inset-bottom) + 5.2rem));
      z-index: 996;
      width: min(25.5rem, calc(100vw - 28px));
      max-height: min(80vh, 595px);
      padding: 10px 12px;
      border-radius: 12px;
      border: 1px solid rgba(45, 212, 191, 0.44);
      background: rgba(11, 20, 32, 0.96);
      box-shadow: 0 14px 36px rgba(0, 0, 0, 0.6);
      color: #e2e8f0;
      font: 11px/1.4 "Segoe UI", system-ui, -apple-system, sans-serif;
      display: flex;
      flex-direction: column;
      gap: 7px;
      overflow: hidden;
    }
    .sc-head {
      display: flex;
      align-items: flex-start;
      justify-content: space-between;
      gap: 8px;
      cursor: grab;
      user-select: none;
      -webkit-user-select: none;
      touch-action: none;
    }
    .sc-head:active { cursor: grabbing; }
    .sc-grip { color: #64748b; margin-right: 4px; font-size: 12px; letter-spacing: -1px; }
    .sc-title { display: flex; flex-direction: column; gap: 1px; }
    .sc-title strong { font-size: 13px; color: #f8fafc; }
    .sc-sub { font-size: 10px; color: #94a3b8; }
    .sc-close {
      border: 1px solid #334155;
      border-radius: 5px;
      background: #1e293b;
      color: #cbd5e1;
      padding: 2px 7px;
      font: 500 11px/1.3 "Segoe UI", system-ui, sans-serif;
      cursor: pointer;
    }
    .sc-close:hover { border-color: #2dd4bf; color: #ffffff; }

    .sc-form-row {
      display: flex;
      gap: 5px;
      align-items: center;
    }
    .sc-zone-sel {
      flex: 1;
      min-width: 0;
      border: 1px solid #355068;
      border-radius: 6px;
      background: #132234;
      color: #f1f5f9;
      padding: 4px 7px;
      font: 500 11px/1.3 "Segoe UI", system-ui, sans-serif;
      color-scheme: dark;
    }
    .sc-zone-sel option { background: #132234; color: #f1f5f9; }

    .sc-months {
      display: inline-flex;
      border: 1px solid #334155;
      border-radius: 6px;
      overflow: hidden;
      flex: 0 0 auto;
    }
    .sc-months button {
      border: none;
      background: #162234;
      color: #94a3b8;
      padding: 4px 7px;
      font: 600 10px/1.2 "Segoe UI", system-ui, sans-serif;
      cursor: pointer;
    }
    .sc-months button[aria-pressed="true"] {
      background: #0f766e;
      color: #ffffff;
    }

    .sc-scan-btns {
      display: grid;
      grid-template-columns: 1.25fr 1fr;
      gap: 5px;
    }
    .sc-scan-btns button {
      border: 1px solid #334155;
      border-radius: 7px;
      background: #18273a;
      color: #e2e8f0;
      padding: 5px 8px;
      font: 600 11px/1.25 "Segoe UI", system-ui, sans-serif;
      cursor: pointer;
    }
    .sc-scan-btns button[data-sc-scan-zone] {
      background: linear-gradient(135deg, #0f766e, #0284c7);
      border-color: #5eead4;
      color: #ffffff;
    }
    .sc-scan-btns button:hover:not(:disabled) { filter: brightness(1.1); }
    .sc-scan-btns button:disabled { opacity: 0.55; cursor: wait; }

    .sc-ai-bar {
      display: flex;
      flex-direction: column;
      gap: 5px;
    }
    .sc-ai-btn {
      width: 100%;
      border: 1px solid #a78bfa;
      border-radius: 7px;
      background: linear-gradient(135deg, #4c1d95, #0f766e);
      color: #ffffff;
      padding: 6px 10px;
      font: 600 11px/1.25 "Segoe UI", system-ui, sans-serif;
      cursor: pointer;
    }
    .sc-ai-btn:hover:not(:disabled) { filter: brightness(1.12); }
    .sc-ai-btn:disabled { opacity: 0.5; cursor: not-allowed; }
    .sc-ai-summary[hidden] { display: none !important; }
    .sc-ai-summary {
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 6px;
      padding: 5px 8px;
      border-radius: 7px;
      background: rgba(76, 29, 149, 0.25);
      border: 1px solid rgba(167, 139, 250, 0.45);
      font-size: 10px;
      color: #ede9fe;
      flex-wrap: wrap;
    }
    .sc-ai-summary label {
      display: inline-flex;
      align-items: center;
      gap: 4px;
      cursor: pointer;
      color: #ddd6fe;
      font-weight: 600;
    }
    .sc-ai-summary input[type="checkbox"] { accent-color: #a78bfa; cursor: pointer; }
    .sc-ai-pill {
      display: inline-flex;
      align-items: center;
      padding: 1px 6px;
      border-radius: 999px;
      font-size: 9.5px;
      font-weight: 700;
      white-space: nowrap;
    }
    .sc-ai-top { background: rgba(244, 63, 94, 0.25); border: 1px solid #fb7185; color: #fecdd3; }
    .sc-ai-check { background: rgba(245, 158, 11, 0.22); border: 1px solid #fbbf24; color: #fef3c7; }
    .sc-ai-low { background: rgba(100, 116, 139, 0.25); border: 1px solid #64748b; color: #cbd5e1; }
    .sc-pop-ai-box {
      padding: 7px 9px;
      border-radius: 8px;
      border: 1px solid rgba(167, 139, 250, 0.5);
      background: rgba(76, 29, 149, 0.22);
      color: #f3e8ff;
      font-size: 11px;
      line-height: 1.4;
    }

    .sc-meta {
      padding: 6px 8px;
      border-radius: 7px;
      background: rgba(20, 32, 48, 0.85);
      border: 1px solid #2b3f57;
      font-size: 10px;
      color: #cbd5e1;
      display: flex;
      flex-direction: column;
      gap: 2px;
    }
    .sc-meta strong { color: #f8fafc; font-weight: 600; }

    .sc-filters {
      display: grid;
      grid-template-columns: repeat(4, 1fr);
      gap: 3px;
    }
    .sc-filters button {
      border: 1px solid #334155;
      border-radius: 6px;
      background: #152234;
      color: #94a3b8;
      padding: 4px 3px;
      font: 600 9.5px/1.15 "Segoe UI", system-ui, sans-serif;
      cursor: pointer;
      display: flex;
      flex-direction: column;
      align-items: center;
      gap: 1px;
    }
    .sc-filters button[aria-pressed="true"][data-sc-filter="all"] { background: #1e3a5f; border-color: #60a5fa; color: #ffffff; }
    .sc-filters button[aria-pressed="true"][data-sc-filter="confirmed"] { background: #881337; border-color: #fda4af; color: #ffffff; }
    .sc-filters button[aria-pressed="true"][data-sc-filter="optical"] { background: #78350f; border-color: #fcd34d; color: #ffffff; }
    .sc-filters button[aria-pressed="true"][data-sc-filter="radar"] { background: #164e63; border-color: #67e8f9; color: #ffffff; }

    .sc-legend-bar {
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 6px;
      font-size: 10px;
      color: #cbd5e1;
    }
    .sc-leg-dots { display: flex; flex-wrap: wrap; gap: 7px; }
    .sc-leg-item { display: inline-flex; align-items: center; gap: 4px; }
    .sc-dot { width: 8px; height: 8px; border-radius: 999px; flex: 0 0 auto; }
    .sc-legend-bar input[type="range"] { width: 66px; accent-color: #14b8a6; cursor: pointer; }

    .sc-list {
      display: flex;
      flex-direction: column;
      gap: 4px;
      max-height: 205px;
      overflow-y: auto;
      padding-right: 2px;
    }
    .sc-row {
      display: flex;
      align-items: flex-start;
      justify-content: space-between;
      gap: 6px;
      width: 100%;
      text-align: left;
      border: 1px solid rgba(71, 85, 105, 0.48);
      border-radius: 7px;
      background: rgba(15, 24, 38, 0.85);
      color: #e2e8f0;
      padding: 6px 8px;
      cursor: pointer;
      font: 11px/1.3 "Segoe UI", system-ui, sans-serif;
    }
    .sc-row:hover { border-color: #2dd4bf; background: rgba(24, 40, 60, 0.96); }
    .sc-row-main { min-width: 0; flex: 1; }
    .sc-row-top { display: flex; align-items: center; gap: 5px; font-weight: 600; color: #f8fafc; font-size: 11px; }
    .sc-row-sub { display: block; font-size: 10px; color: #94a3b8; margin-top: 2px; }
    .sc-row-cta {
      font-size: 10px;
      color: #5eead4;
      font-weight: 600;
      white-space: nowrap;
      align-self: center;
    }

    .sc-foot {
      font-size: 10px;
      color: #7c8da5;
      line-height: 1.32;
      border-top: 1px solid rgba(148, 163, 184, 0.16);
      padding-top: 4px;
    }

    /* Before vs After 10m Satellite Comparison Popup */
    #selangor-satchange-popup {
      position: fixed;
      top: 52px;
      left: 50%;
      transform: translateX(-50%);
      z-index: 1015;
      width: min(36rem, calc(100vw - 24px));
      max-height: min(86vh, 660px);
      overflow-y: auto;
      padding: 12px 14px;
      border-radius: 12px;
      border: 1px solid rgba(45, 212, 191, 0.6);
      background: rgba(11, 20, 32, 0.98);
      box-shadow: 0 20px 48px rgba(0, 0, 0, 0.72);
      color: #e2e8f0;
      font: 11px/1.42 "Segoe UI", system-ui, sans-serif;
      display: flex;
      flex-direction: column;
      gap: 9px;
    }
    .sc-pop-head { display: flex; justify-content: space-between; align-items: flex-start; gap: 8px; }
    .sc-pop-head strong { font-size: 13px; color: #f8fafc; }
    .sc-pop-controls {
      display: flex;
      justify-content: space-between;
      align-items: center;
      flex-wrap: wrap;
      gap: 6px;
    }
    .sc-seg {
      display: inline-flex;
      border: 1px solid #334155;
      border-radius: 6px;
      overflow: hidden;
    }
    .sc-seg button {
      border: none;
      background: #162234;
      color: #94a3b8;
      padding: 4px 9px;
      font: 600 10px/1.25 "Segoe UI", system-ui, sans-serif;
      cursor: pointer;
    }
    .sc-seg button[aria-pressed="true"] { background: #0f766e; color: #ffffff; }

    /* Side-by-side Before/After */
    .sc-side-grid {
      display: grid;
      grid-template-columns: 1fr 1fr;
      gap: 8px;
    }
    .sc-img-box {
      position: relative;
      border-radius: 8px;
      overflow: hidden;
      border: 1px solid #334155;
      background: #09111c;
      aspect-ratio: 1 / 1;
    }
    .sc-img-box img {
      width: 100%;
      height: 100%;
      object-fit: cover;
      display: block;
    }
    .sc-img-tag {
      position: absolute;
      top: 6px;
      left: 6px;
      padding: 2px 7px;
      border-radius: 5px;
      background: rgba(10, 18, 30, 0.86);
      border: 1px solid rgba(148, 163, 184, 0.4);
      color: #f8fafc;
      font: 600 10px/1.2 "Segoe UI", system-ui, sans-serif;
    }
    .sc-crosshair {
      position: absolute;
      left: 50%;
      top: 50%;
      width: 22px;
      height: 22px;
      margin: -11px 0 0 -11px;
      border: 2px solid #f43f5e;
      border-radius: 4px;
      box-shadow: 0 0 0 1px rgba(255,255,255,0.8);
      pointer-events: none;
    }

    /* Interactive Swipe Slider */
    .sc-swipe-wrap {
      position: relative;
      width: min(320px, 100%);
      margin: 0 auto;
      aspect-ratio: 1 / 1;
      border-radius: 8px;
      overflow: hidden;
      border: 1px solid #334155;
      background: #09111c;
      user-select: none;
      touch-action: none;
    }
    .sc-swipe-wrap img {
      position: absolute;
      inset: 0;
      width: 100%;
      height: 100%;
      object-fit: cover;
      pointer-events: none;
    }
    .sc-swipe-after {
      clip-path: inset(0 0 0 50%);
    }
    .sc-swipe-divider {
      position: absolute;
      top: 0;
      bottom: 0;
      left: 50%;
      width: 2px;
      background: #5eead4;
      box-shadow: 0 0 8px rgba(0,0,0,0.8);
      pointer-events: none;
    }
    .sc-swipe-knob {
      position: absolute;
      top: 50%;
      left: 50%;
      width: 26px;
      height: 26px;
      margin: -13px 0 0 -13px;
      border-radius: 999px;
      background: #0f766e;
      border: 2px solid #ffffff;
      color: #ffffff;
      font: 700 11px/22px "Segoe UI", sans-serif;
      text-align: center;
      pointer-events: none;
    }
    .sc-swipe-range {
      position: absolute;
      inset: 0;
      width: 100%;
      height: 100%;
      opacity: 0;
      cursor: ew-resize;
      margin: 0;
    }

    .sc-metrics {
      display: grid;
      grid-template-columns: repeat(4, 1fr);
      gap: 5px;
    }
    .sc-metric {
      background: rgba(20, 32, 48, 0.9);
      border: 1px solid #2b3f57;
      border-radius: 6px;
      padding: 5px 6px;
      text-align: center;
    }
    .sc-metric span { display: block; font-size: 9px; color: #94a3b8; }
    .sc-metric b { color: #f8fafc; font-size: 11px; font-weight: 700; }

    .sc-pop-links {
      display: flex;
      justify-content: space-between;
      align-items: center;
      flex-wrap: wrap;
      gap: 8px;
    }
    .sc-pop-links a { color: #5eead4; font-weight: 600; text-decoration: underline; }
    .sc-pop-links button {
      border: 1px solid #334155;
      border-radius: 5px;
      background: #1e293b;
      color: #e2e8f0;
      padding: 3px 8px;
      font: 500 10px/1.3 "Segoe UI", system-ui, sans-serif;
      cursor: pointer;
    }
    .sc-pop-links button:hover { border-color: #2dd4bf; }
  `;
  (document.head || document.documentElement).appendChild(style);

  // 1. Dock button
  const btn = document.createElement('button');
  btn.id = 'selangor-satchange-btn';
  btn.type = 'button';
  btn.textContent = 'Sat Waste Scan';
  btn.title = 'Sentinel-2 Optical + Sentinel-1 Radar Satellite Change Detection for newly cleared dumpsites & earthworks';
  btn.setAttribute('aria-pressed', 'false');

  // 2. Main draggable panel
  const card = document.createElement('div');
  card.id = 'selangor-satchange-card';
  card.hidden = true;
  card.innerHTML = `
    <div class="sc-head" title="Drag to move Satellite Change Detection panel">
      <div class="sc-title">
        <strong><span class="sc-grip" aria-hidden="true">⋮⋮</span>Satellite Change Detection</strong>
        <span class="sc-sub">Sentinel-2 Optical (10m) + Sentinel-1 SAR Radar</span>
      </div>
      <button type="button" class="sc-close" data-sc-close>Close</button>
    </div>
    <div class="sc-form-row">
      <select class="sc-zone-sel" data-sc-zone aria-label="Select Selangor or KL scan zone">
        <option value="klang_port">Loading scan zones…</option>
      </select>
      <div class="sc-months" role="group" aria-label="Comparison timeframe">
        <button type="button" data-sc-months="3" aria-pressed="false">3M</button>
        <button type="button" data-sc-months="6" aria-pressed="true">6M</button>
        <button type="button" data-sc-months="12" aria-pressed="false">12M</button>
      </div>
    </div>
    <div class="sc-scan-btns">
      <button type="button" data-sc-scan-zone>Scan Selected Zone</button>
      <button type="button" data-sc-scan-view title="Zoom/pan anywhere in Selangor or KL and scan what is currently on screen">Scan Map View</button>
    </div>
    <div class="sc-ai-bar">
      <button type="button" class="sc-ai-btn" data-sc-ai-btn disabled title="Uses Gemini Vision AI to inspect the real Before/After satellite photos and filter out construction, farms, and clouds">✨ AI Filter Top Suspects (Gemini Vision)</button>
      <div class="sc-ai-summary" data-sc-ai-summary hidden>
        <span data-sc-ai-counts></span>
        <label><input type="checkbox" checked data-sc-hide-unlikely>Hide unlikely</label>
      </div>
    </div>
    <div class="sc-meta" data-sc-meta>
      Pick a Selangor / KL corridor (or pan the map) and click <strong>Scan Selected Zone</strong> to compare Sentinel-2 optical + Sentinel-1 radar imagery.
    </div>
    <div class="sc-filters" role="group" aria-label="Filter detected change tier">
      <button type="button" data-sc-filter="all" aria-pressed="true"><span>All</span><small data-sc-c-all>0</small></button>
      <button type="button" data-sc-filter="confirmed" aria-pressed="false"><span>Opt+Radar</span><small data-sc-c-conf>0</small></button>
      <button type="button" data-sc-filter="optical" aria-pressed="false"><span>Optical</span><small data-sc-c-opt>0</small></button>
      <button type="button" data-sc-filter="radar" aria-pressed="false"><span>Cloud SAR</span><small data-sc-c-rad>0</small></button>
    </div>
    <div class="sc-legend-bar">
      <div class="sc-leg-dots">
        <span class="sc-leg-item"><span class="sc-dot" style="background:#f43f5e;"></span>Both</span>
        <span class="sc-leg-item"><span class="sc-dot" style="background:#f59e0b;"></span>Optical</span>
        <span class="sc-leg-item"><span class="sc-dot" style="background:#06b6d4;"></span>Radar</span>
      </div>
      <label style="display:inline-flex;align-items:center;gap:4px;">Opacity <input type="range" min="25" max="100" value="85" data-sc-opacity></label>
    </div>
    <div class="sc-list" data-sc-list></div>
    <div class="sc-foot">
      100% free live Copernicus Sentinel-2 (NDVI + BSI, ESA cloud-masked) &amp; Sentinel-1 SAR (VV/VH dB). Detects newly cleared land &amp; debris (&ge; 0.20 ha) — verify on ground or against PBT permits to confirm illegal dumping.
    </div>
  `;

  // 3. Before/After comparison popup
  const popup = document.createElement('div');
  popup.id = 'selangor-satchange-popup';
  popup.hidden = true;

  (document.body || document.documentElement).append(btn, card, popup);

  const zoneSel = card.querySelector('[data-sc-zone]');
  const monthBtns = Array.from(card.querySelectorAll('[data-sc-months]'));
  const scanZoneBtn = card.querySelector('[data-sc-scan-zone]');
  const scanViewBtn = card.querySelector('[data-sc-scan-view]');
  const aiBtn = card.querySelector('[data-sc-ai-btn]');
  const aiSummaryEl = card.querySelector('[data-sc-ai-summary]');
  const aiCountsEl = card.querySelector('[data-sc-ai-counts]');
  const hideUnlikelyEl = card.querySelector('[data-sc-hide-unlikely]');
  const metaEl = card.querySelector('[data-sc-meta]');
  const filterBtns = Array.from(card.querySelectorAll('[data-sc-filter]'));
  const opacityEl = card.querySelector('[data-sc-opacity]');
  const listEl = card.querySelector('[data-sc-list]');
  const closeBtn = card.querySelector('[data-sc-close]');

  let enabled = false;
  let months = 6;
  let activeFilter = 'all';
  let zones = [];
  let scanData = null;
  let scanning = false;
  let aiRunning = false;
  let mapBound = null;
  let customPos = null;
  const POS_KEY = 'selangor_satchange_card_pos_v1';

  // Draggable card
  function clampPos(left, top) {
    const r = card.getBoundingClientRect();
    const w = r.width || 370;
    const h = r.height || 460;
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

  const headEl = card.querySelector('.sc-head');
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

  function removeLayers() {
    popup.hidden = true;
    const map = getMap();
    if (!map) return;
    for (const lid of [SC_SITES_LABEL, SC_SITES_LAYER, SC_SITES_HALO, SC_PATCH_LINE, SC_BOX_LINE, SC_RASTER_LAYER]) {
      try { if (map.getLayer?.(lid)) map.removeLayer(lid); } catch {}
    }
    for (const sid of [SC_SITES_SRC, SC_PATCH_SRC, SC_BOX_SRC, SC_RASTER_SRC]) {
      try { if (map.getSource?.(sid)) map.removeSource(sid); } catch {}
    }
  }

  function aiPillHtml(p) {
    if (!p?.ai_verdict) return '';
    const v = p.ai_verdict;
    const cls = v === 'Top Suspect' ? 'sc-ai-top' : (v === 'Needs Check' ? 'sc-ai-check' : 'sc-ai-low');
    return `<span class="sc-ai-pill ${cls}">${esc(v)} ${esc(p.ai_score ?? '')}%</span>`;
  }

  function filteredFeatures() {
    let list = scanData?.geojson?.features || [];
    if (scanData?.ai_triage?.completed && hideUnlikelyEl?.checked) {
      list = list.filter((f) => f.properties?.ai_verdict !== 'Unlikely');
    }
    if (activeFilter === 'confirmed') list = list.filter((f) => Number(f.properties?.tier_code) === 3);
    else if (activeFilter === 'optical') list = list.filter((f) => Number(f.properties?.tier_code) === 2);
    else if (activeFilter === 'radar') list = list.filter((f) => Number(f.properties?.tier_code) === 1);
    return list.map((f) => {
      const p = f.properties || {};
      if (!p.ai_verdict) return f;
      const aiColor = p.ai_verdict === 'Top Suspect' ? '#f43f5e' : (p.ai_verdict === 'Needs Check' ? '#f59e0b' : '#64748b');
      return { ...f, properties: { ...p, 'marker-color': aiColor } };
    });
  }

  function highlightPatch(pb) {
    const map = getMap();
    if (!map || !isStyleReady(map) || !Array.isArray(pb) || pb.length !== 4) return;
    const fc = bboxToPolygon(pb);
    try {
      if (map.getSource(SC_PATCH_SRC)) map.getSource(SC_PATCH_SRC).setData(fc);
      else map.addSource(SC_PATCH_SRC, { type: 'geojson', data: fc });
      if (!map.getLayer(SC_PATCH_LINE)) {
        map.addLayer({
          id: SC_PATCH_LINE,
          type: 'line',
          source: SC_PATCH_SRC,
          paint: { 'line-color': '#ffffff', 'line-width': 2.5 },
        });
      }
    } catch {}
  }

  function openSitePopup(props) {
    if (!props) return;
    // Default Radar-Under-Clouds sites (tier_code === 1) straight to Sentinel-1 SAR Radar so users see through clouds!
    let sensor = (Number(props.tier_code) === 1 && props.s1_before_img && props.s1_after_img)
      ? 's1'
      : (props.s2_before_img && props.s2_after_img ? 's2' : 's1');
    let viewMode = 'side'; // 'side' | 'swipe'
    const coords = Array.isArray(props.coordinates) ? props.coordinates : [];
    const coordStr = coords.length === 2 ? `${Number(coords[1]).toFixed(5)}, ${Number(coords[0]).toFixed(5)}` : '';
    const gmapsUrl = coords.length === 2
      ? `https://www.google.com/maps/@?api=1&map_action=map&center=${Number(coords[1]).toFixed(5)},${Number(coords[0]).toFixed(5)}&zoom=18&basemap=satellite`
      : '';

    if (props.patch_bbox) highlightPatch(props.patch_bbox);

    const renderBody = () => {
      const befImg = sensor === 's2' ? props.s2_before_img : props.s1_before_img;
      const aftImg = sensor === 's2' ? props.s2_after_img : props.s1_after_img;
      const befDate = sensor === 's2' ? (props.s2_before_date || 'Before') : (props.s1_before_date || 'Before');
      const aftDate = sensor === 's2' ? (props.s2_after_date || 'After') : (props.s1_after_date || 'After');
      const sensorLbl = sensor === 's2' ? 'Sentinel-2 10m RGB' : 'Sentinel-1 SAR VV';

      let visualHtml = '';
      if (!befImg || !aftImg) {
        visualHtml = `<div style="padding:18px;text-align:center;color:#94a3b8;border:1px solid #334155;border-radius:8px;">No ${esc(sensorLbl)} image pair available for this spot. Try switching sensor.</div>`;
      } else if (viewMode === 'swipe') {
        visualHtml = `
          <div class="sc-swipe-wrap" data-sc-swipe-wrap>
            <img src="${esc(befImg)}" alt="Before satellite image">
            <img class="sc-swipe-after" data-sc-swipe-after src="${esc(aftImg)}" alt="After satellite image">
            <span class="sc-img-tag" style="left:6px;top:6px;">BEFORE · ${esc(befDate)}</span>
            <span class="sc-img-tag" style="left:auto;right:6px;top:6px;border-color:#2dd4bf;">AFTER · ${esc(aftDate)}</span>
            <div class="sc-crosshair" title="Detected change center"></div>
            <div class="sc-swipe-divider" data-sc-swipe-div></div>
            <div class="sc-swipe-knob" data-sc-swipe-knob>⇄</div>
            <input class="sc-swipe-range" type="range" min="0" max="100" value="50" data-sc-swipe-range aria-label="Swipe Before and After satellite imagery">
          </div>
          <div style="text-align:center;font-size:10px;color:#94a3b8;">Drag slider left/right to compare <strong>${esc(befDate)}</strong> vs <strong>${esc(aftDate)}</strong> (${esc(sensorLbl)})</div>
        `;
      } else {
        visualHtml = `
          <div class="sc-side-grid">
            <div class="sc-img-box">
              <img src="${esc(befImg)}" alt="Before satellite image">
              <span class="sc-img-tag">BEFORE · ${esc(befDate)}</span>
              <div class="sc-crosshair" title="Detected change center"></div>
            </div>
            <div class="sc-img-box">
              <img src="${esc(aftImg)}" alt="After satellite image">
              <span class="sc-img-tag" style="border-color:#2dd4bf;">AFTER · ${esc(aftDate)}</span>
              <div class="sc-crosshair" title="Detected change center"></div>
            </div>
          </div>
        `;
      }

      const dndvi = props.delta_ndvi != null ? `${Number(props.delta_ndvi) >= 0 ? '+' : ''}${Number(props.delta_ndvi).toFixed(2)}` : 'Cloudy';
      const dbsi = props.delta_bsi != null ? `${Number(props.delta_bsi) >= 0 ? '+' : ''}${Number(props.delta_bsi).toFixed(2)}` : 'Cloudy';
      const sarTxt = props.delta_vh_db != null || props.delta_vv_db != null
        ? `${props.delta_vv_db != null ? Number(props.delta_vv_db).toFixed(1) : '–'} / ${props.delta_vh_db != null ? Number(props.delta_vh_db).toFixed(1) : '–'} dB`
        : 'N/A';
      const rvTxt = props.nearest_river_m != null ? `${props.nearest_river_m} m to ${props.nearest_river || 'waterway'}` : 'N/A';
      const rdTxt = props.nearest_road_m != null ? `${props.nearest_road_m} m (${props.nearest_road || 'Road'})` : 'N/A';
      const aiBoxHtml = props.ai_verdict ? `
        <div class="sc-pop-ai-box">
          <div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap;margin-bottom:3px;">
            ${aiPillHtml(props)}
            <strong>${esc(props.ai_category || '')}</strong>
            <span style="color:#c4b5fd;font-size:10px;">· ${esc(props.ai_source || 'AI Triage')}</span>
          </div>
          <div>${esc(props.ai_reason || '')}</div>
        </div>
      ` : '';

      const cloudNoticeHtml = (Number(props.tier_code) === 1 && sensor === 's2')
        ? '<div style="padding:5px 8px;border-radius:6px;background:rgba(14,116,144,0.28);border:1px solid #38bdf8;color:#bae6fd;font-size:10px;">☁ <strong>Cloud cover blocked the Sentinel-2 optical pass here.</strong> Switch to <strong>Sentinel-1 SAR Radar</strong> above to see the cloud-penetrating radar detection.</div>'
        : '';

      popup.innerHTML = `
        <div class="sc-pop-head">
          <div>
            <strong>Site #${esc(props.rank)} · ${esc(props.district || 'Selangor')} (${esc(props.area_ha)} ha)</strong>
            <div class="sc-sub">${esc(props.confidence || '')} · River risk: ${esc(props.river_risk || 'Low')}</div>
          </div>
          <button type="button" class="sc-close" data-sc-pop-close>Close</button>
        </div>
        ${aiBoxHtml}
        <div class="sc-pop-controls">
          <div class="sc-seg">
            <button type="button" data-sc-sensor="s2" aria-pressed="${sensor === 's2'}">Sentinel-2 Optical (10m)</button>
            <button type="button" data-sc-sensor="s1" aria-pressed="${sensor === 's1'}">Sentinel-1 SAR Radar</button>
          </div>
          <div class="sc-seg">
            <button type="button" data-sc-view="side" aria-pressed="${viewMode === 'side'}">Side-by-Side</button>
            <button type="button" data-sc-view="swipe" aria-pressed="${viewMode === 'swipe'}">Swipe Slider</button>
          </div>
        </div>
        ${cloudNoticeHtml}
        ${visualHtml}
        <div class="sc-metrics">
          <div class="sc-metric"><span>Veg Loss (ΔNDVI)</span><b>${esc(dndvi)}</b></div>
          <div class="sc-metric"><span>Debris/Soil (ΔBSI)</span><b>${esc(dbsi)}</b></div>
          <div class="sc-metric"><span>Radar VV / VH</span><b>${esc(sarTxt)}</b></div>
          <div class="sc-metric"><span>Changed Area</span><b>${esc(props.area_ha)} ha</b></div>
        </div>
        <div style="color:#cbd5e1;"><strong>Detection note:</strong> ${esc(props.summary || '')} <strong>Nearest road:</strong> ${esc(rdTxt)} · <strong>Nearest river:</strong> ${esc(rvTxt)}${props.flood_hotspot_score != null ? ` · Flood score ${esc(props.flood_hotspot_score)}/100` : ''}.</div>
        <div class="sc-pop-links">
          <span style="color:#94a3b8;">GPS: ${esc(coordStr)}</span>
          <div style="display:flex;gap:8px;align-items:center;">
            ${gmapsUrl ? `<a href="${esc(gmapsUrl)}" target="_blank" rel="noopener noreferrer">Verify in Google Maps Satellite ↗</a>` : ''}
            ${coordStr ? `<button type="button" data-sc-copy-gps="${esc(coordStr)}">Copy GPS</button>` : ''}
          </div>
        </div>
        <div style="font-size:10px;color:#7c8da5;">10m satellites detect newly cleared land, exposed soil/rubble, and earthworks. Verify on ground or against local council (PBT) permits to distinguish illegal dumping from approved construction.</div>
      `;

      popup.querySelector('[data-sc-pop-close]')?.addEventListener('click', () => { popup.hidden = true; });
      popup.querySelectorAll('[data-sc-sensor]').forEach((b) => b.addEventListener('click', () => {
        sensor = b.getAttribute('data-sc-sensor');
        renderBody();
      }));
      popup.querySelectorAll('[data-sc-view]').forEach((b) => b.addEventListener('click', () => {
        viewMode = b.getAttribute('data-sc-view');
        renderBody();
      }));
      const swipeRange = popup.querySelector('[data-sc-swipe-range]');
      if (swipeRange) {
        const aftEl = popup.querySelector('[data-sc-swipe-after]');
        const divEl = popup.querySelector('[data-sc-swipe-div]');
        const knobEl = popup.querySelector('[data-sc-swipe-knob]');
        swipeRange.addEventListener('input', () => {
          const pct = Number(swipeRange.value);
          if (aftEl) aftEl.style.clipPath = `inset(0 0 0 ${pct}%)`;
          if (divEl) divEl.style.left = `${pct}%`;
          if (knobEl) knobEl.style.left = `${pct}%`;
        });
      }
      const copyBtn = popup.querySelector('[data-sc-copy-gps]');
      copyBtn?.addEventListener('click', () => {
        navigator.clipboard?.writeText(copyBtn.getAttribute('data-sc-copy-gps') || '').then(() => {
          copyBtn.textContent = 'Copied!';
          setTimeout(() => { copyBtn.textContent = 'Copy GPS'; }, 1400);
        }).catch(() => {});
      });
    };

    popup.hidden = false;
    renderBody();
  }

  function ensureLayers(forceRasterReload = false) {
    if (!enabled || !scanData?.ready) {
      if (!enabled) removeLayers();
      return true;
    }
    const map = getMap();
    if (!map || !isStyleReady(map)) return false;

    const bbox = scanData.bbox;
    const useSuspectsRaster = Boolean(scanData?.ai_triage?.completed && hideUnlikelyEl?.checked && activeFilter === 'all');
    const rasterMode = useSuspectsRaster ? 'suspects' : activeFilter;
    const rasterUrl = `/full/api/sat-change/overlay.png?key=${encodeURIComponent(scanData.scan_key)}&mode=${encodeURIComponent(rasterMode)}&v=${Date.now()}`;
    const fc = { type: 'FeatureCollection', features: filteredFeatures() };

    try {
      // 1. Scan bounding box outline
      const boxFc = bboxToPolygon(bbox);
      if (map.getSource(SC_BOX_SRC)) map.getSource(SC_BOX_SRC).setData(boxFc);
      else map.addSource(SC_BOX_SRC, { type: 'geojson', data: boxFc });
      if (!map.getLayer(SC_BOX_LINE)) {
        map.addLayer({
          id: SC_BOX_LINE,
          type: 'line',
          source: SC_BOX_SRC,
          paint: { 'line-color': '#2dd4bf', 'line-width': 2, 'line-dasharray': [4, 3] },
        });
      }

      // 2. Crisp pixel-level change overlay PNG
      if (forceRasterReload && map.getSource(SC_RASTER_SRC)) {
        if (map.getLayer(SC_RASTER_LAYER)) map.removeLayer(SC_RASTER_LAYER);
        map.removeSource(SC_RASTER_SRC);
      }
      if (!map.getSource(SC_RASTER_SRC)) {
        map.addSource(SC_RASTER_SRC, { type: 'image', url: rasterUrl, coordinates: bboxToCorners(bbox) });
      }
      if (!map.getLayer(SC_RASTER_LAYER)) {
        map.addLayer({
          id: SC_RASTER_LAYER,
          type: 'raster',
          source: SC_RASTER_SRC,
          paint: { 'raster-opacity': Number(opacityEl.value) / 100, 'raster-resampling': 'nearest', 'raster-fade-duration': 100 },
        }, SC_BOX_LINE);
      } else {
        map.setPaintProperty(SC_RASTER_LAYER, 'raster-opacity', Number(opacityEl.value) / 100);
      }

      // 3. Numbered candidate disturbance site pins
      if (map.getSource(SC_SITES_SRC)) map.getSource(SC_SITES_SRC).setData(fc);
      else map.addSource(SC_SITES_SRC, { type: 'geojson', data: fc });
      if (!map.getLayer(SC_SITES_HALO)) {
        map.addLayer({
          id: SC_SITES_HALO,
          type: 'circle',
          source: SC_SITES_SRC,
          paint: {
            'circle-radius': 15,
            'circle-color': ['coalesce', ['get', 'marker-color'], '#f43f5e'],
            'circle-opacity': 0.25,
          },
        });
      }
      if (!map.getLayer(SC_SITES_LAYER)) {
        map.addLayer({
          id: SC_SITES_LAYER,
          type: 'circle',
          source: SC_SITES_SRC,
          paint: {
            'circle-radius': 9.5,
            'circle-color': ['coalesce', ['get', 'marker-color'], '#f43f5e'],
            'circle-stroke-color': '#ffffff',
            'circle-stroke-width': 2.2,
          },
        });
      }
      if (!map.getLayer(SC_SITES_LABEL)) {
        map.addLayer({
          id: SC_SITES_LABEL,
          type: 'symbol',
          source: SC_SITES_SRC,
          layout: {
            'text-field': ['to-string', ['get', 'rank']],
            'text-size': 10,
            'text-allow-overlap': true,
            'text-ignore-placement': true,
          },
          paint: { 'text-color': '#ffffff' },
        });
      }
    } catch {
      return false;
    }

    if (mapBound !== map) {
      mapBound = map;
      map.on('styledata', () => {
        if (enabled && scanData?.ready && !map.getLayer(SC_SITES_LAYER)) ensureLayers(false);
      });
      map.on('mouseenter', SC_SITES_LAYER, () => { map.getCanvas().style.cursor = 'pointer'; });
      map.on('mouseleave', SC_SITES_LAYER, () => { map.getCanvas().style.cursor = ''; });
      map.on('click', SC_SITES_LAYER, (ev) => {
        const f = ev.features?.[0];
        if (!f) return;
        const raw = (scanData?.geojson?.features || []).find((x) => x.properties?.site_id === f.properties?.site_id);
        openSitePopup(raw ? raw.properties : f.properties);
      });
    }
    return true;
  }

  function renderScanResults() {
    if (!scanData?.ready) return;
    const s2 = scanData.sentinel2 || {};
    const s1 = scanData.sentinel1 || {};
    const c = scanData.counts || {};

    metaEl.innerHTML = `
      <div><strong>${esc(scanData.zone_name)}</strong> (${esc(scanData.elapsed_s)}s)</div>
      <div>Optical (Sentinel-2): <strong>${esc(s2.before_date || 'N/A')} → ${esc(s2.after_date || 'N/A')}</strong> (${esc(scanData.clear_land_pct)}% clear land)</div>
      <div>Radar (Sentinel-1): <strong>${esc(s1.before_date || 'N/A')} → ${esc(s1.after_date || 'N/A')}</strong> (${esc(s1.orbit || 'all-weather')})</div>
    `;
    card.querySelector('[data-sc-c-all]').textContent = String(c.total || 0);
    card.querySelector('[data-sc-c-conf]').textContent = String(c.confirmed || 0);
    card.querySelector('[data-sc-c-opt]').textContent = String(c.optical_only || 0);
    card.querySelector('[data-sc-c-rad]').textContent = String(c.radar_under_clouds || 0);

    const ai = scanData.ai_triage;
    aiBtn.disabled = aiRunning || !(c.total > 0);
    if (ai?.completed) {
      aiBtn.textContent = '↻ Re-run AI Suspect Filter';
      aiSummaryEl.hidden = false;
      aiCountsEl.innerHTML = `<strong>${esc(ai.top_suspects)}</strong> Top · <strong>${esc(ai.needs_check)}</strong> Check · <strong>${esc(ai.unlikely)}</strong> Unlikely`;
    } else {
      aiBtn.textContent = '✨ AI Filter Top Suspects (Gemini Vision)';
      aiSummaryEl.hidden = true;
    }

    const feats = filteredFeatures();
    if (!feats.length) {
      listEl.innerHTML = '<div style="color:#94a3b8;padding:6px 4px;">No sites match the current filter. Untick <strong>Hide unlikely</strong> or try <strong>All</strong> / <strong>12M</strong>.</div>';
      return;
    }

    listEl.innerHTML = feats.map((f, idx) => {
      const p = f.properties || {};
      const color = p['marker-color'] || '#f43f5e';
      const nd = p.delta_ndvi != null ? `ΔNDVI ${Number(p.delta_ndvi).toFixed(2)}` : 'Cloudy';
      const vh = p.delta_vh_db != null ? `ΔVH ${Number(p.delta_vh_db).toFixed(1)}dB` : '';
      const aiLine = p.ai_verdict
        ? `<span class="sc-row-sub" style="color:#ddd6fe;"><strong>${esc(p.ai_category || p.ai_verdict)}:</strong> ${esc(p.ai_reason || '')}</span>`
        : `<span class="sc-row-sub">${esc(p.confidence)} · ${esc(nd)}${vh ? ` · ${esc(vh)}` : ''}</span>`;
      return `
        <button type="button" class="sc-row" data-sc-idx="${idx}">
          <div class="sc-row-main">
            <div class="sc-row-top">
              <span class="sc-dot" style="background:${esc(color)};"></span>
              <span>#${esc(p.rank)} · ${esc(p.district)} · ${esc(p.area_ha)} ha</span>
              ${aiPillHtml(p)}
            </div>
            ${aiLine}
            <span class="sc-row-sub">${p.nearest_road_m != null ? `${esc(p.nearest_road_m)} m to road · ` : ''}${p.nearest_river_m != null ? `${esc(p.nearest_river_m)} m to river` : ''}</span>
          </div>
          <span class="sc-row-cta">Compare →</span>
        </button>
      `;
    }).join('');

    listEl.querySelectorAll('[data-sc-idx]').forEach((rowBtn) => {
      rowBtn.addEventListener('click', () => {
        const f = feats[Number(rowBtn.getAttribute('data-sc-idx'))];
        if (!f) return;
        const coords = f.geometry?.coordinates;
        const map = getMap();
        if (map && Array.isArray(coords) && coords.length === 2) {
          map.flyTo({ center: coords, zoom: Math.max(map.getZoom?.() || 12, 14.5), duration: 750 });
        }
        openSitePopup(f.properties);
      });
    });
  }

  async function runScan({ zoneId = null, bbox = null } = {}) {
    if (scanning) return;
    scanning = true;
    scanZoneBtn.disabled = true;
    scanViewBtn.disabled = true;
    aiBtn.disabled = true;
    aiSummaryEl.hidden = true;
    popup.hidden = true;
    metaEl.innerHTML = '<strong>Scanning live Sentinel-2 + Sentinel-1 imagery…</strong><br>Fetching cloud-masked optical NDVI/BSI and all-weather SAR radar (~8–12s first scan, instant when cached).';
    listEl.innerHTML = '';

    try {
      const qs = new URLSearchParams({ months: String(months) });
      if (zoneId) qs.set('zone', zoneId);
      if (bbox) qs.set('bbox', bbox.map((x) => Number(x).toFixed(4)).join(','));
      const res = await fetch(`/full/api/sat-change/scan?${qs.toString()}`, { cache: 'no-store' });
      const data = await res.json().catch(() => ({}));
      if (!res.ok || !data?.ready) {
        metaEl.innerHTML = `<span style="color:#fca5a5;">${esc(data?.error || `Scan failed (HTTP ${res.status})`)}</span>`;
        return;
      }
      scanData = data;
      renderScanResults();
      ensureLayers(true);

      const map = getMap();
      if (map && Array.isArray(data.bbox) && data.bbox.length === 4) {
        map.fitBounds([[data.bbox[0], data.bbox[1]], [data.bbox[2], data.bbox[3]]], { padding: 70, duration: 800, maxZoom: 12.8 });
      }
    } catch {
      metaEl.innerHTML = '<span style="color:#fca5a5;">Network error while fetching satellite data.</span>';
    } finally {
      scanning = false;
      scanZoneBtn.disabled = false;
      scanViewBtn.disabled = false;
    }
  }

  async function loadZones() {
    try {
      const res = await fetch('/full/api/sat-change/zones', { cache: 'no-store' });
      if (!res.ok) return;
      const data = await res.json();
      zones = data.zones || [];
      if (zones.length) {
        zoneSel.innerHTML = zones.map((z) => `<option value="${esc(z.id)}">${esc(z.name)}${z.cached ? ' ✓' : ''}</option>`).join('');
      }
    } catch {}
  }

  function setEnabled(next) {
    enabled = Boolean(next);
    btn.setAttribute('aria-pressed', String(enabled));
    card.hidden = !enabled;
    if (enabled) {
      if (customPos) applyPos(customPos);
      if (!zones.length) loadZones();
      if (scanData?.ready) ensureLayers(false);
    } else {
      removeLayers();
    }
  }

  btn.addEventListener('click', () => setEnabled(!enabled));
  closeBtn.addEventListener('click', () => setEnabled(false));

  monthBtns.forEach((b) => b.addEventListener('click', () => {
    months = Number(b.getAttribute('data-sc-months')) || 6;
    monthBtns.forEach((x) => x.setAttribute('aria-pressed', String(x === b)));
  }));

  scanZoneBtn.addEventListener('click', () => {
    runScan({ zoneId: zoneSel.value || 'klang_port' });
  });

  scanViewBtn.addEventListener('click', () => {
    const map = getMap();
    if (!map || !map.getBounds) {
      metaEl.textContent = 'Map is still loading. Try again in a moment.';
      return;
    }
    const b = map.getBounds();
    runScan({ bbox: [b.getWest(), b.getSouth(), b.getEast(), b.getNorth()] });
  });

  filterBtns.forEach((b) => b.addEventListener('click', () => {
    activeFilter = b.getAttribute('data-sc-filter') || 'all';
    filterBtns.forEach((x) => x.setAttribute('aria-pressed', String(x === b)));
    renderScanResults();
    if (scanData?.ready) ensureLayers(true);
  }));

  async function runAiTriage(force = false) {
    if (aiRunning || !scanData?.scan_key) return;
    aiRunning = true;
    aiBtn.disabled = true;
    scanZoneBtn.disabled = true;
    scanViewBtn.disabled = true;
    aiBtn.textContent = '✨ AI inspecting Before/After satellite photos… (~12–20s)';
    try {
      const res = await fetch('/full/api/sat-change/ai-triage', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ key: scanData.scan_key, force }),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok || !data?.ready) {
        aiBtn.textContent = data?.error || 'AI filter failed — try again';
        return;
      }
      scanData = data;
      hideUnlikelyEl.checked = true;
      renderScanResults();
      ensureLayers(true);
    } catch {
      aiBtn.textContent = 'Network error — retry AI Filter';
    } finally {
      aiRunning = false;
      scanZoneBtn.disabled = false;
      scanViewBtn.disabled = false;
      aiBtn.disabled = !(scanData?.counts?.total > 0);
    }
  }

  aiBtn.addEventListener('click', () => runAiTriage(Boolean(scanData?.ai_triage?.completed)));
  hideUnlikelyEl.addEventListener('change', () => {
    renderScanResults();
    if (scanData?.ready) ensureLayers(true);
  });

  opacityEl.addEventListener('input', () => {
    const map = getMap();
    if (map && map.getLayer?.(SC_RASTER_LAYER)) {
      map.setPaintProperty(SC_RASTER_LAYER, 'raster-opacity', Number(opacityEl.value) / 100);
    }
  });
})();
