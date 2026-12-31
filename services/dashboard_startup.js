// The service worker can serve the app shell for /full/ without following the
// server redirect. This runtime script runs before GeoLibre reads the URL.
(() => {
  // Force compact desktop-width layout (1024px) on mobile browsers automatically so visitors
  // get the full desktop dashboard at a comfortable readable scale without tapping "Desktop site".
  const vp = document.querySelector('meta[name="viewport"]');
  if (vp) {
    vp.setAttribute('content', 'width=1024, viewport-fit=cover');
  } else {
    const meta = document.createElement('meta');
    meta.name = 'viewport';
    meta.content = 'width=1024, viewport-fit=cover';
    (document.head || document.documentElement).appendChild(meta);
  }

  const url = new URL(window.location.href);
  const launchParameters = ['url', 'project', 'projectUrl', 'project_url', 'data', 'service', 'stac', 'tool'];
  if (['/full', '/full/', '/full/index.html'].includes(url.pathname) && !url.hash
      && !/^\?https?(?::|%3a)/i.test(url.search)) {
    let changed = false;
    if (!launchParameters.some((key) => url.searchParams.get(key)?.trim())) {
      url.pathname = '/full/index.html';
      url.searchParams.set('url', new URL('/full/project.geolibre.json', url.origin).href);
      changed = true;
    }
    if (!url.searchParams.has('theme')) {
      url.searchParams.set('theme', 'dark');
      changed = true;
    }
    if (!url.searchParams.has('panels')) {
      url.searchParams.set('panels', 'collapsed');
      changed = true;
    }
    if (changed) {
      window.history.replaceState(window.history.state, '', url.href);
    }
  }

  // Scale desktop UI chrome and panels to ~80% without scaling the MapLibre WebGL canvas,
  // so clicking, hovering, and leader-line callouts stay pixel-accurate.
  if (!document.getElementById('selangor-dashboard-scale')) {
    const style = document.createElement('style');
    style.id = 'selangor-dashboard-scale';
    style.textContent = `
      /* Crisp Windows ClearType / subpixel font rendering across all Selangor UI panels & dock */
      html body .selangor-jps-panel,
      html body .selangor-jps-panel *,
      html body #selangor-main-dock,
      html body #selangor-main-dock *,
      html body #selangor-reports-card,
      html body #selangor-reports-card *,
      html body #selangor-storm-watch-card,
      html body #selangor-storm-watch-card *,
      html body #selangor-storm-watch-bar,
      html body #selangor-storm-watch-bar *,
      html body #selangor-replay-card,
      html body #selangor-replay-card *,
      html body #selangor-replay-bar,
      html body #selangor-replay-bar *,
      html body #selangor-live-runoff-card,
      html body #selangor-live-runoff-card *,
      html body #selangor-road-impact-card,
      html body #selangor-road-impact-card *,
      html body #selangor-hotspots-card,
      html body #selangor-hotspots-card *,
      html body #selangor-satchange-card,
      html body #selangor-satchange-card *,
      html body #selangor-satchange-popup,
      html body #selangor-satchange-popup *,
      html body #selangor-rain-sim-card,
      html body #selangor-rain-sim-card *,
      html body #selangor-accuracy-card,
      html body #selangor-accuracy-card *,
      html body #selangor-flood-outlook-bar,
      html body #selangor-flood-outlook-bar *,
      html body #selangor-dem-legend,
      html body #selangor-dem-legend *,
      html body #selangor-hermes,
      html body #selangor-hermes * {
        font-family: "Segoe UI", system-ui, -apple-system, sans-serif;
        -webkit-font-smoothing: subpixel-antialiased !important;
        -moz-osx-font-smoothing: auto !important;
        text-rendering: auto !important;
      }
      @media (min-width: 900px) {
        html { font-size: 80%; }
        html body .selangor-jps-panel {
          width: min(21rem, calc(100vw - 2rem)) !important;
          padding: 10px !important;
          font-size: 11px !important;
          line-height: 1.4 !important;
          color: #f1f5f9 !important;
        }
        html body .selangor-jps-panel .jps-header strong { font-size: 13px !important; font-weight: 700 !important; color: #f8fafc !important; }
        html body .selangor-jps-panel button,
        html body .selangor-jps-panel input,
        html body .selangor-jps-panel select {
          padding: 3px 6px !important;
          font-size: 11px !important;
          font-weight: 500 !important;
          color: #f1f5f9 !important;
        }
        html body .selangor-jps-panel .jps-layer-buttons { gap: 5px !important; margin: 7px 0 2px !important; }
        html body .selangor-jps-panel .jps-forecast-toggle { padding: 6px 0 7px !important; font-size: 11px !important; }
        html body .selangor-jps-panel .jps-forecast-toggle input { width: 14px !important; height: 14px !important; }
        html body .selangor-jps-panel .jps-status,
        html body .selangor-jps-panel .jps-detail,
        html body .selangor-jps-panel .jps-errors,
        html body .selangor-jps-panel .jps-view-status,
        html body .selangor-jps-panel .jps-station summary span,
        html body .selangor-jps-panel .jps-news-controls { font-size: 11px !important; }
        html body .selangor-jps-panel .jps-rain-legend { font-size: 10px !important; color: #e2ecf7 !important; }
        html body .selangor-jps-panel .jps-list { max-height: min(30vh, 15.2rem) !important; }
        html body .selangor-jps-panel .jps-station { padding: 6px 2px !important; }
        html body .selangor-jps-panel .jps-links { margin-top: 7px !important; }
        html body .selangor-rainfall-control {
          width: min(20rem, calc(100vw - 2rem)) !important;
          padding: 10px !important;
          font-size: 11px !important;
        }
        html body #selangor-hermes { font-size: 12px !important; }
        html body #selangor-hermes button { padding: 5px 9px !important; }
        html body #selangor-hermes .hermes-viz-btn { font-size: 11px !important; }
      }

      /* High-contrast readable dark dropdowns & search inputs inside JPS station monitoring */
      html body .selangor-jps-panel select {
        color-scheme: dark !important;
        background-color: #152234 !important;
        color: #f1f5f9 !important;
        border: 1px solid #3b526d !important;
      }
      html body .selangor-jps-panel select option,
      html body .selangor-jps-panel select optgroup {
        background-color: #152234 !important;
        color: #f1f5f9 !important;
      }
      html body .selangor-jps-panel input[type="search"],
      html body .selangor-jps-panel input[type="text"] {
        background-color: #111c2c !important;
        color: #f1f5f9 !important;
        border: 1px solid #354b63 !important;
      }
      html body .selangor-jps-panel input::placeholder {
        color: #94a3b8 !important;
      }

      /* Unified centered crisp bottom action dock (pixel-snapped, zero half-pixel transform blur) */
      #selangor-main-dock {
        position: fixed;
        left: 0;
        right: 0;
        margin-inline: auto;
        width: fit-content;
        bottom: max(2.15rem, env(safe-area-inset-bottom));
        transform: none;
        z-index: 998;
        display: flex;
        align-items: center;
        gap: 5px;
        padding: 4px 6px;
        border-radius: 11px;
        border: 1px solid rgba(100, 116, 139, 0.42);
        background: #0d1626;
        box-shadow: 0 8px 26px rgba(0, 0, 0, 0.55);
        max-width: calc(100vw - 24px);
        overflow-x: auto;
        scrollbar-width: none;
      }
      #selangor-main-dock::-webkit-scrollbar { display: none; }
      #selangor-main-dock:empty { display: none; }
      #selangor-main-dock .dock-sep {
        width: 1px;
        height: 18px;
        background: rgba(148, 163, 184, 0.25);
        margin: 0 2px;
        flex: 0 0 auto;
      }
      #selangor-main-dock > #selangor-storm-watch-ui,
      #selangor-main-dock > #selangor-rain-tools-dock,
      #selangor-main-dock > #selangor-dem-ui,
      #selangor-main-dock > #selangor-pothole-ui {
        position: static !important;
        inset: auto !important;
        left: auto !important;
        right: auto !important;
        bottom: auto !important;
        top: auto !important;
        transform: none !important;
        display: inline-flex !important;
        flex-direction: row !important;
        align-items: center !important;
        gap: 5px !important;
        margin: 0 !important;
        padding: 0 !important;
        pointer-events: auto !important;
      }
      #selangor-main-dock button {
        height: 28px !important;
        padding: 0 9px !important;
        border-radius: 7px !important;
        font: 600 12px/1 "Segoe UI", system-ui, -apple-system, sans-serif !important;
        display: inline-flex !important;
        align-items: center !important;
        gap: 5px !important;
        white-space: nowrap !important;
        box-sizing: border-box !important;
      }
      @media (max-width: 1320px) {
        #selangor-main-dock {
          gap: 4px;
          padding: 4px 5px;
        }
        #selangor-main-dock button {
          padding: 0 7px !important;
          font-size: 11px !important;
          gap: 4px !important;
        }
      }
      @media (max-width: 1180px) {
        #selangor-main-dock {
          gap: 3px;
          padding: 3px 5px;
          max-width: calc(100vw - 16px);
        }
        #selangor-main-dock button {
          height: 26px !important;
          padding: 0 5px !important;
          font-size: 10.5px !important;
          gap: 3px !important;
        }
        #selangor-main-dock .dock-sep {
          height: 15px;
          margin: 0 1px;
        }
      }
      #selangor-main-dock button[data-hermes-open] {
        border: 1px solid #496581 !important;
        background: #1c2c3d !important;
        color: #e2e8f0 !important;
      }
      #selangor-main-dock button[data-hermes-open]:hover {
        background: #253b52 !important;
        border-color: #60a5fa !important;
      }
      #selangor-main-dock button[data-hermes-open][aria-expanded="true"] {
        background: #2563eb !important;
        border-color: #93c5fd !important;
        color: #ffffff !important;
        box-shadow: 0 0 12px rgba(59, 130, 246, 0.4) !important;
      }
      #selangor-flood-forecast-dock-btn {
        border: 1px solid #0284c7 !important;
        background: #0d273b !important;
        color: #e0f2fe !important;
        cursor: pointer;
        transition: background 140ms ease, border-color 140ms ease, box-shadow 140ms ease;
      }
      #selangor-flood-forecast-dock-btn:hover {
        background: #123854 !important;
        border-color: #38bdf8 !important;
      }
      #selangor-flood-forecast-dock-btn[aria-pressed="true"] {
        background: #0369a1 !important;
        border-color: #7dd3fc !important;
        color: #ffffff !important;
        box-shadow: 0 0 12px rgba(56, 189, 248, 0.45) !important;
      }
      #selangor-reports-btn {
        border: 1px solid #9a6b2f !important;
        background: #2f2010 !important;
        color: #ffedd5 !important;
        cursor: pointer;
        transition: background 140ms ease, border-color 140ms ease, box-shadow 140ms ease;
      }
      #selangor-reports-btn:hover {
        background: #442d16 !important;
        border-color: #f59e0b !important;
      }
      #selangor-reports-btn[aria-pressed="true"] {
        background: #b45309 !important;
        border-color: #fcd34d !important;
        color: #ffffff !important;
        box-shadow: 0 0 12px rgba(245, 158, 11, 0.42) !important;
      }
      #selangor-reports-btn .rep-count {
        display: inline-flex;
        align-items: center;
        justify-content: center;
        min-width: 16px;
        height: 16px;
        padding: 0 4px;
        border-radius: 999px;
        background: rgba(251, 191, 36, 0.25);
        border: 1px solid rgba(252, 211, 77, 0.55);
        color: #fef3c7;
        font-size: 9.8px;
        font-weight: 700;
      }
      #selangor-reports-card[hidden] { display: none !important; }
      #selangor-reports-card {
        position: fixed;
        right: min(25.8rem, calc(100vw - 23rem));
        bottom: max(5.9rem, calc(env(safe-area-inset-bottom) + 5.9rem));
        z-index: 997;
        width: min(21.5rem, calc(100vw - 28px));
        padding: 10px 12px;
        border-radius: 12px;
        border: 1px solid rgba(245, 158, 11, 0.40);
        background: rgba(13, 20, 34, 0.95);
        backdrop-filter: blur(10px);
        -webkit-backdrop-filter: blur(10px);
        box-shadow: 0 14px 36px rgba(0, 0, 0, 0.58);
        color: #e2e8f0;
        font: 11.5px/1.4 system-ui, -apple-system, sans-serif;
        display: flex;
        flex-direction: column;
        gap: 8px;
      }
      @media (max-width: 960px) {
        #selangor-reports-card { right: 14px; }
      }
      #selangor-reports-card .rep-head {
        display: flex;
        align-items: flex-start;
        justify-content: space-between;
        gap: 8px;
        cursor: grab;
        user-select: none;
        touch-action: none;
      }
      #selangor-reports-card .rep-head:active { cursor: grabbing; }
      #selangor-reports-card .rep-title { display: flex; flex-direction: column; gap: 1px; }
      #selangor-reports-card .rep-title strong { font-size: 12.5px; color: #f8fafc; }
      #selangor-reports-card .rep-sub { font-size: 10px; color: #94a3b8; }
      #selangor-reports-card .rep-close {
        border: 1px solid #334155;
        border-radius: 5px;
        background: #1e293b;
        color: #cbd5e1;
        padding: 2px 7px;
        font: 10.5px/1.3 system-ui, sans-serif;
        cursor: pointer;
      }
      #selangor-reports-card .rep-close:hover { border-color: #fbbf24; color: #ffffff; }
      #selangor-reports-card .rep-section-lbl {
        font-size: 9.8px;
        font-weight: 600;
        color: #94a3b8;
        text-transform: uppercase;
        letter-spacing: 0.04em;
      }
      #selangor-reports-card .rep-layers {
        display: flex;
        flex-wrap: wrap;
        gap: 5px;
      }
      #selangor-reports-card .rep-layers button {
        border: 1px solid #3a516c;
        border-radius: 6px;
        background: #18273a;
        color: #e2e8f0;
        padding: 4px 8px;
        font: 600 11px/1.25 system-ui, sans-serif;
        cursor: pointer;
        transition: background 120ms ease, border-color 120ms ease;
      }
      #selangor-reports-card .rep-layers button:hover {
        background: #233852;
        border-color: #60a5fa;
      }
      #selangor-reports-card .rep-layers button[aria-pressed="true"] {
        background: #2563eb;
        border-color: #93c5fd;
        color: #ffffff;
        box-shadow: 0 0 10px rgba(59, 130, 246, 0.35);
      }
      #selangor-reports-card .rep-pothole-slot {
        padding-top: 6px;
        border-top: 1px solid rgba(148, 163, 184, 0.18);
      }
      #selangor-reports-card #selangor-pothole-ui {
        position: static !important;
        inset: auto !important;
        width: 100% !important;
        display: block !important;
      }
      #selangor-reports-card #selangor-pothole-ui button {
        width: 100% !important;
        justify-content: center;
        padding: 6px 10px !important;
        font: 600 11.5px/1.3 system-ui, sans-serif !important;
        background: linear-gradient(135deg, #92400e, #b45309) !important;
        border: 1px solid #fbbf24 !important;
        color: #fffbeb !important;
        border-radius: 7px !important;
      }
      #selangor-reports-card #selangor-pothole-ui button:hover {
        filter: brightness(1.1);
      }
      #selangor-hermes {
        right: 14px;
        bottom: max(5.9rem, calc(env(safe-area-inset-bottom) + 5.9rem)) !important;
      }
      #selangor-hermes .hermes-card {
        max-height: calc(100dvh - 8.5rem) !important;
      }
      @media (max-width: 720px) {
        #selangor-main-dock { bottom: 52px; max-width: calc(100vw - 16px); }
      }
    `;
    (document.head || document.documentElement).appendChild(style);
  }

  // Organize all map-tool bottom buttons into one unified centered glass dock with clean group dividers.
  const mountUnifiedDock = () => {
    if (!document.body) return;
    let dock = document.getElementById('selangor-main-dock');
    if (!dock) {
      dock = document.createElement('div');
      dock.id = 'selangor-main-dock';
      dock.setAttribute('role', 'toolbar');
      dock.setAttribute('aria-label', 'Selangor map tools');
      document.body.appendChild(dock);
    }

    // Build dedicated Reports & News dock button + draggable floating card (separating Flood news,
    // Social Media News, Potholes, Archived history, and Report Pothole cleanly from JPS station monitoring).
    let reportsBtn = document.getElementById('selangor-reports-btn');
    let reportsCard = document.getElementById('selangor-reports-card');
    if (!reportsBtn) {
      reportsBtn = document.createElement('button');
      reportsBtn.id = 'selangor-reports-btn';
      reportsBtn.type = 'button';
      reportsBtn.setAttribute('aria-pressed', 'false');
      reportsBtn.title = 'Flood news, Social Media News (X), Potholes, archived history & community pothole reporting';
      reportsBtn.innerHTML = '<span>Reports &amp; News</span><span class="rep-count" data-rep-count hidden>0</span>';
      document.body.appendChild(reportsBtn);
    }
    if (!reportsCard) {
      reportsCard = document.createElement('div');
      reportsCard.id = 'selangor-reports-card';
      reportsCard.hidden = true;
      reportsCard.innerHTML = `
        <div class="rep-head" title="Drag to move Reports & News panel">
          <div class="rep-title">
            <strong><span style="color:#64748b;margin-right:4px;letter-spacing:-1px;" aria-hidden="true">⋮⋮</span>Reports &amp; Media Feeds</strong>
            <span class="rep-sub">Online Flood News · X Social · Pothole Reports</span>
          </div>
          <button type="button" class="rep-close" data-rep-close>Close</button>
        </div>
        <div class="rep-section-lbl">Map Report Layers</div>
        <div class="rep-layers" data-rep-layers></div>
        <div data-rep-archive-slot></div>
        <div class="rep-pothole-slot" data-rep-pothole-slot></div>
      `;
      document.body.appendChild(reportsCard);

      const REP_POS_KEY = 'selangor_reports_card_pos_v1';
      let repCustomPos = null;
      const syncRightFloatingPanels = () => {
        const jps = document.querySelector('.selangor-jps-panel');
        let jpsClearRight = 14;
        if (jps) {
          const jr = jps.getBoundingClientRect();
          if (jr.width > 40 && jr.height > 120) {
            jpsClearRight = Math.max(14, Math.ceil(window.innerWidth - jr.left) + 12);
          }
        }
        const hermes = document.getElementById('selangor-hermes');
        if (hermes) {
          const aside = hermes.querySelector('aside');
          const cardW = (aside && !aside.hidden ? aside.getBoundingClientRect().width : 0) || 295;
          const maxR = Math.max(14, window.innerWidth - cardW - 12);
          const targetR = `${Math.min(jpsClearRight, maxR)}px`;
          if (hermes.style.right !== targetR) hermes.style.right = targetR;
        }
        if (reportsCard && !reportsCard.hidden && !repCustomPos) {
          const cardW = reportsCard.getBoundingClientRect().width || 276;
          const maxR = Math.max(14, window.innerWidth - cardW - 12);
          const targetR = `${Math.min(jpsClearRight, maxR)}px`;
          if (reportsCard.style.right !== targetR) reportsCard.style.right = targetR;
        }
      };
      reportsCard.__syncRightPos = syncRightFloatingPanels;
      const clampRep = (l, t) => {
        const r = reportsCard.getBoundingClientRect();
        const w = r.width || 320, h = r.height || 240;
        return {
          left: Math.round(Math.min(Math.max(8, window.innerWidth - w - 8), Math.max(8, l))),
          top: Math.round(Math.min(Math.max(8, window.innerHeight - h - 8), Math.max(8, t))),
        };
      };
      const applyRepPos = (pos) => {
        if (!pos) return;
        repCustomPos = clampRep(pos.left, pos.top);
        reportsCard.style.left = `${repCustomPos.left}px`;
        reportsCard.style.top = `${repCustomPos.top}px`;
        reportsCard.style.right = 'auto';
        reportsCard.style.bottom = 'auto';
      };
      try {
        const saved = JSON.parse(localStorage.getItem(REP_POS_KEY) || 'null');
        if (saved && Number.isFinite(saved.left) && Number.isFinite(saved.top)) repCustomPos = saved;
      } catch {}

      const head = reportsCard.querySelector('.rep-head');
      let drag = false, dx = 0, dy = 0;
      head?.addEventListener('pointerdown', (ev) => {
        if (ev.button !== 0 || ev.target.closest('button')) return;
        const r = reportsCard.getBoundingClientRect();
        drag = true; dx = ev.clientX - r.left; dy = ev.clientY - r.top;
        head.setPointerCapture?.(ev.pointerId);
        ev.preventDefault();
      });
      head?.addEventListener('pointermove', (ev) => {
        if (!drag) return;
        applyRepPos({ left: ev.clientX - dx, top: ev.clientY - dy });
      });
      const stopDrag = (ev) => {
        if (!drag) return;
        drag = false;
        try { head.releasePointerCapture?.(ev.pointerId); } catch {}
        if (repCustomPos) try { localStorage.setItem(REP_POS_KEY, JSON.stringify(repCustomPos)); } catch {}
      };
      head?.addEventListener('pointerup', stopDrag);
      head?.addEventListener('pointercancel', stopDrag);

      const toggleReports = (next) => {
        const open = Boolean(next);
        reportsCard.hidden = !open;
        reportsBtn.setAttribute('aria-pressed', String(open));
        if (open) {
          if (repCustomPos) applyRepPos(repCustomPos);
          else syncRightFloatingPanels();
        }
      };
      reportsBtn.addEventListener('click', () => toggleReports(reportsCard.hidden));
      reportsCard.querySelector('[data-rep-close]')?.addEventListener('click', () => toggleReports(false));
    }

    const migrateReportControls = () => {
      const layerHost = reportsCard.querySelector('[data-rep-layers]');
      const potholeHost = reportsCard.querySelector('[data-rep-pothole-slot]');
      const jpsPanel = document.querySelector('.selangor-jps-panel');
      if (jpsPanel && layerHost) {
        const moveLabels = new Set(['flood news', 'social media news', 'potholes', 'refresh news']);
        const candidates = Array.from(jpsPanel.querySelectorAll('.jps-layer-buttons button, .jps-news-controls button'));
        for (const b of candidates) {
          const txt = b.textContent.trim().toLowerCase();
          if (moveLabels.has(txt) && b.parentElement !== layerHost) {
            layerHost.appendChild(b);
          } else if (txt === 'flood forecast' && !b.id) {
            b.id = 'selangor-flood-forecast-dock-btn';
            b.textContent = 'Flood Forecast';
            b.title = 'Toggle 1–6h tide-aware hybrid Flood Risk Forecast & Flood Outlook bar';
          }
        }
        const emptyNewsCtrl = jpsPanel.querySelector('.jps-news-controls');
        if (emptyNewsCtrl && emptyNewsCtrl.children.length === 0) {
          emptyNewsCtrl.style.display = 'none';
        }
      }
      const potholeUi = document.querySelector('div#selangor-pothole-ui');
      if (potholeUi && potholeHost && potholeUi.parentElement !== potholeHost) {
        potholeHost.appendChild(potholeUi);
      }
      // Update active layer count badge on Reports & News dock button.
      const badge = reportsBtn.querySelector('[data-rep-count]');
      if (badge && layerHost) {
        const activeLayers = Array.from(layerHost.querySelectorAll('button')).filter(
          (b) => b.getAttribute('aria-pressed') === 'true'
        ).length;
        const nextTxt = String(activeLayers);
        if (badge.textContent !== nextTxt) badge.textContent = nextTxt;
        if (badge.hidden !== (activeLayers === 0)) badge.hidden = activeLayers === 0;
      }
    };

    const organize = () => {
      migrateReportControls();
      const ffBtn = document.getElementById('selangor-flood-forecast-dock-btn');
      const sw = document.getElementById('selangor-storm-watch-ui');
      const replayBtn = document.getElementById('selangor-replay-btn');
      const liveBtn = document.getElementById('selangor-live-runoff-btn');
      const simBtn = document.getElementById('selangor-sim-rain-front-btn') || document.getElementById('selangor-sim-rain-btn');
      const roadBtn = document.getElementById('selangor-road-impact-btn');
      const hotspotsBtn = document.getElementById('selangor-hotspots-btn');
      const satChangeBtn = document.getElementById('selangor-satchange-btn');
      const rainDock = document.getElementById('selangor-rain-tools-dock');
      const dem = document.getElementById('selangor-dem-ui');
      const hermesBtn = document.querySelector('[data-hermes-open]');
      if (hermesBtn && !hermesBtn.id) hermesBtn.id = 'selangor-hermes-open-btn';

      // Group 1: Flood Forecast + Storm Watch + Storm Replay + Live Rain Runoff + Simulate Rain
      // Group 2: Road Exposure + 3D Elevation DEM + Flood Hotspots + Sat Waste Scan
      // Group 3: Reports & News (holds Flood news, Social Media News, Potholes, Archive & Report Pothole) + Ask Hermes
      const desired = [];
      if (ffBtn) desired.push(ffBtn);
      if (sw) desired.push(sw);
      if (replayBtn) desired.push(replayBtn);
      if (liveBtn) desired.push(liveBtn);
      if (simBtn) desired.push(simBtn);
      const hasG1 = desired.length > 0;
      const g2 = [];
      if (roadBtn) g2.push(roadBtn);
      if (dem) g2.push(dem);
      if (hotspotsBtn) g2.push(hotspotsBtn);
      if (satChangeBtn) g2.push(satChangeBtn);
      const g3 = [];
      if (reportsBtn) g3.push(reportsBtn);
      if (hermesBtn) g3.push(hermesBtn);

      const ordered = [...desired];
      if (hasG1 && g2.length) ordered.push('sep-1');
      ordered.push(...g2);
      if ((hasG1 || g2.length) && g3.length) ordered.push('sep-2');
      ordered.push(...g3);

      // Avoid unnecessary DOM thrashing if already in exact order.
      const currentSig = Array.from(dock.children).map((el) => el.dataset?.dockSep || el.id).join(',');
      const nextSig = ordered.map((item) => (typeof item === 'string' ? item : item.id)).join(',');
      if (currentSig !== nextSig) {
        dock.querySelectorAll('.dock-sep').forEach((s) => s.remove());
        for (const item of ordered) {
          if (typeof item === 'string') {
            const sep = document.createElement('span');
            sep.className = 'dock-sep';
            sep.dataset.dockSep = item;
            sep.setAttribute('aria-hidden', 'true');
            dock.appendChild(sep);
          } else {
            dock.appendChild(item);
          }
        }
        if (rainDock && rainDock.children.length === 0) {
          rainDock.style.display = 'none';
        }
      }

      // Ask Hermes & Reports & News open cleanly above the dock and to the left of JPS station monitoring.
      reportsCard.__syncRightPos?.();
    };

    const OVERLAY_IDS = [
      'selangor-main-dock',
      'selangor-hermes',
      'selangor-flood-outlook-bar',
      'selangor-accuracy-card',
      'selangor-rain-sim-card',
      'selangor-rain-pick-toast',
      'selangor-live-runoff-card',
      'selangor-live-runoff-popup',
      'selangor-road-impact-card',
      'selangor-road-impact-popup',
      'selangor-storm-watch-card',
      'selangor-storm-watch-bar',
      'selangor-storm-watch-tip',
      'selangor-replay-card',
      'selangor-replay-bar',
      'selangor-replay-popup',
      'selangor-dem-legend',
      'selangor-hotspots-card',
      'selangor-satchange-card',
      'selangor-satchange-popup',
      'selangor-reports-card',
      'selangor-pothole-backdrop',
      'selangor-pothole-pick-banner',
      'selangor-hermes-pothole-popup',
    ];

    const syncFullscreenHost = () => {
      const fsEl = document.fullscreenElement || document.webkitFullscreenElement || null;
      const targetHost = fsEl || document.body;
      if (!targetHost) return;
      for (const id of OVERLAY_IDS) {
        const el = document.getElementById(id);
        if (el && el.parentElement !== targetHost) {
          targetHost.appendChild(el);
        }
      }
      // Adjust dock bottom offset slightly lower in fullscreen where GeoLibre's bottom status bar is hidden.
      dock.style.bottom = fsEl ? '14px' : '';
    };

    document.addEventListener('fullscreenchange', () => {
      syncFullscreenHost();
      requestAnimationFrame(organize);
    });
    document.addEventListener('webkitfullscreenchange', () => {
      syncFullscreenHost();
      requestAnimationFrame(organize);
    });

    const obs = new MutationObserver(() => requestAnimationFrame(() => {
      organize();
      if (document.fullscreenElement || document.webkitFullscreenElement) syncFullscreenHost();
    }));
    obs.observe(document.body, { childList: true, subtree: true, attributes: true, attributeFilter: ['hidden', 'aria-pressed'] });
    window.addEventListener('resize', organize);
    organize();
    setTimeout(organize, 400);
    setTimeout(organize, 1200);
  };

  // Ensure dynamic dashboard UI overlays load even when the service worker serves a cached index.html.
  const loadExtraUi = () => {
    const inject = (id, src) => {
      if (document.getElementById(id) || document.querySelector(`script[src="${src}"]`)) return;
      const script = document.createElement('script');
      script.src = src;
      script.defer = true;
      (document.body || document.documentElement).appendChild(script);
    };
    inject('selangor-pothole-script', '/full/pothole-panel.js');
    inject('selangor-flood-outlook-script', '/full/forecast-bar.js');
    inject('selangor-dem-control-script', '/full/dem-control.js');
    inject('selangor-storm-watch-script', '/full/storm-watch.js');
    inject('selangor-live-runoff-script', '/full/live-runoff.js');
    inject('selangor-road-impact-script', '/full/road-impact.js');
    inject('selangor-flood-hotspots-script', '/full/flood-hotspots.js');
    inject('selangor-storm-replay-script', '/full/storm-replay.js');
    inject('selangor-satchange-script', '/full/sat-change.js');
    mountUnifiedDock();

    // Always open/reload (F5) framed on the full Selangor, KL & Putrajaya state overview
    // (cancels immediately if the user manually pans/zooms or opens a deep-link focus URL).
    const startUrl = new URL(window.location.href);
    if (!startUrl.searchParams.get('focus')) {
      let userMoved = false;
      let appliedCount = 0;
      const resetOverview = (map) => {
        if (!map || userMoved) return;
        const w = window.innerWidth || 1280;
        const padX = w >= 1200 ? 220 : (w >= 960 ? 150 : 60);
        try {
          map.fitBounds([[100.80, 2.57], [101.98, 3.88]], {
            padding: { top: 44, bottom: 76, left: padX, right: padX },
            bearing: 0,
            pitch: 0,
            duration: 0,
            maxZoom: 8.65,
          });
        } catch {}
      };
      const poll = setInterval(() => {
        const map = window.__selangorDashboardViz?.getMap?.();
        if (!map) return;
        clearInterval(poll);
        const stopOnUser = () => { userMoved = true; };
        map.once?.('dragstart', stopOnUser);
        map.once?.('wheel', stopOnUser);
        map.once?.('touchstart', stopOnUser);
        const applyOnce = () => {
          if (userMoved || appliedCount >= 3) return;
          appliedCount += 1;
          resetOverview(map);
        };
        applyOnce();
        map.once?.('load', () => setTimeout(applyOnce, 120));
        setTimeout(applyOnce, 700);
        setTimeout(applyOnce, 1600);
      }, 200);
      setTimeout(() => clearInterval(poll), 12000);
    }
  };
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', loadExtraUi, { once: true });
  else loadExtraUi();
})();
