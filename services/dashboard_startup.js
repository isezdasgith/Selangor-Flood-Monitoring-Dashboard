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
      @media (min-width: 900px) {
        html { font-size: 80%; }
        html body .selangor-jps-panel {
          width: min(21rem, calc(100vw - 2rem)) !important;
          padding: .62rem !important;
          font-size: 10.8px !important;
          line-height: 1.38 !important;
        }
        html body .selangor-jps-panel .jps-header strong { font-size: 12.5px !important; }
        html body .selangor-jps-panel button,
        html body .selangor-jps-panel input,
        html body .selangor-jps-panel select {
          padding: .2rem .38rem !important;
          font-size: 10.5px !important;
        }
        html body .selangor-jps-panel .jps-layer-buttons { gap: .32rem !important; margin: .45rem 0 .1rem !important; }
        html body .selangor-jps-panel .jps-forecast-toggle { padding: .35rem 0 .45rem !important; font-size: 10.8px !important; }
        html body .selangor-jps-panel .jps-forecast-toggle input { width: .85rem !important; height: .85rem !important; }
        html body .selangor-jps-panel .jps-status,
        html body .selangor-jps-panel .jps-detail,
        html body .selangor-jps-panel .jps-errors,
        html body .selangor-jps-panel .jps-view-status,
        html body .selangor-jps-panel .jps-station summary span,
        html body .selangor-jps-panel .jps-news-controls { font-size: 10px !important; }
        html body .selangor-jps-panel .jps-rain-legend { font-size: 9.5px !important; }
        html body .selangor-jps-panel .jps-list { max-height: min(34vh, 17rem) !important; }
        html body .selangor-jps-panel .jps-station { padding: .35rem .1rem !important; }
        html body .selangor-jps-panel .jps-links { margin-top: .45rem !important; }
        html body .selangor-rainfall-control {
          width: min(20rem, calc(100vw - 2rem)) !important;
          padding: .6rem !important;
          font-size: 10.8px !important;
        }
        html body #selangor-hermes { font-size: 12px !important; }
        html body #selangor-hermes button { padding: .32rem .58rem !important; }
        html body #selangor-hermes .hermes-viz-btn { font-size: 11px !important; }
      }

      /* Unified centered glassmorphic bottom action dock */
      #selangor-main-dock {
        position: fixed;
        left: 50%;
        bottom: max(2.15rem, env(safe-area-inset-bottom));
        transform: translateX(-50%);
        z-index: 998;
        display: inline-flex;
        align-items: center;
        gap: 5px;
        padding: 4px 6px;
        border-radius: 11px;
        border: 1px solid rgba(100, 116, 139, 0.36);
        background: rgba(11, 18, 29, 0.90);
        backdrop-filter: blur(10px);
        -webkit-backdrop-filter: blur(10px);
        box-shadow: 0 8px 26px rgba(0, 0, 0, 0.55);
        max-width: calc(100vw - 24px);
        overflow-x: auto;
        scrollbar-width: none;
        transition: left 180ms ease;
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
        font: 600 11.2px/1 system-ui, -apple-system, sans-serif !important;
        display: inline-flex !important;
        align-items: center !important;
        gap: 5px !important;
        white-space: nowrap !important;
        box-sizing: border-box !important;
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
      #selangor-hermes {
        right: 14px !important;
        bottom: max(2.15rem, env(safe-area-inset-bottom)) !important;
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

    const organize = () => {
      const sw = document.getElementById('selangor-storm-watch-ui');
      const liveBtn = document.getElementById('selangor-live-runoff-btn');
      const simBtn = document.getElementById('selangor-sim-rain-front-btn') || document.getElementById('selangor-sim-rain-btn');
      const roadBtn = document.getElementById('selangor-road-impact-btn');
      const hotspotsBtn = document.getElementById('selangor-hotspots-btn');
      const rainDock = document.getElementById('selangor-rain-tools-dock');
      const dem = document.getElementById('selangor-dem-ui');
      const pothole = document.querySelector('div#selangor-pothole-ui');
      const hermesBtn = document.querySelector('[data-hermes-open]');
      if (hermesBtn && !hermesBtn.id) hermesBtn.id = 'selangor-hermes-open-btn';

      // Group 1: Storm Watch + Live Rain Runoff + Simulate Rain
      // Group 2: Road Exposure + 3D Elevation DEM + Flood Hotspots
      // Group 3: Report Pothole + Ask Hermes
      const desired = [];
      if (sw) desired.push(sw);
      if (liveBtn) desired.push(liveBtn);
      if (simBtn) desired.push(simBtn);
      const hasG1 = desired.length > 0;
      const g2 = [];
      if (roadBtn) g2.push(roadBtn);
      if (dem) g2.push(dem);
      if (hotspotsBtn) g2.push(hotspotsBtn);
      const g3 = [];
      if (pothole) g3.push(pothole);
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

      // Keep centered dock clear of open Ask Hermes chatbox on narrower viewports.
      const hermesAside = document.querySelector('#selangor-hermes aside');
      const chatOpen = Boolean(hermesAside && !hermesAside.hidden);
      if (chatOpen) {
        const chatW = hermesAside.getBoundingClientRect().width || 320;
        const dockW = dock.getBoundingClientRect().width || 620;
        const availRight = window.innerWidth - chatW - 26;
        if (window.innerWidth * 0.5 + dockW * 0.5 > availRight) {
          const shiftedCenter = Math.max(dockW * 0.5 + 14, availRight - dockW * 0.5);
          dock.style.left = `${Math.round(shiftedCenter)}px`;
        } else {
          dock.style.left = '50%';
        }
      } else {
        dock.style.left = '50%';
      }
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
      'selangor-dem-legend',
      'selangor-hotspots-card',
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
    obs.observe(document.body, { childList: true, subtree: true, attributes: true, attributeFilter: ['hidden'] });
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
    mountUnifiedDock();
  };
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', loadExtraUi, { once: true });
  else loadExtraUi();
})();
