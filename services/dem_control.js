// Toggleable ESA Copernicus 30m Elevation (DEM) 3D-hillshade layer + live elevation readout
// + unified bottom-right action dock aligning [Elevation DEM] [Report Pothole] [Ask Hermes].
(() => {
  if (document.getElementById('selangor-dem-ui')) return;

  const DEM_SOURCE_ID = 'selangor-copernicus-dem-src';
  const DEM_LAYER_ID = 'selangor-copernicus-dem-layer';
  const DEM_COORDS = [
    [100.76, 3.92],  // top-left
    [102.00, 3.92],  // top-right
    [102.00, 2.55],  // bottom-right
    [100.76, 2.55],  // bottom-left
  ];

  const style = document.createElement('style');
  style.id = 'selangor-dem-style';
  style.textContent = `
    #selangor-pothole-ui,
    #selangor-dem-ui {
      bottom: max(2.25rem, env(safe-area-inset-bottom)) !important;
    }
    #selangor-dem-ui {
      position: fixed;
      z-index: 998;
      right: 17.4rem;
      color: #e5edf5;
      font: 12px/1.4 system-ui, sans-serif;
      display: flex;
      flex-direction: column;
      align-items: flex-end;
      gap: 6px;
      pointer-events: none;
    }
    #selangor-dem-ui > * { pointer-events: auto; }
    #selangor-dem-toggle {
      border: 1px solid #2b7a6f;
      border-radius: .45rem;
      background: #102a29;
      color: #d6faf3;
      padding: .36rem .68rem;
      cursor: pointer;
      font: 12px/1.45 system-ui, sans-serif;
      font-weight: 500;
      white-space: nowrap;
      transition: background 140ms ease, border-color 140ms ease, box-shadow 140ms ease;
    }
    #selangor-dem-toggle:hover { background: #163d3b; border-color: #38a89d; }
    #selangor-dem-toggle[aria-pressed="true"] {
      background: #0f766e;
      border-color: #5eead4;
      color: #ffffff;
      box-shadow: 0 0 12px rgba(45, 212, 191, 0.35);
    }
    #selangor-pothole-ui button,
    #selangor-hermes > button[data-hermes-open] {
      font: 12px/1.45 system-ui, sans-serif !important;
      padding: .36rem .68rem !important;
      white-space: nowrap;
    }
    #selangor-dem-legend {
      position: fixed;
      right: min(25.8rem, calc(100vw - 23rem));
      bottom: max(5.9rem, calc(env(safe-area-inset-bottom) + 5.9rem));
      z-index: 997;
      width: min(21.5rem, calc(100vw - 2rem));
      padding: 8px 10px;
      border-radius: 10px;
      border: 1px solid rgba(94, 234, 212, 0.32);
      background: rgba(15, 23, 34, 0.92);
      backdrop-filter: blur(8px);
      -webkit-backdrop-filter: blur(8px);
      box-shadow: 0 8px 24px rgba(0, 0, 0, 0.48);
      color: #e2e8f0;
      font: 11px/1.35 system-ui, sans-serif;
      display: flex;
      flex-direction: column;
      gap: 6px;
    }
    @media (max-width: 960px) {
      #selangor-dem-legend { right: max(1rem, env(safe-area-inset-right)); }
    }
    #selangor-dem-legend[hidden] { display: none !important; }
    .dem-head {
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 6px;
    }
    .dem-head strong { font-size: 11.5px; color: #f8fafc; }
    .dem-tilt-btn {
      border: 1px solid rgba(148, 163, 184, 0.4);
      border-radius: 999px;
      background: rgba(30, 41, 59, 0.8);
      color: #cbd5e1;
      padding: 2px 8px;
      font: 10.5px/1.3 system-ui, sans-serif;
      font-weight: 600;
      cursor: pointer;
    }
    .dem-tilt-btn[aria-pressed="true"] {
      background: #0f766e;
      border-color: #5eead4;
      color: #ffffff;
    }
    .dem-ramp {
      height: 8px;
      border-radius: 999px;
      background: linear-gradient(90deg,
        #0d9488 0%,
        #22c55e 18%,
        #84cc16 34%,
        #eab308 50%,
        #f97316 66%,
        #c2410c 82%,
        #e2e8f0 100%
      );
      border: 1px solid rgba(255, 255, 255, 0.14);
    }
    .dem-ticks {
      display: flex;
      justify-content: space-between;
      font-size: 9.5px;
      color: #94a3b8;
    }
    .dem-controls {
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 8px;
      font-size: 10.5px;
      color: #cbd5e1;
    }
    .dem-controls label {
      display: inline-flex;
      align-items: center;
      gap: 5px;
    }
    .dem-controls input[type="range"] {
      width: 72px;
      accent-color: #14b8a6;
      cursor: pointer;
    }
    .dem-readout {
      font-weight: 600;
      color: #5eead4;
      text-align: right;
      white-space: nowrap;
      overflow: hidden;
      text-overflow: ellipsis;
    }
  `;
  (document.head || document.documentElement).appendChild(style);

  const root = document.createElement('div');
  root.id = 'selangor-dem-ui';
  const btn = document.createElement('button');
  btn.id = 'selangor-dem-toggle';
  btn.type = 'button';
  btn.setAttribute('aria-pressed', 'false');
  btn.textContent = '3D Elevation DEM';
  btn.title = 'Toggle 30m ESA Copernicus elevation & 3D hillshade across Selangor';
  root.appendChild(btn);

  const legend = document.createElement('div');
  legend.id = 'selangor-dem-legend';
  legend.hidden = true;
  legend.innerHTML = `
    <div class="dem-head">
      <strong>Selangor Elevation (Copernicus 30m DEM)</strong>
      <button type="button" class="dem-tilt-btn" aria-pressed="false" title="Tilt map for 3D terrain view">3D Tilt</button>
    </div>
    <div class="dem-ramp" aria-hidden="true"></div>
    <div class="dem-ticks">
      <span>0m Coast</span>
      <span>15m Low</span>
      <span>60m Valley</span>
      <span>200m Hills</span>
      <span>1000m+ Peak</span>
    </div>
    <div class="dem-controls">
      <label>Opacity <input type="range" min="25" max="95" value="74" aria-label="Elevation layer opacity"></label>
      <span class="dem-readout">Hover map for elevation</span>
    </div>
  `;

  (document.body || document.documentElement).appendChild(root);
  (document.body || document.documentElement).appendChild(legend);

  const tiltBtn = legend.querySelector('.dem-tilt-btn');
  const opacitySlider = legend.querySelector('input[type="range"]');
  const readout = legend.querySelector('.dem-readout');

  let enabled = false;
  let tilted = false;
  let mapBound = null;
  let lastFetchAt = 0;
  let pendingTimer = null;

  function getMap() {
    return window.__selangorDashboardViz?.getMap?.() || null;
  }

  function findInsertBeforeId(map) {
    const layers = map?.getStyle?.()?.layers || [];
    const prefixes = [
      'selangor-flood-hotspots-layer',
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

  function removeDemLayer() {
    const map = getMap();
    if (!map) return;
    try {
      if (map.getLayer?.(DEM_LAYER_ID)) map.removeLayer(DEM_LAYER_ID);
      if (map.getSource?.(DEM_SOURCE_ID)) map.removeSource(DEM_SOURCE_ID);
    } catch {}
  }

  function ensureDemLayer() {
    if (!enabled) {
      removeDemLayer();
      return true;
    }
    const map = getMap();
    if (!map || !map.isStyleLoaded?.()) return false;
    const beforeId = findInsertBeforeId(map);
    if (!map.getSource(DEM_SOURCE_ID)) {
      map.addSource(DEM_SOURCE_ID, {
        type: 'image',
        url: '/full/selangor-dem.png',
        coordinates: DEM_COORDS,
      });
    }
    if (!map.getLayer(DEM_LAYER_ID)) {
      map.addLayer(
        {
          id: DEM_LAYER_ID,
          type: 'raster',
          source: DEM_SOURCE_ID,
          paint: {
            'raster-opacity': Number(opacitySlider.value) / 100,
            'raster-fade-duration': 150,
            'raster-resampling': 'linear',
          },
          layout: { visibility: 'visible' },
        },
        beforeId,
      );
    } else {
      map.setLayoutProperty(DEM_LAYER_ID, 'visibility', 'visible');
      map.setPaintProperty(DEM_LAYER_ID, 'raster-opacity', Number(opacitySlider.value) / 100);
      // Keep DEM strictly below flood-forecast contours & rivers without recreating the source.
      if (beforeId) {
        const ids = (map.getStyle?.()?.layers || []).map((l) => l.id);
        const demIdx = ids.indexOf(DEM_LAYER_ID);
        const targetIdx = ids.indexOf(beforeId);
        if (demIdx > targetIdx && targetIdx >= 0) {
          try { map.moveLayer(DEM_LAYER_ID, beforeId); } catch {}
        }
      }
    }
    if (mapBound !== map) {
      mapBound = map;
      map.on('styledata', () => {
        if (!enabled) return;
        const m = getMap();
        if (!m || !m.isStyleLoaded?.()) return;
        if (!m.getLayer(DEM_LAYER_ID)) {
          ensureDemLayer();
        } else {
          const bId = findInsertBeforeId(m);
          if (bId) {
            const ids = (m.getStyle?.()?.layers || []).map((l) => l.id);
            const demIdx = ids.indexOf(DEM_LAYER_ID);
            const targetIdx = ids.indexOf(bId);
            if (demIdx > targetIdx && targetIdx >= 0) {
              try { m.moveLayer(DEM_LAYER_ID, bId); } catch {}
            }
          }
        }
      });
      map.on('mousemove', onMapHover);
    }
    return true;
  }

  async function queryElevation(lng, lat) {
    if (lng < 100.76 || lng > 102.00 || lat < 2.55 || lat > 3.92) {
      readout.textContent = 'Outside Selangor DEM';
      return;
    }
    try {
      const res = await fetch(`/full/api/elevation?lon=${lng.toFixed(4)}&lat=${lat.toFixed(4)}`);
      if (!res.ok) return;
      const data = await res.json();
      if (typeof data?.elevation_m === 'number') {
        readout.textContent = `${data.elevation_m.toFixed(1)} m ASL · ${data.zone}`;
      }
    } catch {}
  }

  function onMapHover(ev) {
    if (!enabled || !ev?.lngLat) return;
    const { lng, lat } = ev.lngLat;
    const now = Date.now();
    if (now - lastFetchAt >= 130) {
      lastFetchAt = now;
      void queryElevation(lng, lat);
    } else {
      clearTimeout(pendingTimer);
      pendingTimer = setTimeout(() => {
        lastFetchAt = Date.now();
        void queryElevation(lng, lat);
      }, 140);
    }
  }

  function setEnabled(next) {
    enabled = Boolean(next);
    btn.setAttribute('aria-pressed', String(enabled));
    legend.hidden = !enabled;
    if (!enabled) {
      removeDemLayer();
      if (tilted) {
        tilted = false;
        tiltBtn.setAttribute('aria-pressed', 'false');
        getMap()?.easeTo?.({ pitch: 0, bearing: 0, duration: 500 });
      }
      layoutBottomDock();
      return;
    }
    if (!ensureDemLayer()) {
      let tries = 0;
      const retry = setInterval(() => {
        tries += 1;
        if (ensureDemLayer() || tries >= 20) clearInterval(retry);
      }, 300);
    }
    layoutBottomDock();
  }

  btn.addEventListener('click', () => setEnabled(!enabled));

  opacitySlider.addEventListener('input', () => {
    const map = getMap();
    if (map?.getLayer?.(DEM_LAYER_ID)) {
      map.setPaintProperty(DEM_LAYER_ID, 'raster-opacity', Number(opacitySlider.value) / 100);
    }
  });

  tiltBtn.addEventListener('click', () => {
    tilted = !tilted;
    tiltBtn.setAttribute('aria-pressed', String(tilted));
    const map = getMap();
    if (map?.easeTo) {
      map.easeTo({
        pitch: tilted ? 48 : 0,
        bearing: tilted ? -14 : 0,
        duration: 600,
      });
    }
  });

  // Keep elevation legend neatly above the dock and strictly to the left of JPS station monitoring
  // (and Ask Hermes / Reports & News if open).
  function layoutBottomDock() {
    const edgeRight = 14;
    let minLeft = window.innerWidth - edgeRight;

    const jps = document.querySelector('.selangor-jps-panel');
    if (jps) {
      const jr = jps.getBoundingClientRect();
      if (jr.width > 40 && jr.height > 120) {
        minLeft = Math.min(minLeft, jr.left - 12);
      }
    }

    const hermesAside = document.querySelector('#selangor-hermes aside');
    if (hermesAside && !hermesAside.hidden) {
      const hr = hermesAside.getBoundingClientRect();
      if (hr.width > 40) minLeft = Math.min(minLeft, hr.left - 12);
    }

    const repCard = document.getElementById('selangor-reports-card');
    if (repCard && !repCard.hidden) {
      const rr = repCard.getBoundingClientRect();
      if (rr.width > 40 && rr.right > window.innerWidth * 0.45) {
        minLeft = Math.min(minLeft, rr.left - 12);
      }
    }

    const desiredRight = Math.max(edgeRight, Math.round(window.innerWidth - minLeft));
    const legendW = legend.getBoundingClientRect().width || 276;
    const maxRight = Math.max(edgeRight, Math.round(window.innerWidth - legendW - 12));
    legend.style.right = `${Math.min(desiredRight, maxRight)}px`;
  }

  window.addEventListener('resize', layoutBottomDock);
  const obs = new MutationObserver(() => requestAnimationFrame(layoutBottomDock));
  obs.observe(document.body || document.documentElement, { childList: true, subtree: true, attributes: true, attributeFilter: ['hidden', 'style'] });
  setTimeout(layoutBottomDock, 250);
  setTimeout(layoutBottomDock, 1200);
})();
