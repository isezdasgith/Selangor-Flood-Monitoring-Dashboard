// Past-Storm "Time Machine" Replay UI backed by archived PostGIS JPS rain, rivers, Flood News & X reports.
// Dedicated dock button + draggable replay card + centered playback scrubber bar + clickable map popups.
(() => {
  if (document.getElementById('selangor-replay-btn')) return;

  const SR_SRC_ID = 'selangor-replay-src';
  const SR_RAIN_HALO_ID = 'selangor-replay-rain-halo';
  const SR_RAIN_DOT_ID = 'selangor-replay-rain-dot';
  const SR_RIVER_HALO_ID = 'selangor-replay-river-halo';
  const SR_RIVER_DOT_ID = 'selangor-replay-river-dot';
  const SR_REP_HALO_ID = 'selangor-replay-rep-halo';
  const SR_REP_DOT_ID = 'selangor-replay-rep-dot';

  const style = document.createElement('style');
  style.id = 'selangor-replay-style';
  style.textContent = `
    #selangor-replay-btn {
      border: 1px solid #7c3aed;
      border-radius: .45rem;
      background: #1f163b;
      color: #ede9fe;
      padding: .36rem .68rem;
      cursor: pointer;
      font: 12px/1.45 system-ui, -apple-system, sans-serif;
      font-weight: 600;
      white-space: nowrap;
      transition: background 140ms ease, border-color 140ms ease, box-shadow 140ms ease;
    }
    #selangor-replay-btn:hover { background: #2e1f59; border-color: #a78bfa; }
    #selangor-replay-btn[aria-pressed="true"] {
      background: #6d28d9;
      border-color: #c4b5fd;
      color: #ffffff;
      box-shadow: 0 0 14px rgba(139, 92, 246, 0.50);
    }
    #selangor-replay-card[hidden],
    #selangor-replay-bar[hidden],
    #selangor-replay-popup[hidden] { display: none !important; }
    #selangor-replay-card {
      position: fixed;
      left: 14px;
      bottom: max(8.3rem, calc(env(safe-area-inset-bottom) + 8.3rem));
      z-index: 996;
      width: min(24rem, calc(100vw - 28px));
      padding: 10px 12px;
      border-radius: 12px;
      border: 1px solid rgba(167, 139, 250, 0.42);
      background: rgba(13, 20, 34, 0.95);
      backdrop-filter: blur(10px);
      -webkit-backdrop-filter: blur(10px);
      box-shadow: 0 14px 36px rgba(0, 0, 0, 0.58);
      color: #e2e8f0;
      font: 11.5px/1.4 system-ui, -apple-system, sans-serif;
      display: flex;
      flex-direction: column;
      gap: 7px;
    }
    .sr-head {
      display: flex;
      align-items: flex-start;
      justify-content: space-between;
      gap: 8px;
      cursor: grab;
      user-select: none;
      touch-action: none;
    }
    .sr-head:active { cursor: grabbing; }
    .sr-grip { color: #64748b; margin-right: 4px; font-size: 12px; letter-spacing: -1px; }
    .sr-title { display: flex; flex-direction: column; gap: 1px; }
    .sr-title strong { font-size: 12.5px; color: #f8fafc; }
    .sr-sub { font-size: 10px; color: #94a3b8; }
    .sr-actions { display: flex; gap: 4px; }
    .sr-actions button {
      border: 1px solid #334155;
      border-radius: 5px;
      background: #1e293b;
      color: #cbd5e1;
      padding: 2px 7px;
      font: 10.5px/1.3 system-ui, sans-serif;
      cursor: pointer;
    }
    .sr-actions button:hover { border-color: #a78bfa; color: #ffffff; }
    .sr-modes {
      display: grid;
      grid-template-columns: 1.55fr 0.75fr 0.75fr 0.75fr;
      gap: 4px;
      padding: 2px;
      border-radius: 7px;
      background: rgba(15, 23, 42, 0.78);
      border: 1px solid rgba(100, 116, 139, 0.35);
    }
    .sr-modes button {
      border: 1px solid transparent;
      border-radius: 5px;
      background: transparent;
      color: #94a3b8;
      padding: 4px 5px;
      font: 600 10.2px/1.2 system-ui, sans-serif;
      cursor: pointer;
      white-space: nowrap;
    }
    .sr-modes button[aria-pressed="true"] {
      background: linear-gradient(135deg, #6d28d9, #2563eb);
      border-color: #c4b5fd;
      color: #ffffff;
    }
    .sr-storm-select {
      width: 100%;
      padding: 5px 7px;
      border-radius: 7px;
      border: 1px solid #3b4b63;
      background: #0f172a;
      color: #f1f5f9;
      font: 10.8px/1.3 system-ui, sans-serif;
      cursor: pointer;
    }
    .sr-chart-wrap {
      background: rgba(15, 23, 42, 0.68);
      border: 1px solid #263549;
      border-radius: 8px;
      padding: 6px 8px 4px;
    }
    .sr-chart-head {
      display: flex;
      justify-content: space-between;
      align-items: center;
      font-size: 10px;
      color: #94a3b8;
      margin-bottom: 3px;
    }
    .sr-chart-head strong { color: #e2e8f0; font-size: 10.5px; }
    .sr-svg { width: 100%; height: 74px; display: block; overflow: visible; }
    .sr-bar-hit { cursor: pointer; }
    .sr-readout {
      padding: 7px 9px;
      border-radius: 8px;
      background: rgba(30, 41, 59, 0.76);
      border: 1px solid #334155;
      font-size: 10.8px;
      color: #cbd5e1;
      line-height: 1.44;
    }
    .sr-readout strong { color: #f8fafc; }
    .sr-gap-pill {
      display: inline-block;
      margin-bottom: 4px;
      padding: 1px 7px;
      border-radius: 999px;
      background: rgba(245, 158, 11, 0.20);
      border: 1px solid rgba(251, 191, 36, 0.45);
      color: #fde68a;
      font-size: 9.5px;
      font-weight: 600;
    }
    .sr-toggles {
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 6px;
      font-size: 10px;
      color: #cbd5e1;
    }
    .sr-toggles label {
      display: inline-flex;
      align-items: center;
      gap: 4px;
      cursor: pointer;
      user-select: none;
    }
    .sr-toggles input { accent-color: #8b5cf6; cursor: pointer; margin: 0; }
    .sr-legend {
      display: flex;
      flex-wrap: wrap;
      gap: 6px;
      font-size: 9.4px;
      color: #94a3b8;
      align-items: center;
    }
    .sr-dot {
      display: inline-block;
      width: 7px;
      height: 7px;
      border-radius: 50%;
      margin-right: 3px;
      vertical-align: middle;
    }
    .sr-foot {
      font-size: 9.3px;
      color: #64748b;
      line-height: 1.3;
      border-top: 1px solid rgba(148, 163, 184, 0.16);
      padding-top: 4px;
    }
    #selangor-replay-bar {
      position: fixed;
      left: 50%;
      bottom: max(5.2rem, calc(env(safe-area-inset-bottom) + 5.2rem));
      transform: translateX(-50%);
      z-index: 44;
      display: flex;
      align-items: center;
      gap: 6px;
      padding: 5px 10px;
      border-radius: 10px;
      border: 1px solid rgba(167, 139, 250, 0.48);
      background: rgba(13, 20, 34, 0.95);
      backdrop-filter: blur(8px);
      color: #e2e8f0;
      font: 11px/1.3 system-ui, -apple-system, sans-serif;
      box-shadow: 0 10px 28px rgba(0, 0, 0, 0.55);
      white-space: nowrap;
      max-width: calc(100vw - 24px);
    }
    #selangor-replay-bar button {
      border: 1px solid #3c4d66;
      border-radius: 6px;
      background: #1c283d;
      color: #e2e8f0;
      font: inherit;
      font-weight: 600;
      padding: 3px 8px;
      cursor: pointer;
    }
    #selangor-replay-bar button:hover { background: #2b3b59; border-color: #a78bfa; }
    #selangor-replay-bar button.sr-play {
      width: 28px;
      padding: 3px 0;
      text-align: center;
      background: #5b21b6;
      border-color: #c4b5fd;
      color: #ffffff;
    }
    #selangor-replay-bar button.sr-play[aria-pressed="true"] {
      background: #7c3aed;
      border-color: #ddd6fe;
    }
    #selangor-replay-bar input[type="range"] {
      width: 145px;
      accent-color: #8b5cf6;
      cursor: pointer;
    }
    .sr-bar-time {
      color: #ddd6fe;
      font-size: 10.5px;
      font-weight: 600;
      min-width: 112px;
      text-align: right;
    }
    #selangor-replay-popup {
      position: fixed;
      z-index: 1006;
      max-width: 19rem;
      padding: 9px 11px;
      border-radius: 10px;
      border: 1px solid rgba(167, 139, 250, 0.55);
      background: rgba(11, 18, 32, 0.96);
      backdrop-filter: blur(8px);
      color: #e2e8f0;
      font: 11px/1.45 system-ui, -apple-system, sans-serif;
      box-shadow: 0 12px 30px rgba(0, 0, 0, 0.62);
    }
    #selangor-replay-popup .sr-phead {
      display: flex;
      justify-content: space-between;
      align-items: flex-start;
      gap: 8px;
      margin-bottom: 3px;
    }
    #selangor-replay-popup .sr-phead strong { color: #f8fafc; font-size: 11.8px; }
    #selangor-replay-popup .sr-pclose {
      border: none; background: transparent; color: #94a3b8; cursor: pointer; font-size: 14px; line-height: 1; padding: 0;
    }
    #selangor-replay-popup .sr-pclose:hover { color: #ffffff; }
    #selangor-replay-popup a { color: #93c5fd; text-decoration: underline; }
    @media (max-width: 900px) {
      #selangor-replay-bar input[type="range"] { width: 88px; }
      .sr-bar-time { min-width: 82px; font-size: 10px; }
    }
  `;
  (document.head || document.documentElement).appendChild(style);

  const btn = document.createElement('button');
  btn.id = 'selangor-replay-btn';
  btn.type = 'button';
  btn.textContent = 'Storm Replay';
  btn.title = 'Past-Storm Time Machine: replay archived PostGIS JPS rain, rivers, Flood News & X reports';
  btn.setAttribute('aria-pressed', 'false');

  const card = document.createElement('div');
  card.id = 'selangor-replay-card';
  card.hidden = true;
  card.innerHTML = `
    <div class="sr-head" title="Drag to move Storm Replay panel">
      <div class="sr-title">
        <strong><span class="sr-grip" aria-hidden="true">⋮⋮</span>Storm Replay · Time Machine</strong>
        <span class="sr-sub" data-sr-sub>Archived PostGIS JPS telemetry + News &amp; X</span>
      </div>
      <div class="sr-actions">
        <button type="button" data-sr-refresh title="Rescan PostGIS archive">↻</button>
        <button type="button" data-sr-close>Close</button>
      </div>
    </div>
    <div class="sr-modes" role="group" aria-label="Replay range">
      <button type="button" data-sr-mode="storm" aria-pressed="true">Recorded Storms</button>
      <button type="button" data-sr-mode="24h" aria-pressed="false">24h</button>
      <button type="button" data-sr-mode="72h" aria-pressed="false">72h</button>
      <button type="button" data-sr-mode="7d" aria-pressed="false">7d</button>
    </div>
    <select class="sr-storm-select" data-sr-select aria-label="Choose a recorded Selangor storm"></select>
    <div class="sr-chart-wrap">
      <div class="sr-chart-head">
        <strong>Peak Recorded Rain (mm/hr)</strong>
        <span data-sr-chart-note>Click any bar to jump</span>
      </div>
      <svg class="sr-svg" viewBox="0 0 320 74" data-sr-svg></svg>
    </div>
    <div class="sr-readout" data-sr-readout>Loading archived Selangor storm records…</div>
    <div class="sr-toggles">
      <label><input type="checkbox" checked data-sr-show-rain><span>Rain gauges</span></label>
      <label><input type="checkbox" checked data-sr-show-river><span>River alerts</span></label>
      <label><input type="checkbox" checked data-sr-show-rep><span>News &amp; X</span></label>
    </div>
    <div class="sr-legend">
      <span><i class="sr-dot" style="background:#38bdf8;"></i>Light</span>
      <span><i class="sr-dot" style="background:#facc15;"></i>Mod</span>
      <span><i class="sr-dot" style="background:#f97316;"></i>Heavy</span>
      <span><i class="sr-dot" style="background:#ef4444;"></i>V.Heavy/Danger</span>
      <span><i class="sr-dot" style="background:#c084fc;"></i>News/X</span>
    </div>
    <div class="sr-foot" data-sr-foot>Replays strictly archived observations collected while the dashboard was running; offline gaps are labeled.</div>
  `;

  const bar = document.createElement('div');
  bar.id = 'selangor-replay-bar';
  bar.hidden = true;
  bar.innerHTML = `
    <button type="button" class="sr-play" data-sr-play aria-pressed="false" title="Play / pause storm replay">▶</button>
    <button type="button" data-sr-prev title="Previous step">◀</button>
    <button type="button" data-sr-next title="Next step">▶</button>
    <input type="range" min="0" max="0" step="1" value="0" data-sr-slider aria-label="Replay step">
    <button type="button" data-sr-speed title="Toggle playback speed">1x</button>
    <span class="sr-bar-time" data-sr-time>—</span>
  `;

  const popup = document.createElement('div');
  popup.id = 'selangor-replay-popup';
  popup.hidden = true;

  (document.body || document.documentElement).append(btn, card, bar, popup);

  const subEl = card.querySelector('[data-sr-sub]');
  const modeBtns = Array.from(card.querySelectorAll('[data-sr-mode]'));
  const stormSel = card.querySelector('[data-sr-select]');
  const svgEl = card.querySelector('[data-sr-svg]');
  const readoutEl = card.querySelector('[data-sr-readout]');
  const footEl = card.querySelector('[data-sr-foot]');
  const chkRain = card.querySelector('[data-sr-show-rain]');
  const chkRiver = card.querySelector('[data-sr-show-river]');
  const chkRep = card.querySelector('[data-sr-show-rep]');
  const refreshBtn = card.querySelector('[data-sr-refresh]');
  const closeBtn = card.querySelector('[data-sr-close]');

  const playBtn = bar.querySelector('[data-sr-play]');
  const prevBtn = bar.querySelector('[data-sr-prev]');
  const nextBtn = bar.querySelector('[data-sr-next]');
  const sliderEl = bar.querySelector('[data-sr-slider]');
  const speedBtn = bar.querySelector('[data-sr-speed]');
  const timeEl = bar.querySelector('[data-sr-time]');

  let enabled = false;
  let mode = 'storm';
  let selectedStormId = null;
  let catalogData = null;
  let replayData = null;
  let stepIdx = 0;
  let playTimer = null;
  let speedMult = 1;
  let mapBound = null;
  let customPos = null;
  const POS_KEY = 'selangor_replay_card_pos_v1';

  function clampPos(left, top) {
    const r = card.getBoundingClientRect();
    const w = r.width || 350;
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

  const headEl = card.querySelector('.sr-head');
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

  function stopPlayback() {
    if (playTimer) {
      clearInterval(playTimer);
      playTimer = null;
    }
    playBtn.setAttribute('aria-pressed', 'false');
    playBtn.textContent = '▶';
  }

  function removeLayers() {
    popup.hidden = true;
    const map = getMap();
    if (!map) return;
    try {
      for (const lid of [SR_REP_DOT_ID, SR_REP_HALO_ID, SR_RIVER_DOT_ID, SR_RIVER_HALO_ID, SR_RAIN_DOT_ID, SR_RAIN_HALO_ID]) {
        if (map.getLayer?.(lid)) map.removeLayer(lid);
      }
      if (map.getSource?.(SR_SRC_ID)) map.removeSource(SR_SRC_ID);
    } catch {}
  }

  function updateLayerVisibility() {
    const map = getMap();
    if (!map) return;
    const setVis = (id, on) => {
      if (map.getLayer?.(id)) map.setLayoutProperty(id, 'visibility', on ? 'visible' : 'none');
    };
    setVis(SR_RAIN_HALO_ID, chkRain.checked);
    setVis(SR_RAIN_DOT_ID, chkRain.checked);
    setVis(SR_RIVER_HALO_ID, chkRiver.checked);
    setVis(SR_RIVER_DOT_ID, chkRiver.checked);
    setVis(SR_REP_HALO_ID, chkRep.checked);
    setVis(SR_REP_DOT_ID, chkRep.checked);
  }

  function showMarkerPopup(props, pointPx, canvasRect) {
    const esc = (v) => String(v ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
    if (props.kind === 'rain') {
      const todayBit = props.mm_today != null ? ` · Today: ${esc(props.mm_today)} mm` : '';
      popup.innerHTML =
        `<div class="sr-phead"><strong>${esc(props.name)}</strong><button type="button" class="sr-pclose">×</button></div>` +
        `<div style="color:#7dd3fc;font-weight:600;">${esc(props.mm_1h)} mm/hr (${esc(props.tier)})${todayBit}</div>` +
        `<div style="color:#94a3b8;font-size:10px;">${esc(props.district)} · ${esc(props.observed_myt)}</div>`;
    } else if (props.kind === 'river') {
      const d = Number(props.delta_m || 0);
      const deltaTxt = d !== 0 ? ` (${d > 0 ? '+' : ''}${d.toFixed(2)} m vs prev step)` : '';
      popup.innerHTML =
        `<div class="sr-phead"><strong>${esc(props.name)}</strong><button type="button" class="sr-pclose">×</button></div>` +
        `<div style="color:${esc(props.color || '#facc15')};font-weight:700;">${esc(props.status)} · ${esc(props.level_m)} m${deltaTxt}</div>` +
        `<div style="color:#94a3b8;font-size:10px;">${esc(props.district)} · ${esc(props.observed_myt)}</div>`;
    } else {
      const link = props.url ? `<div style="margin-top:4px;"><a href="${esc(props.url)}" target="_blank" rel="noopener noreferrer">Open report ↗</a></div>` : '';
      popup.innerHTML =
        `<div class="sr-phead"><strong>${props.report_kind === 'news' ? 'Flood News' : 'Social Media (X · unverified)'}</strong><button type="button" class="sr-pclose">×</button></div>` +
        `<div style="color:#e2e8f0;">${esc(props.title)}</div>` +
        `<div style="color:#94a3b8;font-size:10px;">${esc(props.source)} · ${esc(props.published_myt)}</div>${link}`;
    }
    popup.hidden = false;
    popup.querySelector('.sr-pclose')?.addEventListener('click', () => { popup.hidden = true; });
    const sx = (canvasRect?.left || 0) + pointPx.x;
    const sy = (canvasRect?.top || 0) + pointPx.y;
    const w = popup.offsetWidth || 250;
    const h = popup.offsetHeight || 110;
    popup.style.left = `${Math.round(Math.max(10, Math.min(window.innerWidth - w - 10, sx + 14)))}px`;
    popup.style.top = `${Math.round(Math.max(10, Math.min(window.innerHeight - h - 10, sy - h - 14)))}px`;
  }

  function drawFrame(fc) {
    const map = getMap();
    if (!map || !fc || !isStyleReady(map)) return;
    try {
      if (map.getSource(SR_SRC_ID)) {
        map.getSource(SR_SRC_ID).setData(fc);
      } else {
        map.addSource(SR_SRC_ID, { type: 'geojson', data: fc });
      }
      if (!map.getLayer(SR_RAIN_HALO_ID)) {
        map.addLayer({
          id: SR_RAIN_HALO_ID,
          type: 'circle',
          source: SR_SRC_ID,
          filter: ['==', ['get', 'kind'], 'rain'],
          paint: {
            'circle-radius': ['*', ['coalesce', ['get', 'radius'], 6], 2.2],
            'circle-color': ['coalesce', ['get', 'color'], '#38bdf8'],
            'circle-opacity': 0.24,
            'circle-blur': 0.65,
          },
        });
      }
      if (!map.getLayer(SR_RAIN_DOT_ID)) {
        map.addLayer({
          id: SR_RAIN_DOT_ID,
          type: 'circle',
          source: SR_SRC_ID,
          filter: ['==', ['get', 'kind'], 'rain'],
          paint: {
            'circle-radius': ['coalesce', ['get', 'radius'], 5.5],
            'circle-color': ['coalesce', ['get', 'color'], '#38bdf8'],
            'circle-stroke-color': '#0f172a',
            'circle-stroke-width': 1.2,
          },
        });
      }
      if (!map.getLayer(SR_RIVER_HALO_ID)) {
        map.addLayer({
          id: SR_RIVER_HALO_ID,
          type: 'circle',
          source: SR_SRC_ID,
          filter: ['==', ['get', 'kind'], 'river'],
          paint: {
            'circle-radius': ['*', ['coalesce', ['get', 'radius'], 8], 1.9],
            'circle-color': ['coalesce', ['get', 'color'], '#facc15'],
            'circle-opacity': 0.34,
            'circle-blur': 0.4,
          },
        });
      }
      if (!map.getLayer(SR_RIVER_DOT_ID)) {
        map.addLayer({
          id: SR_RIVER_DOT_ID,
          type: 'circle',
          source: SR_SRC_ID,
          filter: ['==', ['get', 'kind'], 'river'],
          paint: {
            'circle-radius': ['coalesce', ['get', 'radius'], 7.5],
            'circle-color': ['coalesce', ['get', 'color'], '#facc15'],
            'circle-stroke-color': '#ffffff',
            'circle-stroke-width': 2.2,
          },
        });
      }
      if (!map.getLayer(SR_REP_HALO_ID)) {
        map.addLayer({
          id: SR_REP_HALO_ID,
          type: 'circle',
          source: SR_SRC_ID,
          filter: ['==', ['get', 'kind'], 'report'],
          paint: {
            'circle-radius': ['case', ['==', ['get', 'is_new'], true], 14, 10],
            'circle-color': ['coalesce', ['get', 'color'], '#c084fc'],
            'circle-opacity': ['case', ['==', ['get', 'is_new'], true], 0.36, 0.18],
            'circle-blur': 0.5,
          },
        });
      }
      if (!map.getLayer(SR_REP_DOT_ID)) {
        map.addLayer({
          id: SR_REP_DOT_ID,
          type: 'circle',
          source: SR_SRC_ID,
          filter: ['==', ['get', 'kind'], 'report'],
          paint: {
            'circle-radius': ['case', ['==', ['get', 'is_new'], true], 6.8, 5.2],
            'circle-color': ['coalesce', ['get', 'color'], '#c084fc'],
            'circle-stroke-color': '#ffffff',
            'circle-stroke-width': 1.8,
          },
        });
      }
      updateLayerVisibility();

      if (mapBound !== map) {
        mapBound = map;
        map.on('styledata', () => {
          if (!enabled) return;
          if (replayData?.frames?.[stepIdx] && !map.getSource(SR_SRC_ID)) {
            drawFrame(replayData.frames[stepIdx]);
          }
        });
        for (const lid of [SR_REP_DOT_ID, SR_RIVER_DOT_ID, SR_RAIN_DOT_ID]) {
          map.on('click', lid, (ev) => {
            const f = ev.features?.[0];
            if (!f) return;
            showMarkerPopup(f.properties || {}, ev.point, map.getCanvas?.()?.getBoundingClientRect?.());
          });
          map.on('mouseenter', lid, () => { try { map.getCanvas().style.cursor = 'pointer'; } catch {} });
          map.on('mouseleave', lid, () => { try { map.getCanvas().style.cursor = ''; } catch {} });
        }
      }
    } catch {}
  }

  function renderChart(timeline) {
    if (!timeline?.length) {
      svgEl.innerHTML = '';
      return;
    }
    const W = 320, H = 74, padL = 24, padR = 6, padT = 8, padB = 16;
    const plotW = W - padL - padR;
    const plotH = H - padT - padB;
    const maxRain = Math.max(20, ...timeline.map((t) => t.peak_rain_mm || 0)) * 1.12;
    const n = timeline.length;
    const xOf = (i) => padL + (n > 1 ? (i / (n - 1)) * plotW : plotW / 2);
    const yOf = (v) => padT + plotH - (Math.max(0, v) / maxRain) * plotH;
    const barW = Math.max(3, Math.min(14, (plotW / n) * 0.68));
    const stride = Math.max(1, Math.round(n / 4));

    const grid = [0, Math.round(maxRain * 0.5), Math.round(maxRain * 0.9)].map((gv) => {
      const y = yOf(gv).toFixed(1);
      return `<line x1="${padL}" y1="${y}" x2="${W - padR}" y2="${y}" stroke="#1e293b" stroke-width="1"/>` +
        `<text x="${padL - 4}" y="${Number(y) + 3}" fill="#64748b" font-size="8.2" text-anchor="end">${gv}</text>`;
    }).join('');

    const bars = timeline.map((t, i) => {
      const v = t.peak_rain_mm || 0;
      const x = xOf(i);
      const y = yOf(v);
      const bh = Math.max(2, padT + plotH - y);
      const active = i === stepIdx;
      const baseColor = v >= 60 ? '#ef4444' : (v >= 31 ? '#f97316' : (v >= 11 ? '#facc15' : '#38bdf8'));
      const fill = active ? baseColor : `${baseColor}88`;
      const gapLine = t.gap_before_hours
        ? `<line x1="${(x - barW * 0.7).toFixed(1)}" y1="${padT}" x2="${(x - barW * 0.7).toFixed(1)}" y2="${padT + plotH}" stroke="#fbbf24" stroke-dasharray="2,2" stroke-width="1"/>`
        : '';
      const alertDot = t.river_total_alerts > 0
        ? `<circle cx="${x.toFixed(1)}" cy="${Math.max(padT + 2, y - 4).toFixed(1)}" r="2.2" fill="${t.river_danger_count > 0 ? '#ef4444' : '#facc15'}"/>`
        : '';
      const lbl = (i === 0 || i === n - 1 || i % stride === 0)
        ? `<text x="${x.toFixed(1)}" y="${H - 3}" fill="${active ? '#f8fafc' : '#64748b'}" font-size="8" text-anchor="middle">${t.short_time}</text>`
        : '';
      return `<g class="sr-bar-hit" data-sr-bar="${i}">` +
        gapLine +
        `<rect x="${(x - barW / 2).toFixed(1)}" y="${y.toFixed(1)}" width="${barW.toFixed(1)}" height="${bh.toFixed(1)}" rx="1.5" fill="${fill}" stroke="${active ? '#ffffff' : 'none'}" stroke-width="${active ? '1.1' : '0'}"/>` +
        alertDot +
        `<rect x="${(x - plotW / (2 * n)).toFixed(1)}" y="${padT}" width="${(plotW / n).toFixed(1)}" height="${plotH}" fill="transparent"/>` +
        lbl +
        `</g>`;
    }).join('');

    svgEl.innerHTML = grid + bars;
    svgEl.querySelectorAll('[data-sr-bar]').forEach((el) => {
      el.addEventListener('click', () => {
        stopPlayback();
        setStep(Number(el.dataset.srBar));
      });
    });
  }

  function renderStep() {
    if (!replayData?.ready || !replayData.timeline?.length) return;
    const tl = replayData.timeline;
    stepIdx = Math.max(0, Math.min(tl.length - 1, stepIdx));
    sliderEl.max = String(tl.length - 1);
    sliderEl.value = String(stepIdx);
    const t = tl[stepIdx];

    const gapHtml = t.gap_before_hours
      ? `<div class="sr-gap-pill">⏸ PC offline gap: ${t.gap_before_hours}h skipped before this frame</div><br>`
      : '';
    const rainLine = t.peak_rain_mm > 0
      ? `Peak rain: <strong style="color:#7dd3fc;">${t.peak_rain_mm.toFixed(1)} mm/h</strong> (${t.peak_rain_station}, ${t.peak_rain_district})<br>` +
        `<span style="color:#94a3b8;font-size:10px;">${t.raining_count} raining · ${t.mod_rain_count} Mod+ (≥11) · ${t.heavy_rain_count} Heavy+ (≥31)</span>`
      : `Peak rain: <strong>0.0 mm/h</strong> · Dry across ${t.active_rain_gauges} reporting gauges`;

    let riverLine = `<span style="color:#94a3b8;font-size:10px;">Rivers: All normal (${t.active_water_gauges} reporting)</span>`;
    if (t.river_total_alerts > 0 && t.top_river) {
      const bits = [];
      if (t.river_danger_count) bits.push(`${t.river_danger_count} Danger`);
      if (t.river_warning_count) bits.push(`${t.river_warning_count} Warning`);
      if (t.river_alert_count) bits.push(`${t.river_alert_count} Alert`);
      riverLine = `Rivers: <strong style="color:#fde047;">${bits.join(', ')}</strong> · Top: ${t.top_river.name} (${t.top_river.level_m}m)`;
    }

    const repLine = t.reports_so_far > 0
      ? `<br><span style="color:#d8b4fe;font-size:10px;">News &amp; X flood reports up to this time: <strong>${t.reports_so_far}</strong></span>`
      : '';

    readoutEl.innerHTML =
      gapHtml +
      `<div style="color:#c4b5fd;font-weight:700;margin-bottom:2px;">${t.time_myt} <span style="color:#64748b;font-weight:400;">(${stepIdx + 1}/${tl.length})</span></div>` +
      rainLine + `<br>` + riverLine + repLine;

    timeEl.textContent = `${t.short_date} · ${t.short_time} MYT`;
    subEl.textContent = replayData.title || 'Archived PostGIS JPS telemetry';
    renderChart(tl);
    if (enabled && replayData.frames?.[stepIdx]) {
      drawFrame(replayData.frames[stepIdx]);
    }
  }

  function setStep(idx) {
    stepIdx = idx;
    renderStep();
  }

  async function loadCatalog(force = false) {
    try {
      const res = await fetch(`/full/api/storm-replay/catalog${force ? '?refresh=1' : ''}`, { cache: 'no-store' });
      catalogData = await res.json();
      if (!catalogData?.ready) return;
      const storms = catalogData.storms || [];
      stormSel.innerHTML = storms.length
        ? storms.map((s) => `<option value="${s.id}">${s.label}</option>`).join('')
        : '<option value="">No recorded heavy storms yet</option>';
      if (storms.length && (!selectedStormId || !storms.some((s) => s.id === selectedStormId))) {
        selectedStormId = storms[0].id;
      }
      if (selectedStormId) stormSel.value = selectedStormId;
      const rc = catalogData.coverage?.rain;
      const wc = catalogData.coverage?.water;
      if (rc && wc) {
        footEl.textContent = `Archive: ${rc.rows.toLocaleString()} rain & ${wc.rows.toLocaleString()} river readings (${rc.days} days). Offline PC gaps are labeled, never interpolated.`;
      }
    } catch {}
  }

  async function loadReplay() {
    stopPlayback();
    stormSel.hidden = mode !== 'storm';
    readoutEl.textContent = 'Loading archived storm frames from PostGIS…';
    const qs = new URLSearchParams({ mode });
    if (mode === 'storm' && selectedStormId) qs.set('storm', selectedStormId);
    try {
      const res = await fetch(`/full/api/storm-replay/frames?${qs.toString()}`, { cache: 'no-store' });
      replayData = await res.json();
      if (!replayData?.ready) {
        removeLayers();
        svgEl.innerHTML = '';
        timeEl.textContent = '—';
        readoutEl.textContent = replayData?.error || 'No archived observations found for this window.';
        return;
      }
      stepIdx = replayData.default_step ?? 0;
      renderStep();
    } catch {
      readoutEl.textContent = 'Could not load Storm Replay frames from local server.';
    }
  }

  function positionBars() {
    const fb = document.getElementById('selangor-flood-outlook-bar');
    const swb = document.getElementById('selangor-storm-watch-bar');
    const offset = (fb && !fb.hidden ? 1 : 0) + (swb && !swb.hidden ? 1 : 0);
    const baseRem = 5.2 + offset * 3.0;
    bar.style.bottom = `max(${baseRem}rem, calc(env(safe-area-inset-bottom) + ${baseRem}rem))`;
    if (!customPos) {
      const cRem = baseRem + 3.1;
      card.style.bottom = `max(${cRem}rem, calc(env(safe-area-inset-bottom) + ${cRem}rem))`;
    } else if (!card.hidden) {
      applyPos(customPos);
    }
  }

  async function setEnabled(next) {
    enabled = Boolean(next);
    btn.setAttribute('aria-pressed', String(enabled));
    card.hidden = !enabled;
    bar.hidden = !enabled;
    positionBars();
    if (!enabled) {
      stopPlayback();
      removeLayers();
      return;
    }
    if (!catalogData) await loadCatalog(false);
    await loadReplay();
  }

  btn.addEventListener('click', () => void setEnabled(!enabled));
  closeBtn.addEventListener('click', () => void setEnabled(false));
  refreshBtn.addEventListener('click', async () => {
    await loadCatalog(true);
    await loadReplay();
  });

  modeBtns.forEach((b) => {
    b.addEventListener('click', () => {
      const nextM = b.dataset.srMode;
      if (!nextM || nextM === mode) return;
      mode = nextM;
      modeBtns.forEach((x) => x.setAttribute('aria-pressed', String(x === b)));
      void loadReplay();
    });
  });

  stormSel.addEventListener('change', () => {
    selectedStormId = stormSel.value || null;
    void loadReplay();
  });

  sliderEl.addEventListener('input', () => {
    stopPlayback();
    setStep(Number(sliderEl.value));
  });
  prevBtn.addEventListener('click', () => {
    stopPlayback();
    if (replayData?.timeline?.length) setStep((stepIdx - 1 + replayData.timeline.length) % replayData.timeline.length);
  });
  nextBtn.addEventListener('click', () => {
    stopPlayback();
    if (replayData?.timeline?.length) setStep((stepIdx + 1) % replayData.timeline.length);
  });

  function startTimer() {
    if (playTimer) clearInterval(playTimer);
    const ms = Math.round(900 / speedMult);
    playTimer = setInterval(() => {
      const len = replayData?.timeline?.length || 1;
      setStep((stepIdx + 1) % len);
    }, ms);
  }

  playBtn.addEventListener('click', () => {
    if (playTimer) {
      stopPlayback();
      return;
    }
    if ((replayData?.timeline?.length || 0) < 2) return;
    playBtn.setAttribute('aria-pressed', 'true');
    playBtn.textContent = '❚❚';
    startTimer();
  });

  speedBtn.addEventListener('click', () => {
    speedMult = speedMult === 1 ? 2 : (speedMult === 2 ? 0.5 : 1);
    speedBtn.textContent = `${speedMult}x`;
    if (playTimer) startTimer();
  });

  [chkRain, chkRiver, chkRep].forEach((el) => el.addEventListener('change', updateLayerVisibility));
  window.addEventListener('resize', positionBars);
  setInterval(positionBars, 1200);
})();
