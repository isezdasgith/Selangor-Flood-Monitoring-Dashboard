// Toggleable 48-hour AI Ensemble Storm Watch (ECMWF AIFS ENS 51 members via dynamical.org
// + live official METMalaysia warnings + one-click 30m Copernicus DEM terrain runoff preview).
(() => {
  if (document.getElementById('selangor-storm-watch-ui')) return;

  const SW_SOURCE_ID = 'selangor-storm-watch-src';
  const SW_FILL_LAYER_ID = 'selangor-storm-watch-fill';
  const SW_OUTLINE_LAYER_ID = 'selangor-storm-watch-outline';
  const SW_WIND_LAYER_ID = 'selangor-storm-watch-wind';
  const SW_PEAK_DIST_GLOW_ID = 'selangor-storm-watch-peak-dist-glow';
  const SW_PEAK_DIST_LINE_ID = 'selangor-storm-watch-peak-dist-line';
  const SW_DEM_SRC_ID = 'selangor-storm-watch-dem-src';
  const SW_DEM_FILL_ID = 'selangor-storm-watch-dem-fill';
  const SW_DEM_FLOW_ID = 'selangor-storm-watch-dem-flow';
  const SW_DEM_PIN_ID = 'selangor-storm-watch-dem-pin';

  const style = document.createElement('style');
  style.id = 'selangor-storm-watch-style';
  style.textContent = `
    #selangor-storm-watch-ui {
      position: fixed;
      z-index: 998;
      bottom: max(2.25rem, env(safe-area-inset-bottom));
      right: 26.5rem;
      display: flex;
      align-items: center;
      pointer-events: none;
    }
    #selangor-storm-watch-ui > * { pointer-events: auto; }
    #selangor-storm-watch-toggle {
      border: 1px solid #4f46e5;
      border-radius: .45rem;
      background: #171d3a;
      color: #e0e7ff;
      padding: .36rem .68rem;
      cursor: pointer;
      font: 12px/1.45 system-ui, -apple-system, sans-serif;
      font-weight: 500;
      white-space: nowrap;
      transition: background 140ms ease, border-color 140ms ease, box-shadow 140ms ease;
    }
    #selangor-storm-watch-toggle:hover {
      background: #232d5c;
      border-color: #818cf8;
    }
    #selangor-storm-watch-toggle[aria-pressed="true"] {
      background: #4f46e5;
      border-color: #a5b4fc;
      color: #ffffff;
      box-shadow: 0 0 14px rgba(99, 102, 241, 0.48);
    }
    #selangor-storm-watch-card[hidden],
    #selangor-storm-watch-bar[hidden],
    #selangor-storm-watch-tip[hidden] { display: none !important; }
    #selangor-storm-watch-tip {
      position: fixed;
      z-index: 1005;
      max-width: 17.5rem;
      padding: 8px 10px;
      border-radius: 9px;
      border: 1px solid rgba(129, 140, 248, 0.55);
      background: rgba(11, 18, 32, 0.96);
      backdrop-filter: blur(8px);
      -webkit-backdrop-filter: blur(8px);
      box-shadow: 0 10px 28px rgba(0, 0, 0, 0.62);
      color: #e2e8f0;
      font: 11px/1.45 system-ui, -apple-system, sans-serif;
      pointer-events: none;
    }
    #selangor-storm-watch-tip.pinned { pointer-events: auto; }
    .sw-tip-head {
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 8px;
      margin-bottom: 3px;
    }
    .sw-tip-head strong { color: #f8fafc; font-size: 11.5px; }
    .sw-tip-close {
      border: none;
      background: transparent;
      color: #94a3b8;
      cursor: pointer;
      font-size: 13px;
      line-height: 1;
      padding: 0 2px;
    }
    .sw-tip-close:hover { color: #ffffff; }
    .sw-tip-note {
      margin-top: 4px;
      padding-top: 4px;
      border-top: 1px solid rgba(148, 163, 184, 0.18);
      font-size: 9.8px;
      color: #94a3b8;
    }
    #selangor-storm-watch-card {
      position: fixed;
      left: 14px;
      bottom: max(5.2rem, calc(env(safe-area-inset-bottom) + 5.2rem));
      z-index: 996;
      width: min(23.5rem, calc(100vw - 28px));
      padding: 10px 12px;
      border-radius: 12px;
      border: 1px solid rgba(129, 140, 248, 0.36);
      background: rgba(13, 20, 34, 0.94);
      backdrop-filter: blur(10px);
      -webkit-backdrop-filter: blur(10px);
      box-shadow: 0 14px 36px rgba(0, 0, 0, 0.56);
      color: #e2e8f0;
      font: 11.5px/1.4 system-ui, -apple-system, sans-serif;
      display: flex;
      flex-direction: column;
      gap: 7px;
    }
    .sw-head {
      display: flex;
      align-items: flex-start;
      justify-content: space-between;
      gap: 8px;
      cursor: grab;
      user-select: none;
      -webkit-user-select: none;
      touch-action: none;
    }
    .sw-head:active { cursor: grabbing; }
    .sw-grip {
      color: #64748b;
      margin-right: 4px;
      font-size: 12px;
      letter-spacing: -1px;
    }
    .sw-title {
      display: flex;
      flex-direction: column;
      gap: 1px;
    }
    .sw-title strong { font-size: 12.5px; color: #f8fafc; letter-spacing: 0.01em; }
    .sw-sub { font-size: 10px; color: #94a3b8; }
    .sw-head-actions { display: flex; gap: 4px; }
    .sw-head-actions button {
      border: 1px solid #334155;
      border-radius: 5px;
      background: #1e293b;
      color: #cbd5e1;
      padding: 2px 7px;
      font: 10.5px/1.3 system-ui, sans-serif;
      cursor: pointer;
    }
    .sw-head-actions button:hover { border-color: #818cf8; color: #ffffff; }
    .sw-warning {
      padding: 5px 8px;
      border-radius: 7px;
      border: 1px solid rgba(251, 191, 36, 0.45);
      background: rgba(120, 53, 15, 0.38);
      color: #fef3c7;
      font-size: 10.5px;
      line-height: 1.35;
    }
    .sw-warning strong { color: #fcd34d; }
    .sw-provider {
      display: grid;
      grid-template-columns: 1.25fr 1fr 1fr;
      gap: 4px;
      padding: 2px;
      border-radius: 7px;
      background: rgba(15, 23, 42, 0.72);
      border: 1px solid rgba(100, 116, 139, 0.35);
    }
    .sw-provider button {
      border: 1px solid transparent;
      border-radius: 5px;
      background: transparent;
      color: #94a3b8;
      padding: 3px 4px;
      font: 600 10px/1.15 system-ui, sans-serif;
      cursor: pointer;
      display: flex;
      flex-direction: column;
      align-items: center;
      gap: 1px;
    }
    .sw-provider button small {
      font-size: 8.6px;
      font-weight: 500;
      opacity: 0.82;
    }
    .sw-provider button[aria-pressed="true"][data-provider="combined"] {
      background: linear-gradient(135deg, #4f46e5, #0284c7);
      border-color: #818cf8;
      color: #ffffff;
    }
    .sw-provider button[aria-pressed="true"][data-provider="weathernext3"] {
      background: linear-gradient(135deg, #0f766e, #0284c7);
      border-color: #5eead4;
      color: #ffffff;
    }
    .sw-provider button[aria-pressed="true"][data-provider="ecmwf_aifs_ens"] {
      background: #334155;
      border-color: #94a3b8;
      color: #ffffff;
    }
    .sw-agree-row {
      margin-top: 4px;
      padding-top: 4px;
      border-top: 1px solid rgba(148, 163, 184, 0.18);
      display: flex;
      flex-wrap: wrap;
      align-items: center;
      justify-content: space-between;
      gap: 4px;
      font-size: 9.8px;
    }
    .sw-agree-badge {
      display: inline-flex;
      align-items: center;
      gap: 3px;
      padding: 1px 6px;
      border-radius: 999px;
      font-weight: 600;
      font-size: 9.5px;
    }
    .sw-agree-ok {
      background: rgba(16, 185, 129, 0.18);
      border: 1px solid rgba(52, 211, 153, 0.45);
      color: #6ee7b7;
    }
    .sw-agree-loc {
      background: rgba(56, 189, 248, 0.16);
      border: 1px solid rgba(56, 189, 248, 0.45);
      color: #7dd3fc;
    }
    .sw-agree-split {
      background: rgba(245, 158, 11, 0.18);
      border: 1px solid rgba(251, 191, 36, 0.45);
      color: #fde68a;
    }
    .sw-scenario {
      display: grid;
      grid-template-columns: 1fr 1fr;
      gap: 5px;
      background: rgba(15, 23, 42, 0.85);
      padding: 3px;
      border-radius: 8px;
      border: 1px solid #29384d;
    }
    .sw-scenario button {
      border: 1px solid transparent;
      border-radius: 6px;
      background: transparent;
      color: #94a3b8;
      padding: 4px 6px;
      font: 11px/1.3 system-ui, sans-serif;
      font-weight: 600;
      cursor: pointer;
      transition: background 120ms ease, color 120ms ease;
    }
    .sw-scenario button[aria-pressed="true"] {
      background: #2563eb;
      border-color: #60a5fa;
      color: #ffffff;
    }
    .sw-scenario button[data-scenario="p90"][aria-pressed="true"] {
      background: #c2410c;
      border-color: #fb923c;
    }
    .sw-chart-wrap {
      background: rgba(15, 23, 42, 0.65);
      border: 1px solid #263549;
      border-radius: 8px;
      padding: 6px 8px 4px;
    }
    .sw-chart-head {
      display: flex;
      justify-content: space-between;
      align-items: center;
      font-size: 10px;
      color: #94a3b8;
      margin-bottom: 3px;
    }
    .sw-chart-head strong { color: #e2e8f0; font-size: 10.5px; }
    .sw-svg { width: 100%; height: 84px; display: block; overflow: visible; }
    .sw-bar-hit { cursor: pointer; }
    .sw-readout {
      padding: 6px 8px;
      border-radius: 7px;
      background: rgba(30, 41, 59, 0.72);
      border: 1px solid #334155;
      font-size: 11px;
      color: #cbd5e1;
      line-height: 1.45;
    }
    .sw-readout strong { color: #f8fafc; }
    .sw-cat-Dry { color: #94a3b8 !important; }
    .sw-cat-Light { color: #38bdf8 !important; }
    .sw-cat-Moderate { color: #facc15 !important; }
    .sw-cat-Heavy { color: #fb923c !important; }
    .sw-cat-Very { color: #f87171 !important; }
    .sw-scale-row {
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 8px;
    }
    .sw-scale {
      flex: 1;
      display: grid;
      grid-template-columns: repeat(4, 1fr);
      gap: 4px;
      font-size: 9.5px;
      color: #94a3b8;
      text-align: center;
    }
    .sw-wind-toggle {
      display: inline-flex;
      align-items: center;
      gap: 4px;
      font-size: 10px;
      color: #cbd5e1;
      cursor: pointer;
      white-space: nowrap;
      user-select: none;
    }
    .sw-wind-toggle input { accent-color: #818cf8; cursor: pointer; margin: 0; }
    .sw-scale-bar {
      height: 5px;
      border-radius: 999px;
      margin-bottom: 2px;
    }
    .sw-scale-sub {
      display: block;
      font-size: 8.5px;
      color: #64748b;
      line-height: 1.15;
    }
    .sw-foot {
      display: flex;
      gap: 6px;
      align-items: center;
    }
    .sw-dem-btn {
      flex: 1;
      border: 1px solid #2b7a6f;
      border-radius: 7px;
      background: #102a29;
      color: #ccfbf1;
      padding: 5px 8px;
      font: 11px/1.3 system-ui, sans-serif;
      font-weight: 600;
      cursor: pointer;
    }
    .sw-dem-btn:hover { background: #16403d; border-color: #5eead4; }
    .sw-dem-btn[aria-pressed="true"] {
      background: #0f766e;
      border-color: #5eead4;
      color: #ffffff;
    }
    .sw-meta {
      font-size: 9.5px;
      color: #64748b;
      display: flex;
      justify-content: space-between;
      gap: 6px;
    }
    #selangor-storm-watch-bar {
      position: fixed;
      left: 50%;
      bottom: max(5.2rem, calc(env(safe-area-inset-bottom) + 5.2rem));
      transform: translateX(-50%);
      z-index: 43;
      display: flex;
      align-items: center;
      gap: 5px;
      padding: 5px 10px;
      border-radius: 10px;
      border: 1px solid rgba(129, 140, 248, 0.45);
      background: rgba(13, 20, 34, 0.94);
      backdrop-filter: blur(8px);
      color: #e2e8f0;
      font: 11px/1.3 system-ui, -apple-system, sans-serif;
      box-shadow: 0 10px 28px rgba(0, 0, 0, 0.52);
      white-space: nowrap;
      max-width: calc(100vw - 24px);
    }
    #selangor-storm-watch-bar button {
      border: 1px solid #3c4d66;
      border-radius: 6px;
      background: #1c283d;
      color: #dbeafe;
      font: inherit;
      font-weight: 600;
      padding: 3px 8px;
      cursor: pointer;
    }
    #selangor-storm-watch-bar button:hover { background: #283a59; border-color: #818cf8; }
    #selangor-storm-watch-bar button.sw-play {
      width: 28px;
      padding: 3px 0;
      text-align: center;
      background: #312e81;
      border-color: #818cf8;
      color: #ffffff;
    }
    #selangor-storm-watch-bar button.sw-step {
      width: 24px;
      padding: 2px 0 3px;
      text-align: center;
      font-size: 13px;
      font-weight: 700;
      line-height: 1;
    }
    #selangor-storm-watch-bar button:disabled {
      opacity: 0.38;
      cursor: default;
      pointer-events: none;
    }
    #selangor-storm-watch-bar button[aria-pressed="true"] {
      background: #4f46e5;
      border-color: #a5b4fc;
      color: #ffffff;
    }
    #selangor-storm-watch-bar input[type="range"] {
      width: 82px;
      accent-color: #6366f1;
      cursor: pointer;
    }
    .sw-bar-time {
      color: #c7d2fe;
      font-size: 10.5px;
      font-weight: 600;
      min-width: 96px;
      text-align: right;
    }
    @media (max-width: 900px) {
      #selangor-storm-watch-card { left: 10px; bottom: 105px; }
      #selangor-storm-watch-bar { bottom: 56px; padding: 5px 8px; }
      #selangor-storm-watch-bar input[type="range"] { width: 70px; }
      .sw-bar-time { display: none; }
    }
  `;
  (document.head || document.documentElement).appendChild(style);

  // Bottom-right dock button (aligned automatically alongside DEM / Pothole / Hermes).
  const root = document.createElement('div');
  root.id = 'selangor-storm-watch-ui';
  const toggleBtn = document.createElement('button');
  toggleBtn.id = 'selangor-storm-watch-toggle';
  toggleBtn.type = 'button';
  toggleBtn.textContent = 'Storm Watch (AI)';
  toggleBtn.title = '48-hour AI Ensemble Storm Watch (Combined WeatherNext 3 + ECMWF AIFS · 115 AI members + METMalaysia warnings)';
  toggleBtn.setAttribute('aria-pressed', 'false');
  root.appendChild(toggleBtn);

  // Left floating Storm Watch card.
  const card = document.createElement('div');
  card.id = 'selangor-storm-watch-card';
  card.hidden = true;
  card.innerHTML = `
    <div class="sw-head" title="Drag to move Storm Watch panel">
      <div class="sw-title">
        <strong><span class="sw-grip" aria-hidden="true">⋮⋮</span>Storm Watch · 48h AI Ensemble</strong>
        <span class="sw-sub" data-sw-model>Combined (WeatherNext 3 + ECMWF AIFS) · 115 AI members</span>
      </div>
      <div class="sw-head-actions">
        <button type="button" data-sw-refresh title="Refresh latest ensemble run">↻</button>
        <button type="button" data-sw-close>Close</button>
      </div>
    </div>
    <div class="sw-warning" data-sw-warning hidden></div>
    <div class="sw-provider" data-sw-provider-bar role="group" aria-label="AI Weather Model">
      <button type="button" data-provider="combined" aria-pressed="true" title="Combined Multi-Model Ensemble: Google WeatherNext 3 (64) + ECMWF AIFS (51) = 115 AI members on a common 6h scale"><span>Combined</span><small>WN3 + AIFS · 115</small></button>
      <button type="button" data-provider="weathernext3" aria-pressed="false" title="Google DeepMind WeatherNext 3 (0.1° ~10 km · hourly · 64 members)"><span>WeatherNext 3</span><small>0.1° · 1h</small></button>
      <button type="button" data-provider="ecmwf_aifs_ens" aria-pressed="false" title="ECMWF AIFS ENS open data (0.25° ~25 km · 6h · 51 members)"><span>ECMWF AIFS</span><small>0.25° · 6h</small></button>
    </div>
    <div class="sw-scenario" role="group" aria-label="Ensemble scenario">
      <button type="button" data-scenario="p50" aria-pressed="true">Likely (p50)</button>
      <button type="button" data-scenario="p90" aria-pressed="false">Worst-Case (p90)</button>
    </div>
    <div class="sw-chart-wrap">
      <div class="sw-chart-head">
        <strong data-sw-chart-title>Selangor Peak Rain (mm / hr)</strong>
        <span data-sw-band-note>Shaded: p10–p90 spread</span>
      </div>
      <svg class="sw-svg" viewBox="0 0 320 84" data-sw-svg></svg>
    </div>
    <div class="sw-readout" data-sw-readout>Loading AI ensemble forecast for Selangor…</div>
    <div class="sw-scale-row">
      <div class="sw-scale" title="Aligned to official JPS Malaysia local rain-gauge intensity (mm/hr)">
        <div><div class="sw-scale-bar" style="background:#38bdf8;"></div>Light<span class="sw-scale-sub">1–10/h</span></div>
        <div><div class="sw-scale-bar" style="background:#facc15;"></div>Mod<span class="sw-scale-sub">11–30/h</span></div>
        <div><div class="sw-scale-bar" style="background:#fb923c;"></div>Heavy<span class="sw-scale-sub">31–60/h</span></div>
        <div><div class="sw-scale-bar" style="background:#ef4444;"></div>V.Heavy<span class="sw-scale-sub">&gt;60/h</span></div>
      </div>
      <label class="sw-wind-toggle" title="Toggle 10m surface wind direction arrows">
        <input type="checkbox" checked data-sw-wind-chk>
        <span>→ Wind</span>
      </label>
    </div>
    <div class="sw-foot">
      <button type="button" class="sw-dem-btn" data-sw-dem aria-pressed="false">Preview Peak on 30m DEM Terrain</button>
    </div>
    <div class="sw-meta">
      <span data-sw-init>Run: —</span>
      <span data-sw-source>Google DeepMind · GCS Zarr</span>
    </div>
  `;

  // Bottom timeline playback bar.
  const bar = document.createElement('div');
  bar.id = 'selangor-storm-watch-bar';
  bar.hidden = true;
  bar.innerHTML = `
    <button type="button" class="sw-play" data-sw-play aria-pressed="false" title="Animate 48h incoming rain">▶</button>
    <div data-sw-jumps style="display:flex;gap:4px;"></div>
    <button type="button" class="sw-step" data-sw-prev title="Previous time step" aria-label="Previous time step">−</button>
    <input type="range" min="0" max="15" step="1" value="0" data-sw-slider aria-label="Storm Watch forecast step">
    <button type="button" class="sw-step" data-sw-next title="Next time step" aria-label="Next time step">+</button>
    <span class="sw-bar-time" data-sw-time>—</span>
  `;

  // Hover / tap tooltip attached to the forecast peak pinpoint on the map.
  const tip = document.createElement('div');
  tip.id = 'selangor-storm-watch-tip';
  tip.hidden = true;

  (document.body || document.documentElement).append(root, card, bar, tip);

  const modelEl = card.querySelector('[data-sw-model]');
  const warningEl = card.querySelector('[data-sw-warning]');
  const chartTitleEl = card.querySelector('[data-sw-chart-title]');
  const svgEl = card.querySelector('[data-sw-svg]');
  const readoutEl = card.querySelector('[data-sw-readout]');
  const initEl = card.querySelector('[data-sw-init]');
  const sourceEl = card.querySelector('[data-sw-source]');
  const providerBarEl = card.querySelector('[data-sw-provider-bar]');
  const providerBtns = Array.from(card.querySelectorAll('[data-provider]'));
  const demBtn = card.querySelector('[data-sw-dem]');
  const windChk = card.querySelector('[data-sw-wind-chk]');
  const refreshBtn = card.querySelector('[data-sw-refresh]');
  const closeBtn = card.querySelector('[data-sw-close]');
  const scenarioBtns = Array.from(card.querySelectorAll('[data-scenario]'));

  const playBtn = bar.querySelector('[data-sw-play]');
  const jumpsHost = bar.querySelector('[data-sw-jumps]');
  const prevStepBtn = bar.querySelector('[data-sw-prev]');
  const stepSlider = bar.querySelector('[data-sw-slider]');
  const nextStepBtn = bar.querySelector('[data-sw-next]');
  const timeEl = bar.querySelector('[data-sw-time]');

  let enabled = false;
  let showWind = true;
  let provider = 'auto';
  let activeProvider = 'combined';
  let scenario = 'p50';
  let stepIdx = 0;
  let payloadByKey = {};
  const currentPayload = () => payloadByKey[`${activeProvider}:${scenario}`] || null;
  let playTimer = null;
  let demPreviewOn = false;
  let lastDemGeoJson = null;
  let mapBound = null;
  let tipPinned = false;
  let tipHovering = false;
  let customCardPos = null; // { left, top } once user drags the card
  const POS_STORAGE_KEY = 'selangor_storm_watch_card_pos_v1';

  function clampCardPos(left, top) {
    const rect = card.getBoundingClientRect();
    const w = rect.width || 340;
    const h = rect.height || 360;
    const margin = 8;
    const maxL = Math.max(margin, window.innerWidth - w - margin);
    const maxT = Math.max(margin, window.innerHeight - h - margin);
    return {
      left: Math.round(Math.min(maxL, Math.max(margin, left))),
      top: Math.round(Math.min(maxT, Math.max(margin, top))),
    };
  }

  function applyCardPos(pos) {
    if (!pos) return;
    const clamped = clampCardPos(pos.left, pos.top);
    customCardPos = clamped;
    card.style.left = `${clamped.left}px`;
    card.style.top = `${clamped.top}px`;
    card.style.bottom = 'auto';
    card.style.right = 'auto';
  }

  try {
    const saved = JSON.parse(localStorage.getItem(POS_STORAGE_KEY) || 'null');
    if (saved && Number.isFinite(saved.left) && Number.isFinite(saved.top)) {
      customCardPos = saved;
    }
  } catch {}

  const cardHead = card.querySelector('.sw-head');
  if (cardHead) {
    let dragging = false;
    let dragOffX = 0;
    let dragOffY = 0;
    cardHead.addEventListener('pointerdown', (ev) => {
      if (ev.button !== 0 || ev.target.closest('button')) return;
      const rect = card.getBoundingClientRect();
      dragging = true;
      dragOffX = ev.clientX - rect.left;
      dragOffY = ev.clientY - rect.top;
      cardHead.setPointerCapture?.(ev.pointerId);
      ev.preventDefault();
    });
    cardHead.addEventListener('pointermove', (ev) => {
      if (!dragging) return;
      applyCardPos({ left: ev.clientX - dragOffX, top: ev.clientY - dragOffY });
    });
    const endDrag = (ev) => {
      if (!dragging) return;
      dragging = false;
      try { cardHead.releasePointerCapture?.(ev.pointerId); } catch {}
      if (customCardPos) {
        try { localStorage.setItem(POS_STORAGE_KEY, JSON.stringify(customCardPos)); } catch {}
      }
    };
    cardHead.addEventListener('pointerup', endDrag);
    cardHead.addEventListener('pointercancel', endDrag);
  }

  function getMap() {
    return window.__selangorDashboardViz?.getMap?.() || null;
  }

  function findStormInsertBefore(map) {
    // Place Storm Watch strictly below selangor-state-mask so rain & wind arrows are
    // cleanly clipped to Selangor's exact border from the very first frame (no bleed outside!).
    const layers = map?.getStyle?.()?.layers || [];
    const prefixes = [
      'layer-selangor-state-mask',
      'selangor-live-runoff-fill',
      'selangor-rain-sim-fill',
      'layer-selangor-flood-forecast-districts',
      'layer-selangor-jps-rivers',
    ];
    for (const pref of prefixes) {
      const hit = layers.find((l) => l.id && l.id.startsWith(pref));
      if (hit) return hit.id;
    }
    return undefined;
  }

  function findInsertBefore(map) {
    const layers = map?.getStyle?.()?.layers || [];
    const prefixes = [
      'selangor-live-runoff-fill',
      'selangor-rain-sim-fill',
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

  function hidePeakTip() {
    tipPinned = false;
    tipHovering = false;
    tip.hidden = true;
    tip.classList.remove('pinned');
  }

  function showPeakTip(lngLat, pinned = false) {
    const map = getMap();
    const data = currentPayload();
    const t = data?.timeline?.[stepIdx];
    if (!map || !t) return;
    const is1h = data.unit_mode === 'mm_1h';
    const pk = scenario === 'p90' ? t.peak_p90 : t.peak_p50;
    const val = is1h
      ? (scenario === 'p90' ? t.selangor_p90_mm_1h : t.selangor_p50_mm_1h)
      : (scenario === 'p90' ? t.selangor_p90_mm_6h : t.selangor_p50_mm_6h);
    const cutoff = is1h ? 0.5 : 2.5;
    if (val < cutoff) {
      hidePeakTip();
      return;
    }
    const est1h = scenario === 'p90' ? t.p90_est_1h : t.p50_est_1h;
    const cat = scenario === 'p90' ? t.p90_category : t.p50_category;
    const catClass = 'sw-cat-' + cat.split(' ')[0];
    const agree = scenario === 'p90'
      ? `${t.agree_heavy_pct}% of ${data.ensemble_members} AI members ≥ Moderate/Heavy`
      : `${t.agree_mod_pct}% of ${data.ensemble_members} AI members predict rain`;
    const unitLbl = is1h ? 'mm/hr' : 'mm/6h';
    const gridLbl = is1h ? '~10 km' : (data.provider === 'combined' ? 'blended 0.1°+0.25°' : '~25 km');
    const mc = data.provider === 'combined' ? t.model_compare : null;
    let mcLine = '';
    if (mc) {
      const mLbl = scenario === 'p90' ? mc.p90_label : mc.p50_label;
      const wv = (scenario === 'p90' ? mc.wn3_p90_mm_6h : mc.wn3_p50_mm_6h).toFixed(1);
      const av = (scenario === 'p90' ? mc.aifs_p90_mm_6h : mc.aifs_p50_mm_6h).toFixed(1);
      const wd = scenario === 'p90' ? mc.wn3_p90_district : mc.wn3_p50_district;
      const ad = scenario === 'p90' ? mc.aifs_p90_district : mc.aifs_p50_district;
      const locBit = wd && ad ? ` · WN3 ${wd} ${wv} vs AIFS ${ad} ${av} mm/6h` : ` · WN3 ${wv} vs AIFS ${av} mm/6h`;
      mcLine = `<div style="color:#a5b4fc;font-size:10px;">${mLbl}${locBit}</div>`;
    }

    tip.innerHTML =
      `<div class="sw-tip-head">` +
      `<strong>Peak Rain Core · ${pk.district}</strong>` +
      `${pinned ? '<button type="button" class="sw-tip-close" aria-label="Close tooltip">×</button>' : ''}` +
      `</div>` +
      `<div><strong class="${catClass}">${val.toFixed(1)} ${unitLbl} (${cat})</strong> · burst ~<strong>${est1h} mm/hr</strong></div>` +
      `<div style="color:#cbd5e1;">Confidence: ${agree}</div>` +
      `${mcLine}` +
      `<div style="color:#94a3b8;font-size:10px;">${t.valid_myt} · ${scenario === 'p90' ? 'Worst-Case p90' : 'Likely p50'}</div>` +
      `<div class="sw-tip-note">Pin marks the center of the ${gridLbl} rain core.</div>`;

    tip.classList.toggle('pinned', pinned);
    tip.hidden = false;
    if (pinned) {
      tip.querySelector('.sw-tip-close')?.addEventListener('click', (e) => {
        e.stopPropagation();
        hidePeakTip();
      });
    }

    const pt = map.project(lngLat || [pk.lon, pk.lat]);
    const canvasRect = map.getCanvas?.()?.getBoundingClientRect?.() || { left: 0, top: 0 };
    const screenX = canvasRect.left + pt.x;
    const screenY = canvasRect.top + pt.y;
    const tw = tip.offsetWidth || 240;
    const th = tip.offsetHeight || 110;
    const left = Math.max(10, Math.min(window.innerWidth - tw - 10, screenX + 14));
    const top = Math.max(10, Math.min(window.innerHeight - th - 10, screenY - th - 14));
    tip.style.left = `${Math.round(left)}px`;
    tip.style.top = `${Math.round(top)}px`;
  }

  function findPeakDistInsertBefore(map) {
    const layers = map?.getStyle?.()?.layers || [];
    const prefixes = [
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

  function removeStormLayers() {
    hidePeakTip();
    const map = getMap();
    if (!map) return;
    try {
      for (const lid of [SW_PEAK_DIST_LINE_ID, SW_PEAK_DIST_GLOW_ID, SW_WIND_LAYER_ID, SW_OUTLINE_LAYER_ID, SW_FILL_LAYER_ID]) {
        if (map.getLayer?.(lid)) map.removeLayer(lid);
      }
      if (map.getSource?.(SW_SOURCE_ID)) map.removeSource(SW_SOURCE_ID);
    } catch {}
  }

  function clearDemPreview() {
    demPreviewOn = false;
    lastDemGeoJson = null;
    demBtn.setAttribute('aria-pressed', 'false');
    demBtn.textContent = 'Preview Peak on 30m DEM Terrain';
    const map = getMap();
    if (!map) return;
    try {
      for (const lid of [SW_DEM_PIN_ID, SW_DEM_FLOW_ID, SW_DEM_FILL_ID]) {
        if (map.getLayer?.(lid)) map.removeLayer(lid);
      }
      if (map.getSource?.(SW_DEM_SRC_ID)) map.removeSource(SW_DEM_SRC_ID);
    } catch {}
  }

  let frameRetryTimer = null;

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

  function drawDemPreview(fc) {
    const map = getMap();
    if (!map || !fc) return;
    lastDemGeoJson = fc;
    if (!isStyleReady(map)) return;
    try {
      if (!map.getSource(SW_DEM_SRC_ID)) {
        map.addSource(SW_DEM_SRC_ID, { type: 'geojson', data: fc });
      } else {
        map.getSource(SW_DEM_SRC_ID).setData(fc);
      }
      const beforeId = findInsertBefore(map);
      if (!map.getLayer(SW_DEM_FILL_ID)) {
        map.addLayer({
          id: SW_DEM_FILL_ID,
          type: 'fill',
          source: SW_DEM_SRC_ID,
          filter: ['==', ['get', 'kind'], 'flood'],
          paint: {
            'fill-color': ['coalesce', ['get', 'fill'], '#f97316'],
            'fill-opacity': ['coalesce', ['get', 'fill_opacity'], 0.3],
          },
        }, beforeId);
      }
      if (!map.getLayer(SW_DEM_FLOW_ID)) {
        map.addLayer({
          id: SW_DEM_FLOW_ID,
          type: 'line',
          source: SW_DEM_SRC_ID,
          filter: ['==', ['get', 'kind'], 'flow'],
          paint: { 'line-color': '#38bdf8', 'line-width': 2.2, 'line-dasharray': [2, 2], 'line-opacity': 0.9 },
        });
      }
      if (!map.getLayer(SW_DEM_PIN_ID)) {
        map.addLayer({
          id: SW_DEM_PIN_ID,
          type: 'circle',
          source: SW_DEM_SRC_ID,
          filter: ['==', ['get', 'kind'], 'center'],
          paint: {
            'circle-radius': 8,
            'circle-color': ['coalesce', ['get', 'color'], '#f97316'],
            'circle-stroke-color': '#ffffff',
            'circle-stroke-width': 2.2,
          },
        });
      }
    } catch {}
  }

  function drawStormFrame(fc) {
    const map = getMap();
    if (!map || !fc) return;
    if (!isStyleReady(map)) {
      clearTimeout(frameRetryTimer);
      frameRetryTimer = setTimeout(() => {
        const cur = currentPayload();
        if (enabled && cur?.frames?.[stepIdx]) drawStormFrame(cur.frames[stepIdx]);
      }, 200);
      return;
    }
    try {
      if (map.getSource?.(SW_SOURCE_ID)) {
        map.getSource(SW_SOURCE_ID).setData(fc);
      } else {
        map.addSource(SW_SOURCE_ID, { type: 'geojson', data: fc });
      }
    } catch {
      clearTimeout(frameRetryTimer);
      frameRetryTimer = setTimeout(() => {
        const cur = currentPayload();
        if (enabled && cur?.frames?.[stepIdx]) drawStormFrame(cur.frames[stepIdx]);
      }, 250);
      return;
    }
    const beforeId = findStormInsertBefore(map);
    if (!map.getLayer(SW_FILL_LAYER_ID)) {
      map.addLayer({
        id: SW_FILL_LAYER_ID,
        type: 'fill',
        source: SW_SOURCE_ID,
        filter: ['==', ['get', 'kind'], 'rain'],
        paint: {
          'fill-color': ['coalesce', ['get', 'fill'], '#38bdf8'],
          'fill-opacity': ['coalesce', ['get', 'fill_opacity'], 0.25],
        },
      }, beforeId);
    } else if (beforeId) {
      try { map.moveLayer(SW_FILL_LAYER_ID, beforeId); } catch {}
    }
    // Graduated isohyet contour outlines around each rain band: faint/thin for weak fringes,
    // progressively bolder, thicker & higher-contrast for heavier centralized rain cores.
    if (!map.getLayer(SW_OUTLINE_LAYER_ID)) {
      map.addLayer({
        id: SW_OUTLINE_LAYER_ID,
        type: 'line',
        source: SW_SOURCE_ID,
        filter: ['==', ['get', 'kind'], 'rain'],
        paint: {
          'line-color': ['coalesce', ['get', 'fill'], '#38bdf8'],
          'line-width': [
            'interpolate', ['linear'], ['coalesce', ['get', 'band'], 0],
            0, 0.9,
            1, 1.4,
            2, 2.2,
            3, 2.7,
            5, 3.2,
            7, 3.6,
          ],
          'line-opacity': [
            'interpolate', ['linear'], ['coalesce', ['get', 'band'], 0],
            0, 0.24,
            1, 0.46,
            2, 0.80,
            3, 0.92,
            5, 0.98,
            7, 1.0,
          ],
        },
      }, beforeId);
    } else if (beforeId) {
      try { map.moveLayer(SW_OUTLINE_LAYER_ID, beforeId); } catch {}
    }
    if (!map.getLayer(SW_WIND_LAYER_ID)) {
      map.addLayer({
        id: SW_WIND_LAYER_ID,
        type: 'line',
        source: SW_SOURCE_ID,
        filter: ['==', ['get', 'kind'], 'wind'],
        layout: { visibility: showWind ? 'visible' : 'none' },
        paint: {
          'line-color': ['case', ['get', 'in_rain'], 'rgba(248, 250, 252, 0.80)', 'rgba(148, 163, 184, 0.50)'],
          'line-width': ['case', ['get', 'in_rain'], 1.5, 1.15],
        },
      }, beforeId);
    } else {
      map.setLayoutProperty(SW_WIND_LAYER_ID, 'visibility', showWind ? 'visible' : 'none');
      if (beforeId) {
        try { map.moveLayer(SW_WIND_LAYER_ID, beforeId); } catch {}
      }
    }
    // Glowing peak-district boundary highlight rendered directly from Storm Watch's own GeoJSON source
    // so it always displays reliably above the state mask and below JPS station dots.
    const peakDistBefore = findPeakDistInsertBefore(map);
    if (!map.getLayer(SW_PEAK_DIST_GLOW_ID)) {
      map.addLayer({
        id: SW_PEAK_DIST_GLOW_ID,
        type: 'line',
        source: SW_SOURCE_ID,
        filter: ['==', ['get', 'kind'], 'peak-district'],
        layout: { 'line-join': 'round', 'line-cap': 'round' },
        paint: {
          'line-color': ['coalesce', ['get', 'color'], '#3b82f6'],
          'line-width': 7.5,
          'line-opacity': 0.34,
          'line-blur': 3,
        },
      }, peakDistBefore);
    }
    if (!map.getLayer(SW_PEAK_DIST_LINE_ID)) {
      map.addLayer({
        id: SW_PEAK_DIST_LINE_ID,
        type: 'line',
        source: SW_SOURCE_ID,
        filter: ['==', ['get', 'kind'], 'peak-district'],
        layout: { 'line-join': 'round', 'line-cap': 'round' },
        paint: {
          'line-color': ['coalesce', ['get', 'color'], '#3b82f6'],
          'line-width': 2.8,
          'line-opacity': 0.96,
        },
      }, peakDistBefore);
    }
    if (mapBound !== map) {
      mapBound = map;
      map.on('styledata', () => {
        if (!enabled) return;
        const cur = currentPayload();
        if (cur?.frames?.[stepIdx] && !map.getSource(SW_SOURCE_ID)) {
          drawStormFrame(cur.frames[stepIdx]);
        }
        if (demPreviewOn && lastDemGeoJson && !map.getSource(SW_DEM_SRC_ID)) {
          drawDemPreview(lastDemGeoJson);
        }
      });
    }
  }

  function stopPlayback() {
    if (playTimer) {
      clearInterval(playTimer);
      playTimer = null;
    }
    playBtn.setAttribute('aria-pressed', 'false');
    playBtn.textContent = '▶';
  }

  function positionBars() {
    const forecastBar = document.getElementById('selangor-flood-outlook-bar');
    const fbVisible = Boolean(forecastBar && !forecastBar.hidden);
    if (fbVisible) {
      bar.style.bottom = 'max(8.2rem, calc(env(safe-area-inset-bottom) + 8.2rem))';
      if (!customCardPos) card.style.bottom = 'max(11.2rem, calc(env(safe-area-inset-bottom) + 11.2rem))';
    } else {
      bar.style.bottom = 'max(5.2rem, calc(env(safe-area-inset-bottom) + 5.2rem))';
      if (!customCardPos) card.style.bottom = 'max(8.3rem, calc(env(safe-area-inset-bottom) + 8.3rem))';
    }
    if (customCardPos && !card.hidden) {
      applyCardPos(customCardPos);
    }
  }

  function renderChart(timeline, is1h) {
    if (!timeline?.length) {
      svgEl.innerHTML = '';
      return;
    }
    const valOf = (t, key) => is1h
      ? (key === 'p90' ? (t.selangor_p90_mm_1h ?? 0) : (key === 'p10' ? (t.selangor_p10_mm_1h ?? 0) : (t.selangor_p50_mm_1h ?? 0)))
      : (key === 'p90' ? (t.selangor_p90_mm_6h ?? 0) : (key === 'p10' ? (t.selangor_p10_mm_6h ?? 0) : (t.selangor_p50_mm_6h ?? 0)));
    const W = 320, H = 84, padL = 24, padR = 6, padT = 10, padB = 18;
    const plotW = W - padL - padR;
    const plotH = H - padT - padB;
    const minCeiling = is1h ? 8 : 15;
    const maxVal = Math.max(minCeiling, ...timeline.map((t) => Math.max(valOf(t, 'p90'), valOf(t, 'p50')))) * 1.12;
    const n = timeline.length;
    const xOf = (i) => padL + (n > 1 ? (i / (n - 1)) * plotW : plotW / 2);
    const yOf = (v) => padT + plotH - (Math.max(0, v) / maxVal) * plotH;

    // Shaded p10–p90 uncertainty polygon.
    const upper = timeline.map((t, i) => `${xOf(i).toFixed(1)},${yOf(valOf(t, 'p90')).toFixed(1)}`).join(' ');
    const lower = [...timeline].reverse().map((t, ri) => `${xOf(n - 1 - ri).toFixed(1)},${yOf(valOf(t, 'p10')).toFixed(1)}`).join(' ');

    const gridLines = [0, Math.round(maxVal * 0.5), Math.round(maxVal * 0.9)].map((gv) => {
      const y = yOf(gv).toFixed(1);
      return `<line x1="${padL}" y1="${y}" x2="${W - padR}" y2="${y}" stroke="#1e293b" stroke-width="1"/>` +
        `<text x="${padL - 4}" y="${Number(y) + 3}" fill="#64748b" font-size="8.5" text-anchor="end">${gv}</text>`;
    }).join('');

    const barW = Math.max(3.5, Math.min(13, (plotW / n) * 0.62));
    const lblStride = Math.max(4, Math.round(n / 4));
    const bars = timeline.map((t, i) => {
      const val = valOf(t, scenario);
      const x = xOf(i);
      const y = yOf(val);
      const bh = Math.max(2, padT + plotH - y);
      const active = i === stepIdx;
      const fill = active
        ? (scenario === 'p90' ? '#fb923c' : '#60a5fa')
        : (scenario === 'p90' ? 'rgba(249,115,22,0.42)' : 'rgba(59,130,246,0.45)');
      const lbl = (i === 0 || i === n - 1 || i % lblStride === 0)
        ? `<text x="${x.toFixed(1)}" y="${H - 3}" fill="${active ? '#e2e8f0' : '#64748b'}" font-size="8.5" text-anchor="middle">${t.rel_label}</text>`
        : '';
      return `<g class="sw-bar-hit" data-bar-idx="${i}">` +
        `<rect x="${(x - barW / 2).toFixed(1)}" y="${y.toFixed(1)}" width="${barW.toFixed(1)}" height="${bh.toFixed(1)}" rx="1.5" fill="${fill}" stroke="${active ? '#ffffff' : 'none'}" stroke-width="${active ? '1' : '0'}"/>` +
        `<rect x="${(x - plotW / (2 * n)).toFixed(1)}" y="${padT}" width="${(plotW / n).toFixed(1)}" height="${plotH}" fill="transparent"/>` +
        `${lbl}</g>`;
    }).join('');

    const linePts = timeline.map((t, i) => `${xOf(i).toFixed(1)},${yOf(valOf(t, scenario)).toFixed(1)}`).join(' ');
    svgEl.innerHTML =
      `${gridLines}` +
      `<polygon points="${upper} ${lower}" fill="rgba(129, 140, 248, 0.18)"/>` +
      `<polyline points="${linePts}" fill="none" stroke="${scenario === 'p90' ? '#fdba74' : '#93c5fd'}" stroke-width="1.4"/>` +
      `${bars}`;

    svgEl.querySelectorAll('[data-bar-idx]').forEach((node) => {
      node.addEventListener('click', () => {
        stopPlayback();
        setStep(Number(node.dataset.barIdx));
      });
    });
  }

  function renderJumpButtons(timeline) {
    jumpsHost.innerHTML = '';
    const maxRel = timeline.length ? (timeline[timeline.length - 1].rel_hours || 48) : 48;
    const wantedHours = maxRel <= 44 ? [0, 3, 6, 12, 24, 36] : [0, 6, 12, 24, 36, 48];
    const used = new Set();
    for (const wh of wantedHours) {
      let bestIdx = 0, bestDiff = 999;
      timeline.forEach((t, idx) => {
        const diff = Math.abs(t.rel_hours - wh);
        if (diff < bestDiff) { bestDiff = diff; bestIdx = idx; }
      });
      if (used.has(bestIdx)) continue;
      used.add(bestIdx);
      const b = document.createElement('button');
      b.type = 'button';
      b.textContent = wh === 0 ? 'Now' : `+${wh}h`;
      b.dataset.jumpIdx = String(bestIdx);
      b.setAttribute('aria-pressed', String(bestIdx === stepIdx));
      b.addEventListener('click', () => {
        stopPlayback();
        setStep(bestIdx);
      });
      jumpsHost.appendChild(b);
    }
  }

  function renderStep() {
    const data = currentPayload();
    if (!data?.ready) return;
    const is1h = data.unit_mode === 'mm_1h';
    const timeline = data.timeline || [];
    const frames = data.frames || [];
    stepIdx = Math.max(0, Math.min(timeline.length - 1, stepIdx));
    stepSlider.max = String(Math.max(0, timeline.length - 1));
    stepSlider.value = String(stepIdx);
    if (prevStepBtn) prevStepBtn.disabled = stepIdx <= 0;
    if (nextStepBtn) nextStepBtn.disabled = stepIdx >= timeline.length - 1;

    const t = timeline[stepIdx];
    const pk = scenario === 'p90' ? t.peak_p90 : t.peak_p50;
    const val = is1h
      ? (scenario === 'p90' ? (t.selangor_p90_mm_1h ?? 0) : (t.selangor_p50_mm_1h ?? 0))
      : (scenario === 'p90' ? (t.selangor_p90_mm_6h ?? 0) : (t.selangor_p50_mm_6h ?? 0));
    const cutoff = is1h ? 0.5 : 2.5;
    const unitLbl = is1h ? 'mm/hr' : 'mm/6h';
    const isCombined = data.provider === 'combined';
    const gridLbl = is1h ? '10 km' : (isCombined ? 'blended' : '25 km');
    const rng = (scenario === 'p90' ? t.p90_est_1h_range : t.p50_est_1h_range)
      || (val < cutoff ? [0, 1] : [Math.max(1, Math.round(val * 1.2)), Math.max(2, Math.round(val * 1.7))]);
    const cat = scenario === 'p90' ? t.p90_category : t.p50_category;
    const catClass = 'sw-cat-' + cat.split(' ')[0];
    const jpsLabel = cat === 'Dry / Trace' ? 'Dry / Trace' : `JPS ${cat}`;
    const agreePct = scenario === 'p90' ? t.agree_heavy_pct : t.agree_mod_pct;
    const members = data.ensemble_members || (isCombined ? 115 : (is1h ? 64 : 51));
    const agreeCount = Math.round((agreePct / 100) * members);
    // Format explicit accumulation window (e.g. "16:00–17:00 MYT (1h)" vs "11:00–17:00 MYT (6h total)")
    // so 1-hour WeatherNext 3 slices are never confused with 6-hour totals in Combined / ECMWF AIFS.
    const formatWindowMyt = (validMyt, spanH) => {
      const m = /^(.+,\s*)(\d{2}):(\d{2})(\s*MYT)$/.exec(String(validMyt || ''));
      if (!m) return String(validMyt || '');
      const endH = Number(m[2]);
      const startH = (endH - spanH + 24) % 24;
      const sh = String(startH).padStart(2, '0');
      return `${m[1]}${sh}:${m[3]}–${m[2]}:${m[3]}${m[4]} (${spanH === 1 ? '1h' : '6h total'})`;
    };
    const windowLbl = formatWindowMyt(t.valid_myt, is1h ? 1 : 6);
    let memberSplitNote = '';
    if (isCombined && t.model_compare) {
      const mc0 = t.model_compare;
      const wn = scenario === 'p90' ? mc0.wn3_agree_heavy_n : mc0.wn3_agree_mod_n;
      const an = scenario === 'p90' ? mc0.aifs_agree_heavy_n : mc0.aifs_agree_mod_n;
      if (Number.isFinite(wn) && Number.isFinite(an)) {
        memberSplitNote = ` [WN3 ${wn}/64 + AIFS ${an}/51 over 6h]`;
      }
    }
    const agree = scenario === 'p90'
      ? `Mod/Heavy chance: ${agreePct}% (~${agreeCount}/${members} members${memberSplitNote})`
      : `Rain chance: ${agreePct}% (~${agreeCount}/${members} AI members${memberSplitNote})`;

    let modelCompareHtml = '';
    if (isCombined && t.model_compare) {
      const mc = t.model_compare;
      const st = scenario === 'p90' ? mc.p90_status : mc.p50_status;
      const lbl = scenario === 'p90' ? mc.p90_label : mc.p50_label;
      const wv = scenario === 'p90' ? mc.wn3_p90_mm_6h : mc.wn3_p50_mm_6h;
      const av = scenario === 'p90' ? mc.aifs_p90_mm_6h : mc.aifs_p50_mm_6h;
      const wd = scenario === 'p90' ? mc.wn3_p90_district : mc.wn3_p50_district;
      const ad = scenario === 'p90' ? mc.aifs_p90_district : mc.aifs_p50_district;
      const isOk = st === 'agree_dry' || st === 'agree_rain';
      const isDiffLoc = st === 'agree_diff_loc';
      const cls = isOk ? 'sw-agree-ok' : (isDiffLoc ? 'sw-agree-loc' : 'sw-agree-split');
      const icon = isOk ? '✓' : (isDiffLoc ? '↔' : '⚠');
      const wTxt = wd && st !== 'agree_dry' ? `WN3 ${wd} ${wv.toFixed(1)}` : `WN3 ${wv.toFixed(1)}`;
      const aTxt = ad && st !== 'agree_dry' ? `AIFS ${ad} ${av.toFixed(1)}` : `AIFS ${av.toFixed(1)}`;
      modelCompareHtml =
        `<div class="sw-agree-row">` +
        `<span class="sw-agree-badge ${cls}">${icon} ${lbl}</span>` +
        `<span style="color:#94a3b8;">${wTxt} · ${aTxt} mm/6h (${mc.w_wn3_pct}/${mc.w_aifs_pct} mixture)</span>` +
        `</div>`;
    }

    if (chartTitleEl) {
      chartTitleEl.textContent = is1h
        ? 'Selangor Peak Rain (mm / hr)'
        : (isCombined ? 'Selangor Combined Rain (mm / 6h)' : 'Selangor Peak Rain (mm / 6h)');
    }
    if (sourceEl) {
      sourceEl.textContent = data.source_badge || (is1h ? 'Google DeepMind · GCS Zarr' : 'Free open data · dynamical.org');
    }

    if (val < cutoff) {
      readoutEl.innerHTML =
        `<span style="color:#94a3b8;font-size:10px;">Peak district:</span> <strong>${pk.district}</strong> · <strong class="${catClass}">Dry / Trace</strong><br>` +
        `Model ${gridLbl} avg: <strong>${val.toFixed(1)} ${unitLbl}</strong> · Little to no rain expected<br>` +
        `<span style="color:#94a3b8;font-size:10px;">${agree}<br>Window: ${windowLbl} (${scenario === 'p90' ? 'p90' : 'p50'})</span>` +
        modelCompareHtml;
    } else {
      readoutEl.innerHTML =
        `<span style="color:#94a3b8;font-size:10px;">Peak district:</span> <strong>${pk.district}</strong> · <strong class="${catClass}">${jpsLabel}</strong><br>` +
        `Est. local gauge burst: <strong class="${catClass}">~${rng[0]}–${rng[1]} mm/hr</strong><br>` +
        `<span style="color:#94a3b8;font-size:10px;">Model ${gridLbl} avg: ${val.toFixed(1)} ${unitLbl} · ${agree}</span><br>` +
        `<span style="color:#94a3b8;font-size:10px;">Window: ${windowLbl} · ${scenario === 'p90' ? 'Worst-Case p90' : 'Likely p50'}</span>` +
        modelCompareHtml;
    }

    timeEl.textContent = `${t.rel_label} · ${t.short_time} MYT`;
    initEl.textContent = `Init: ${data.init_time_myt}`;
    modelEl.textContent = `${data.model_name} · ${data.resolution}`;

    const avail = data.available_providers || [data.provider];
    if (providerBarEl) {
      providerBarEl.hidden = avail.length < 2;
      providerBtns.forEach((b) => {
        b.setAttribute('aria-pressed', String(b.dataset.provider === data.provider));
      });
    }

    if (data.warnings?.length) {
      const w = data.warnings[0];
      warningEl.hidden = false;
      warningEl.innerHTML = `<strong>METMalaysia (${w.scope}):</strong> ${w.title}`;
    } else {
      warningEl.hidden = true;
    }

    jumpsHost.querySelectorAll('button').forEach((b) => {
      b.setAttribute('aria-pressed', String(Number(b.dataset.jumpIdx) === stepIdx));
    });
    renderChart(timeline, is1h);
    if (enabled && frames[stepIdx]) {
      drawStormFrame(frames[stepIdx]);
    }
    if (demPreviewOn) {
      void runDemPreviewForCurrentStep();
    }
  }

  function setStep(idx) {
    stepIdx = idx;
    renderStep();
  }

  async function loadScenario(sc, forceRefresh = false, reqProvider = provider) {
    const cacheProv = reqProvider === 'auto' ? activeProvider : reqProvider;
    const cacheKey = `${cacheProv}:${sc}`;
    if (!forceRefresh && reqProvider !== 'auto' && payloadByKey[cacheKey]?.ready) {
      activeProvider = cacheProv;
      renderJumpButtons(payloadByKey[cacheKey].timeline);
      renderStep();
      return;
    }
    if (!forceRefresh && reqProvider === 'auto' && payloadByKey[cacheKey]?.ready) {
      renderJumpButtons(payloadByKey[cacheKey].timeline);
      renderStep();
      return;
    }
    const loadingName = reqProvider === 'ecmwf_aifs_ens'
      ? '51-member ECMWF AIFS ENS'
      : (reqProvider === 'weathernext3'
        ? 'Google WeatherNext 3 (0.1° hourly) AI ensemble'
        : 'Combined (WeatherNext 3 + ECMWF AIFS · 115 members)');
    readoutEl.textContent = forceRefresh
      ? `Refreshing live ${loadingName}…`
      : `Loading ${loadingName} for Selangor…`;
    try {
      const url = `/full/api/storm-watch?scenario=${encodeURIComponent(sc)}&provider=${encodeURIComponent(reqProvider)}${forceRefresh ? '&refresh=1' : ''}`;
      const res = await fetch(url, { cache: 'no-store' });
      const data = await res.json();
      if (!data?.ready) {
        readoutEl.textContent = data?.error || 'Storm Watch data is currently warming up — click ↻ in a few seconds.';
        return;
      }
      activeProvider = data.provider || 'ecmwf_aifs_ens';
      if (provider === 'auto') provider = activeProvider;
      if (forceRefresh) {
        if (activeProvider === 'combined') {
          payloadByKey = {};
        } else {
          delete payloadByKey[`${activeProvider}:p50`];
          delete payloadByKey[`${activeProvider}:p90`];
          delete payloadByKey['combined:p50'];
          delete payloadByKey['combined:p90'];
        }
      }
      payloadByKey[`${activeProvider}:${sc}`] = data;
      renderJumpButtons(data.timeline);
      renderStep();
    } catch {
      readoutEl.textContent = 'Could not reach Storm Watch endpoint — check local dashboard server.';
    }
  }

  async function runDemPreviewForCurrentStep() {
    const data = currentPayload();
    const t = data?.timeline?.[stepIdx];
    if (!t) return;
    const pk = scenario === 'p90' ? t.peak_p90 : t.peak_p50;
    const mm6 = scenario === 'p90' ? t.selangor_p90_mm_6h : t.selangor_p50_mm_6h;
    const est1h = scenario === 'p90' ? t.p90_est_1h : t.p50_est_1h;
    const estRain = Math.max(8, Math.min(95, Math.round(est1h || mm6 * 2.1)));
    demBtn.textContent = `Loading 30m DEM runoff (${pk.district} · ~${estRain} mm/hr)…`;
    try {
      const spots = `${pk.lon.toFixed(5)},${pk.lat.toFixed(5)},${estRain}`;
      const res = await fetch(`/full/api/simulate-rain?spots=${encodeURIComponent(spots)}&wetness=live&horizon=3`, { cache: 'no-store' });
      if (!res.ok) throw new Error('HTTP ' + res.status);
      const sim = await res.json();
      if (sim?.geojson) {
        drawDemPreview(sim.geojson);
        const area = sim.summary?.flooded_area_km2 ?? '?';
        demBtn.textContent = `Clear 30m DEM Preview (~${area} km² in ${pk.district})`;
        const map = getMap();
        if (map?.easeTo && demPreviewOn) {
          map.easeTo({ center: [pk.lon, pk.lat], zoom: Math.max(map.getZoom(), 11.2), duration: 700 });
        }
      }
    } catch {
      demBtn.textContent = 'DEM preview failed — click to retry';
    }
  }

  function setEnabled(next) {
    enabled = Boolean(next);
    toggleBtn.setAttribute('aria-pressed', String(enabled));
    card.hidden = !enabled;
    bar.hidden = !enabled;
    positionBars();
    if (!enabled) {
      stopPlayback();
      clearDemPreview();
      removeStormLayers();
      return;
    }
    void loadScenario(scenario, false);
  }

  toggleBtn.addEventListener('click', () => setEnabled(!enabled));
  closeBtn.addEventListener('click', () => setEnabled(false));
  refreshBtn.addEventListener('click', () => void loadScenario(scenario, true));
  windChk?.addEventListener('change', () => {
    showWind = Boolean(windChk.checked);
    const map = getMap();
    if (map?.getLayer?.(SW_WIND_LAYER_ID)) {
      map.setLayoutProperty(SW_WIND_LAYER_ID, 'visibility', showWind ? 'visible' : 'none');
    }
  });

  providerBtns.forEach((btn) => {
    btn.addEventListener('click', () => {
      const nextProv = btn.dataset.provider;
      if (!nextProv || nextProv === activeProvider) return;
      stopPlayback();
      const prevRel = currentPayload()?.timeline?.[stepIdx]?.rel_hours ?? 0;
      provider = nextProv;
      providerBtns.forEach((b) => b.setAttribute('aria-pressed', String(b === btn)));
      void loadScenario(scenario, false, nextProv).then(() => {
        const tl = currentPayload()?.timeline || [];
        if (tl.length) {
          let bestI = 0, bestD = 999;
          tl.forEach((item, idx) => {
            const d = Math.abs((item.rel_hours ?? 0) - prevRel);
            if (d < bestD) { bestD = d; bestI = idx; }
          });
          setStep(bestI);
        }
      });
    });
  });

  scenarioBtns.forEach((btn) => {
    btn.addEventListener('click', () => {
      scenario = btn.dataset.scenario;
      scenarioBtns.forEach((b) => b.setAttribute('aria-pressed', String(b === btn)));
      void loadScenario(scenario, false);
    });
  });

  stepSlider.addEventListener('input', () => {
    stopPlayback();
    setStep(Number(stepSlider.value));
  });
  prevStepBtn?.addEventListener('click', () => {
    stopPlayback();
    setStep(stepIdx - 1);
  });
  nextStepBtn?.addEventListener('click', () => {
    stopPlayback();
    setStep(stepIdx + 1);
  });

  playBtn.addEventListener('click', () => {
    if (playTimer) {
      stopPlayback();
      return;
    }
    const len = currentPayload()?.timeline?.length || 0;
    if (len < 2) return;
    playBtn.setAttribute('aria-pressed', 'true');
    playBtn.textContent = '❚❚';
    const intervalMs = currentPayload()?.unit_mode === 'mm_1h' ? 550 : 950;
    playTimer = setInterval(() => {
      const total = currentPayload()?.timeline?.length || 1;
      setStep((stepIdx + 1) % total);
    }, intervalMs);
  });

  demBtn.addEventListener('click', () => {
    if (demPreviewOn) {
      clearDemPreview();
      return;
    }
    demPreviewOn = true;
    demBtn.setAttribute('aria-pressed', 'true');
    void runDemPreviewForCurrentStep();
  });

  window.addEventListener('selangor:flood-forecast-state', positionBars);
  window.addEventListener('resize', positionBars);
  setInterval(positionBars, 1200);
})();
