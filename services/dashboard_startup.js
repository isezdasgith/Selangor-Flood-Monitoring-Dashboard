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
    `;
    (document.head || document.documentElement).appendChild(style);
  }

  // Ensure dynamic dashboard UI overlays load even when the service worker serves a cached index.html.
  const loadExtraUi = () => {
    const inject = (id, src) => {
      if (document.getElementById(id) || document.querySelector(`script[src="${src}"]`)) return;
      const script = document.createElement('script');
      script.src = src;
      script.defer = true;
      (document.body || document.documentElement).appendChild(script);
    };
    inject('selangor-pothole-ui', '/full/pothole-panel.js');
    inject('selangor-flood-outlook-bar', '/full/forecast-bar.js');
    inject('selangor-dem-control-script', '/full/dem-control.js');
    inject('selangor-storm-watch-script', '/full/storm-watch.js');
    inject('selangor-live-runoff-script', '/full/live-runoff.js');
  };
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', loadExtraUi, { once: true });
  else loadExtraUi();
})();
