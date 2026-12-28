(() => {
  const root = document.getElementById('selangor-hermes');
  const panel = root.querySelector('aside');
  const open = root.querySelector('[data-hermes-open]') || document.querySelector('[data-hermes-open]');
  const close = root.querySelector('[data-hermes-close]');
  const log = root.querySelector('[role="log"]');
  const status = root.querySelector('[role="status"]');
  const form = root.querySelector('form');
  const input = root.querySelector('textarea');
  const send = root.querySelector('[type="submit"]');
  const clear = root.querySelector('[data-hermes-clear]');
  let clearViz = root.querySelector('[data-hermes-clear-viz]');
  if (!clearViz && clear?.parentElement) {
    clearViz = document.createElement('button');
    clearViz.type = 'button';
    clearViz.dataset.hermesClearViz = '';
    clearViz.textContent = 'Clear highlight';
    clearViz.hidden = true;
    clear.after(clearViz);
  }
  const conversation = [];
  const configured = root.dataset.configured === 'true';
  const SIZE_KEY = 'selangor-hermes-chat-size';

  // Ensure resizable chatbox styles & drag handles exist even if index.html was cached by the service worker.
  function setupResizableChat() {
    if (!document.getElementById('selangor-hermes-resize-style')) {
      const style = document.createElement('style');
      style.id = 'selangor-hermes-resize-style';
      style.textContent = `
        #selangor-hermes .hermes-card {
          position: relative;
          min-width: 18rem;
          min-height: 16rem;
          max-width: calc(100vw - 2rem);
          max-height: calc(100dvh - 5rem);
        }
        #selangor-hermes .hermes-resize-left,
        #selangor-hermes .hermes-resize-top,
        #selangor-hermes .hermes-resize-tl {
          position: absolute;
          z-index: 5;
          touch-action: none;
        }
        #selangor-hermes .hermes-resize-left { top: 12px; bottom: 0; left: -4px; width: 9px; cursor: ew-resize; }
        #selangor-hermes .hermes-resize-top { top: -4px; left: 12px; right: 0; height: 9px; cursor: ns-resize; }
        #selangor-hermes .hermes-resize-tl { top: -4px; left: -4px; width: 16px; height: 16px; cursor: nwse-resize; border-top-left-radius: .65rem; }
        #selangor-hermes .hermes-resize-tl::after {
          content: "";
          position: absolute;
          top: 5px; left: 5px;
          width: 7px; height: 7px;
          border-top: 2px solid #6b88a3;
          border-left: 2px solid #6b88a3;
          border-top-left-radius: 2px;
          opacity: .75;
        }
        #selangor-hermes .hermes-resize-tl:hover::after { border-color: #9bd8ff; opacity: 1; }
      `;
      (document.head || document.documentElement).appendChild(style);
    }

    const clampWidth = (w) => Math.max(260, Math.min(Math.round(w), Math.max(260, window.innerWidth - 32)));
    const clampHeight = (h) => Math.max(240, Math.min(Math.round(h), Math.max(240, window.innerHeight - 80)));

    try {
      const saved = JSON.parse(window.localStorage.getItem(SIZE_KEY) || 'null');
      if (saved && Number.isFinite(saved.w) && Number.isFinite(saved.h)) {
        panel.style.width = `${clampWidth(saved.w)}px`;
        panel.style.height = `${clampHeight(saved.h)}px`;
      }
    } catch {}

    const attachHandle = (className, axes) => {
      if (panel.querySelector(`.${className}`)) return;
      const handle = document.createElement('div');
      handle.className = className;
      handle.title = 'Drag to resize Ask Hermes';
      handle.addEventListener('pointerdown', (event) => {
        if (event.button !== 0) return;
        event.preventDefault();
        handle.setPointerCapture?.(event.pointerId);
        const startX = event.clientX;
        const startY = event.clientY;
        const rect = panel.getBoundingClientRect();
        const startW = rect.width;
        const startH = rect.height;

        const onMove = (moveEvent) => {
          if (axes.includes('w')) panel.style.width = `${clampWidth(startW + (startX - moveEvent.clientX))}px`;
          if (axes.includes('h')) panel.style.height = `${clampHeight(startH + (startY - moveEvent.clientY))}px`;
        };
        const onUp = () => {
          window.removeEventListener('pointermove', onMove);
          window.removeEventListener('pointerup', onUp);
          window.removeEventListener('pointercancel', onUp);
          try {
            const finalRect = panel.getBoundingClientRect();
            window.localStorage.setItem(SIZE_KEY, JSON.stringify({ w: Math.round(finalRect.width), h: Math.round(finalRect.height) }));
          } catch {}
        };
        window.addEventListener('pointermove', onMove);
        window.addEventListener('pointerup', onUp);
        window.addEventListener('pointercancel', onUp);
      });
      panel.append(handle);
    };

    attachHandle('hermes-resize-left', 'w');
    attachHandle('hermes-resize-top', 'h');
    attachHandle('hermes-resize-tl', 'wh');
  }
  setupResizableChat();

  function showChat(visible, focus = false) {
    panel.hidden = !visible;
    open.hidden = false;
    open.setAttribute('aria-expanded', String(visible));
    if (focus) (visible ? close : open).focus();
  }

  function showStationOnMap(code, metric) {
    const monitoring = document.querySelector('.selangor-jps-panel');
    const mode = monitoring?.querySelector('select[aria-label="Monitoring data"]');
    const district = monitoring?.querySelector('select[aria-label="District"]');
    const search = monitoring?.querySelector('input[aria-label="Find a station"]');
    if (!mode || !district || !search) {
      status.textContent = 'The JPS station panel is still loading. Try Show on map again shortly.';
      return;
    }
    monitoring.querySelector('.jps-header button[aria-expanded="false"]')?.click();
    const layers = Array.from(monitoring.querySelectorAll('.jps-layer-buttons button'))
      .find((button) => button.textContent.trim() === 'JPS layers');
    if (layers?.getAttribute('aria-pressed') === 'false') layers.click();
    if (district.value) {
      district.value = '';
      district.dispatchEvent(new Event('change', { bubbles: true }));
    }
    mode.value = metric;
    mode.dispatchEvent(new Event('change', { bubbles: true }));
    search.value = code;
    search.dispatchEvent(new Event('input', { bubbles: true }));
    const cards = Array.from(monitoring.querySelectorAll('.jps-station')).filter((card) =>
      Array.from(card.querySelectorAll('.jps-station-detail p')).some((field) => {
        const match = /^Station code\s+(.+)$/i.exec(field.textContent.trim());
        return match?.[1].trim().toUpperCase() === code.toUpperCase();
      }));
    if (cards.length !== 1) {
      status.textContent = `${code} couldn’t be uniquely located in the current JPS panel.`;
      return;
    }
    const [card] = cards;
    card.open = true;
    card.scrollIntoView?.({ block: 'nearest' });
    const zoom = card.querySelector('.jps-station-detail button');
    if (!zoom) {
      status.textContent = `Details opened for ${code}. Its map location is unavailable.`;
      return;
    }
    zoom.click();
    status.textContent = `Showing ${code} on the map.`;
    if (matchMedia('(max-width: 899px)').matches) showChat(false);
  }

  function parseVizToken(token) {
    const rain = /^\[\[viz:top_rain:(hour|today):(\d{1,2})(?::([A-Z_]{2,40}))?\]\]$/i.exec(token);
    if (rain) {
      const district = (rain[3] || 'ALL').replace(/_/g, ' ').toUpperCase();
      const periodLabel = rain[1].toLowerCase() === 'today' ? 'since midnight' : 'last hour';
      const areaLabel = district === 'ALL' ? '' : ` · ${district.toLowerCase().replace(/\b\w/g, (c) => c.toUpperCase())}`;
      return {
        spec: { type: 'top_rain', period: rain[1].toLowerCase(), limit: Number(rain[2]), district },
        label: `Visualize on map · Top rain (${periodLabel}${areaLabel})`,
      };
    }
    const alerts = /^\[\[viz:water_alerts:(alert|warning|danger)(?::([A-Z_]{2,40}))?\]\]$/i.exec(token);
    if (alerts) {
      const level = alerts[1].toLowerCase();
      const district = (alerts[2] || 'ALL').replace(/_/g, ' ').toUpperCase();
      const areaLabel = district === 'ALL' ? '' : ` · ${district.toLowerCase().replace(/\b\w/g, (c) => c.toUpperCase())}`;
      return {
        spec: { type: 'water_alerts', threshold: level, district },
        label: `Visualize on map · ${level[0].toUpperCase() + level.slice(1)}+ gauges${areaLabel}`,
      };
    }
    const focus = /^\[\[viz:focus:([A-Z_]{2,40}):([a-zA-Z,]{1,120})\]\]$/i.exec(token);
    if (focus) {
      const district = focus[1].replace(/_/g, ' ').toUpperCase();
      const layers = focus[2].split(',').filter(Boolean);
      const areaLabel = district === 'ALL' ? 'Selangor' : district.toLowerCase().replace(/\b\w/g, (c) => c.toUpperCase());
      if (layers.length === 1 && ['potholes', 'news', 'social'].includes(layers[0].toLowerCase())) {
        const kind = layers[0].toLowerCase();
        const kindLbl = kind === 'potholes' ? 'potholes' : (kind === 'news' ? 'flood news' : 'X social flood posts');
        return {
          spec: { type: 'archive', kind, district, includeHistorical: true },
          label: `Visualize on map · All ${kindLbl} incl. historical${district === 'ALL' ? '' : ` · ${areaLabel}`}`,
        };
      }
      return {
        spec: { type: 'focus', district, layers },
        label: `Visualize on map · ${areaLabel}`,
      };
    }
    const stations = /^\[\[viz:stations:(rain|water):([A-Z0-9_,-]{1,220})\]\]$/i.exec(token);
    if (stations) {
      const codes = stations[2].split(',').map((c) => c.trim().toUpperCase()).filter(Boolean).slice(0, 8);
      return {
        spec: { type: 'stations', metric: stations[1].toLowerCase(), codes },
        label: `Visualize on map · ${codes.length} station${codes.length === 1 ? '' : 's'}`,
      };
    }
    const forecast = /^\[\[viz:flood_forecast:(0|1|3|6)(?::([A-Z_]{2,40}))?\]\]$/i.exec(token);
    if (forecast) {
      const horizon = Number(forecast[1]);
      const district = (forecast[2] || 'ALL').replace(/_/g, ' ').toUpperCase();
      const hLabel = horizon === 0 ? 'Now' : `+${horizon}h`;
      const areaLabel = district === 'ALL' ? '' : ` · ${district.toLowerCase().replace(/\b\w/g, (c) => c.toUpperCase())}`;
      return {
        spec: { type: 'flood_forecast', horizon, district },
        label: `Visualize on map · Flood forecast (${hLabel}${areaLabel})`,
      };
    }
    const archive = /^\[\[viz:(potholes|news|social):([A-Z_]{2,40}):(all|recent)\]\]$/i.exec(token);
    if (archive) {
      const kind = archive[1].toLowerCase();
      const district = archive[2].replace(/_/g, ' ').toUpperCase();
      const includeHistorical = archive[3].toLowerCase() === 'all';
      const areaLabel = district === 'ALL' ? '' : ` · ${district.toLowerCase().replace(/\b\w/g, (c) => c.toUpperCase())}`;
      const kindLbl = kind === 'potholes' ? 'potholes' : (kind === 'news' ? 'flood news' : 'X social flood posts');
      const winLbl = kind === 'potholes' ? '14d' : '7d';
      return {
        spec: { type: 'archive', kind, district, includeHistorical },
        label: includeHistorical
          ? `Visualize on map · All ${kindLbl} incl. historical${areaLabel}`
          : `Visualize on map · Recent ${kindLbl} ${winLbl}${areaLabel}`,
      };
    }
    return null;
  }

  const HP_SRC_ID = 'selangor-hermes-potholes-src';
  const HP_AREA_SRC_ID = 'selangor-hermes-areas-src';
  const HP_AREA_FILL_ID = 'selangor-hermes-areas-fill';
  const HP_AREA_LINE_ID = 'selangor-hermes-areas-line';
  const HP_HALO_ID = 'selangor-hermes-potholes-halo';
  const HP_DOT_ID = 'selangor-hermes-potholes-dots';
  let hpPopupEl = null;
  let hpClickBoundMap = null;
  let hpActiveKind = 'potholes';

  function ensureHpPopup() {
    if (hpPopupEl && document.contains(hpPopupEl)) return hpPopupEl;
    if (!document.getElementById('selangor-hermes-pothole-style')) {
      const st = document.createElement('style');
      st.id = 'selangor-hermes-pothole-style';
      st.textContent = `
        #selangor-hermes-pothole-popup[hidden] { display: none !important; }
        #selangor-hermes-pothole-popup {
          position: fixed;
          z-index: 1006;
          max-width: 19.5rem;
          padding: 9px 11px;
          border-radius: 10px;
          border: 1px solid rgba(168, 85, 247, 0.55);
          background: rgba(11, 18, 32, 0.96);
          backdrop-filter: blur(8px);
          color: #e2e8f0;
          font: 11px/1.45 system-ui, -apple-system, sans-serif;
          box-shadow: 0 12px 30px rgba(0, 0, 0, 0.62);
        }
        #selangor-hermes-pothole-popup .hp-head {
          display: flex;
          justify-content: space-between;
          align-items: flex-start;
          gap: 8px;
          margin-bottom: 4px;
        }
        #selangor-hermes-pothole-popup .hp-head strong { color: #f8fafc; font-size: 11.8px; }
        #selangor-hermes-pothole-popup .hp-close {
          border: none; background: transparent; color: #94a3b8; cursor: pointer; font-size: 14px; line-height: 1; padding: 0;
        }
        #selangor-hermes-pothole-popup .hp-close:hover { color: #ffffff; }
        #selangor-hermes-pothole-popup .hp-pill {
          display: inline-block; padding: 1px 6px; border-radius: 999px; font-size: 9.5px; font-weight: 700; margin-bottom: 4px;
        }
        #selangor-hermes-pothole-popup .hp-recent { background: rgba(249,115,22,0.22); border: 1px solid rgba(251,146,60,0.55); color: #fdba74; }
        #selangor-hermes-pothole-popup .hp-hist { background: rgba(168,85,247,0.24); border: 1px solid rgba(192,132,252,0.55); color: #e9d5ff; }
        #selangor-hermes-pothole-popup a { color: #93c5fd; text-decoration: underline; }
      `;
      (document.head || document.documentElement).appendChild(st);
    }
    hpPopupEl = document.createElement('div');
    hpPopupEl.id = 'selangor-hermes-pothole-popup';
    hpPopupEl.hidden = true;
    (document.fullscreenElement || document.webkitFullscreenElement || document.body || document.documentElement).appendChild(hpPopupEl);
    return hpPopupEl;
  }

  function clearHermesPotholesOverlay() {
    if (hpPopupEl) hpPopupEl.hidden = true;
    const map = window.__selangorDashboardViz?.getMap?.();
    if (!map) return;
    try {
      for (const lid of [HP_DOT_ID, HP_HALO_ID, HP_AREA_LINE_ID, HP_AREA_FILL_ID]) {
        if (map.getLayer?.(lid)) map.removeLayer(lid);
      }
      for (const sid of [HP_SRC_ID, HP_AREA_SRC_ID]) {
        if (map.getSource?.(sid)) map.removeSource(sid);
      }
    } catch {}
  }

  function showHpPopup(props, pointPx, canvasRect) {
    const el = ensureHpPopup();
    const esc = (v) => String(v ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
    const isHist = props.is_historical === true || props.is_historical === 'true';
    const kind = props._archive_kind || hpActiveKind;
    const badgeCls = isHist ? 'hp-hist' : 'hp-recent';
    const badgeTxt = props['Archive status'] || (isHist ? 'Historical (archived)' : 'Recent');
    const link = props['View photo or post'] || props['Read latest report'];
    const linkTxt = kind === 'potholes' ? 'View photo or post ↗' : 'Read latest report ↗';
    let sub1 = '';
    let sub2 = '';
    if (kind === 'potholes') {
      const conf = props['AI confidence'] ? ` · AI ${esc(props['AI confidence'])}` : '';
      sub1 = `${esc(props.District || 'Selangor')} · <strong>${esc(props.Severity || 'Unverified')}</strong> (${esc(props.Verification || 'Unverified')}${conf})`;
      sub2 = `${esc(props['Reported (MYT)'] || '')} (${esc(props['Report age'] || '')}) · ${esc(props.Source || '')}`;
    } else {
      const cnt = props.Reports ? ` · ${esc(props.Reports)} report${Number(props.Reports) === 1 ? '' : 's'}` : '';
      const lang = props.Language ? ` · ${esc(props.Language)}` : '';
      sub1 = `${esc(props.Alert || 'Reported flooding')}${cnt}`;
      sub2 = `${esc(props['Published (MYT)'] || '')} (${esc(props['News age'] || '')}) · ${esc(props.Sources || '')}${lang}`;
    }
    el.innerHTML =
      `<div class="hp-head"><strong>${esc(props.Location || 'Selangor')}</strong><button type="button" class="hp-close" aria-label="Close">×</button></div>` +
      `<span class="hp-pill ${badgeCls}">${esc(badgeTxt)}</span>` +
      `<div style="color:#cbd5e1;">${sub1}</div>` +
      `<div style="color:#94a3b8;font-size:10px;">${sub2}</div>` +
      (props.Headline ? `<div style="margin-top:4px;color:#e2e8f0;">${esc(props.Headline)}</div>` : '') +
      (link ? `<div style="margin-top:4px;"><a href="${esc(link)}" target="_blank" rel="noopener noreferrer">${linkTxt}</a></div>` : '');
    el.hidden = false;
    el.querySelector('.hp-close')?.addEventListener('click', () => { el.hidden = true; });
    const sx = (canvasRect?.left || 0) + pointPx.x;
    const sy = (canvasRect?.top || 0) + pointPx.y;
    const w = el.offsetWidth || 260;
    const h = el.offsetHeight || 130;
    el.style.left = `${Math.round(Math.max(10, Math.min(window.innerWidth - w - 10, sx + 14)))}px`;
    el.style.top = `${Math.round(Math.max(10, Math.min(window.innerHeight - h - 10, sy - h - 14)))}px`;
  }

  function _extendBoundsFromGeom(geom, box) {
    if (!geom) return;
    const walk = (arr) => {
      if (!Array.isArray(arr) || !arr.length) return;
      if (typeof arr[0] === 'number' && typeof arr[1] === 'number') {
        if (arr[0] < box[0]) box[0] = arr[0];
        if (arr[1] < box[1]) box[1] = arr[1];
        if (arr[0] > box[2]) box[2] = arr[0];
        if (arr[1] > box[3]) box[3] = arr[1];
        return;
      }
      for (const child of arr) walk(child);
    };
    walk(geom.coordinates);
  }

  async function showHermesArchiveOnMap(spec) {
    const map = window.__selangorDashboardViz?.getMap?.();
    if (!map) {
      status.textContent = 'The map is still loading. Try Visualize on map again shortly.';
      return;
    }
    window.__selangorDashboardViz?.clear?.();
    clearHermesPotholesOverlay();
    const kind = spec.kind || 'potholes';
    hpActiveKind = kind;
    const qs = new URLSearchParams();
    if (spec.includeHistorical) qs.set('historical', '1');
    if (spec.district && spec.district !== 'ALL') qs.set('district', spec.district);
    const qstr = qs.toString() ? `?${qs.toString()}` : '';
    const kindLbl = kind === 'potholes' ? 'potholes' : (kind === 'news' ? 'flood news reports' : 'X social flood reports');
    const winDays = kind === 'potholes' ? '14d' : '7d';
    status.textContent = `Loading ${kindLbl} onto the map…`;
    try {
      const pinUrl = kind === 'potholes'
        ? `/full/potholes.geojson${qstr}`
        : (kind === 'news' ? `/full/flood-news.geojson${qstr}` : `/full/x-flood.geojson${qstr}`);
      const areaUrl = kind === 'potholes'
        ? null
        : (kind === 'news' ? `/full/flood-news-areas.geojson${qstr}` : `/full/x-flood-areas.geojson${qstr}`);
      const [pinFc, areaFc] = await Promise.all([
        fetch(pinUrl, { cache: 'no-store' }).then((r) => r.json()),
        areaUrl ? fetch(areaUrl, { cache: 'no-store' }).then((r) => r.json()) : Promise.resolve(null),
      ]);
      const rawPins = Array.isArray(pinFc?.features) ? pinFc.features : [];
      const rawAreas = Array.isArray(areaFc?.features) ? areaFc.features : [];
      if (!rawPins.length && !rawAreas.length) {
        status.textContent = `No saved ${kindLbl} matched that filter.`;
        if (clearViz) clearViz.hidden = true;
        return;
      }

      // Slightly fan out stacked pins sharing identical coordinates so every report is individually visible & clickable.
      const seenCoord = new Map();
      const pinFeats = rawPins.map((feat) => {
        const [lon, lat] = feat.geometry?.coordinates || [0, 0];
        const key = `${lon.toFixed(5)},${lat.toFixed(5)}`;
        const count = seenCoord.get(key) || 0;
        seenCoord.set(key, count + 1);
        if (count === 0) return feat;
        const ang = (count - 1) * 1.35 + 0.55;
        const dist = 0.0014 * Math.ceil(count / 6);
        return {
          ...feat,
          geometry: { type: 'Point', coordinates: [lon + Math.cos(ang) * dist, lat + Math.sin(ang) * dist] },
        };
      });

      if (rawAreas.length) {
        map.addSource(HP_AREA_SRC_ID, { type: 'geojson', data: { type: 'FeatureCollection', features: rawAreas } });
        map.addLayer({
          id: HP_AREA_FILL_ID,
          type: 'fill',
          source: HP_AREA_SRC_ID,
          paint: {
            'fill-color': ['coalesce', ['get', 'fill'], '#a855f7'],
            'fill-opacity': ['case', ['==', ['get', 'is_historical'], true], 0.09, 0.12],
          },
        });
        map.addLayer({
          id: HP_AREA_LINE_ID,
          type: 'line',
          source: HP_AREA_SRC_ID,
          paint: {
            'line-color': ['coalesce', ['get', 'stroke'], '#a855f7'],
            'line-width': ['case', ['==', ['get', 'is_historical'], true], 2.0, 2.6],
            'line-dasharray': [2, 1.5],
            'line-opacity': 0.9,
          },
        });
      }

      if (pinFeats.length) {
        map.addSource(HP_SRC_ID, { type: 'geojson', data: { type: 'FeatureCollection', features: pinFeats } });
        map.addLayer({
          id: HP_HALO_ID,
          type: 'circle',
          source: HP_SRC_ID,
          paint: {
            'circle-radius': ['case', ['==', ['get', 'is_historical'], true], 13.5, 15],
            'circle-color': ['coalesce', ['get', 'marker-color'], '#f97316'],
            'circle-opacity': ['case', ['==', ['get', 'is_historical'], true], 0.25, 0.30],
            'circle-blur': 0.55,
          },
        });
        map.addLayer({
          id: HP_DOT_ID,
          type: 'circle',
          source: HP_SRC_ID,
          paint: {
            'circle-radius': ['case', ['==', ['get', 'is_historical'], true], 6.8, 8],
            'circle-color': ['coalesce', ['get', 'marker-color'], '#f97316'],
            'circle-stroke-color': ['case', ['==', ['get', 'is_historical'], true], '#f3e8ff', '#ffffff'],
            'circle-stroke-width': 2.2,
          },
        });
      }

      if (hpClickBoundMap !== map) {
        hpClickBoundMap = map;
        map.on('click', HP_DOT_ID, (ev) => {
          const f = ev.features?.[0];
          if (!f) return;
          showHpPopup(f.properties || {}, ev.point, map.getCanvas?.()?.getBoundingClientRect?.());
        });
        map.on('click', HP_AREA_FILL_ID, (ev) => {
          const pinHits = map.getLayer(HP_DOT_ID) ? map.queryRenderedFeatures(ev.point, { layers: [HP_DOT_ID] }) : [];
          if (pinHits.length) return;
          const f = ev.features?.[0];
          if (!f) return;
          showHpPopup(f.properties || {}, ev.point, map.getCanvas?.()?.getBoundingClientRect?.());
        });
        map.on('mouseenter', HP_DOT_ID, () => { try { map.getCanvas().style.cursor = 'pointer'; } catch {} });
        map.on('mouseleave', HP_DOT_ID, () => { try { map.getCanvas().style.cursor = ''; } catch {} });
      }

      const box = [Infinity, Infinity, -Infinity, -Infinity];
      for (const f of [...pinFeats, ...rawAreas]) _extendBoundsFromGeom(f.geometry, box);
      if (Number.isFinite(box[0])) {
        if (Math.abs(box[2] - box[0]) < 0.002 && Math.abs(box[3] - box[1]) < 0.002) {
          map.easeTo?.({ center: [box[0], box[1]], zoom: 13.0, duration: 750 });
        } else {
          map.fitBounds?.([[box[0], box[1]], [box[2], box[3]]], { padding: 72, maxZoom: 12.6, duration: 750 });
        }
      }
      const allFeats = [...pinFeats, ...rawAreas];
      const histCount = allFeats.filter((f) => f.properties?.is_historical).length;
      const recentCount = allFeats.length - histCount;
      const areaNote = rawAreas.length ? ` (${pinFeats.length} pins, ${rawAreas.length} area outlines)` : '';
      status.textContent = spec.includeHistorical
        ? `Showing all ${allFeats.length} ${kindLbl}${areaNote}: ${recentCount} recent (≤${winDays}) · ${histCount} historical (>${winDays} purple). Click any item for details.`
        : `Showing ${allFeats.length} recent ${kindLbl} (≤${winDays})${areaNote}. Click any item for details.`;
      if (clearViz) clearViz.hidden = false;
      if (matchMedia('(max-width: 899px)').matches) showChat(false);
    } catch {
      status.textContent = `Could not load ${kindLbl} onto the map.`;
    }
  }

  function runMapViz(spec) {
    if (spec?.type === 'archive') {
      void showHermesArchiveOnMap(spec);
      return;
    }
    clearHermesPotholesOverlay();
    const bridge = window.__selangorDashboardViz;
    if (!bridge?.apply) {
      status.textContent = 'The map visualization plugin is still loading. Try again shortly.';
      return;
    }
    const outcome = bridge.apply(spec);
    if (outcome?.message) status.textContent = outcome.message;
    if (clearViz) clearViz.hidden = !outcome?.highlighted;
    if (matchMedia('(max-width: 899px)').matches) showChat(false);
  }

  function appendReplyText(container, text) {
    const pattern = /(https?:\/\/[^\s<>"\])]+|\[\[map:(?:water|rain):[a-z0-9_-]{1,40}\]\]|\[\[viz:[a-z0-9_:,-]{3,240}\]\])/gi;
    for (const part of text.split(pattern)) {
      const action = /^\[\[map:(water|rain):([a-z0-9_-]{1,40})\]\]$/i.exec(part);
      const viz = !action && part.startsWith('[[viz:') ? parseVizToken(part) : null;
      if (action) {
        const button = document.createElement('button');
        button.type = 'button';
        button.className = 'hermes-viz-btn';
        button.textContent = 'Show on map';
        button.setAttribute('aria-label', `Show station ${action[2]} on map`);
        button.addEventListener('click', () => showStationOnMap(action[2], action[1].toLowerCase()));
        container.append(button);
      } else if (viz) {
        const button = document.createElement('button');
        button.type = 'button';
        button.className = 'hermes-viz-btn';
        button.textContent = viz.label;
        button.addEventListener('click', () => runMapViz(viz.spec));
        container.append(button);
      } else if (/^https?:\/\//i.test(part)) {
        const link = document.createElement('a');
        link.href = part.replace(/[.,;:!?]+$/, '');
        link.textContent = link.href;
        link.target = '_blank';
        link.rel = 'noopener noreferrer';
        container.append(link, part.slice(link.getAttribute('href').length));
      } else {
        container.append(part);
      }
    }
  }

  function appendReply(container, content) {
    const lines = content.split('\n');
    const cells = (line) => line?.includes('|') ? line.trim().replace(/^\||\|$/g, '').split('|').map((cell) => cell.trim()) : [];
    let textStart = 0;
    for (let index = 0; index + 2 < lines.length; index++) {
      const header = cells(lines[index]);
      const divider = cells(lines[index + 1]);
      if (header.length < 2 || divider.length !== header.length || !divider.every((cell) => /^:?-{3,}:?$/.test(cell))
          || cells(lines[index + 2]).length !== header.length) continue;

      appendReplyText(container, lines.slice(textStart, index).join('\n'));
      const scroll = document.createElement('div');
      scroll.className = 'hermes-table-scroll';
      scroll.tabIndex = 0;
      scroll.setAttribute('role', 'region');
      scroll.setAttribute('aria-label', 'Station comparison table');
      const table = document.createElement('table');
      const heading = table.createTHead().insertRow();
      for (const label of header) {
        const cell = document.createElement('th');
        cell.scope = 'col';
        cell.textContent = label;
        heading.append(cell);
      }
      const body = table.createTBody();
      index += 2;
      while (index < lines.length) {
        const data = cells(lines[index]);
        if (data.length !== header.length) break;
        const row = body.insertRow();
        for (const value of data) row.insertCell().textContent = value;
        index++;
      }
      scroll.append(table);
      container.append(scroll);
      textStart = index--;
    }
    appendReplyText(container, lines.slice(textStart).join('\n'));
  }

  function message(role, content) {
    const entry = document.createElement(role === 'user' ? 'p' : 'div');
    entry.className = 'hermes-message';
    entry.dataset.role = role;
    if (role === 'user') entry.textContent = content;
    else appendReply(entry, content);
    log.append(entry);
    log.scrollTop = log.scrollHeight;
    return entry;
  }

  open.addEventListener('click', () => showChat(panel.hidden, true));
  close.addEventListener('click', () => showChat(false, true));
  panel.addEventListener('keydown', (event) => {
    if (event.key === 'Escape') {
      event.stopPropagation();
      showChat(false, true);
    }
  });
  clear.addEventListener('click', () => {
    conversation.length = 0;
    log.querySelectorAll('.hermes-message').forEach((entry) => entry.remove());
    window.__selangorDashboardViz?.clear?.();
    clearHermesPotholesOverlay();
    if (clearViz) clearViz.hidden = true;
    status.textContent = '';
    input.focus();
  });
  clearViz?.addEventListener('click', () => {
    window.__selangorDashboardViz?.clear?.();
    clearHermesPotholesOverlay();
    clearViz.hidden = true;
    status.textContent = 'Cleared map highlights.';
  });

  form.addEventListener('submit', async (event) => {
    event.preventDefault();
    const question = input.value.trim();
    if (!question || send.disabled) return;
    send.disabled = true;
    clear.disabled = true;
    input.readOnly = true;
    status.textContent = 'Hermes is checking the saved records…';
    const pending = message('user', question);
    const next = { role: 'user', content: question };
    try {
      const response = await fetch('/full/hermes/chat', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ messages: [...conversation.slice(-8), next] }),
      });
      const result = await response.json();
      if (!response.ok) {
        status.textContent = result.error || 'Hermes could not answer. Try again.';
        pending.remove();
        return;
      }
      conversation.push(next, { role: 'assistant', content: result.reply });
      message('assistant', result.reply);
      input.value = '';
      status.textContent = '';
    } catch {
      pending.remove();
      status.textContent = 'The dashboard could not reach Hermes. Try again shortly.';
    } finally {
      send.disabled = false;
      clear.disabled = false;
      input.readOnly = false;
    }
  });

  if (!configured) {
    status.textContent = 'Chat is offline. The dashboard host can start Hermes.';
    input.disabled = true;
    send.disabled = true;
    clear.disabled = true;
  }
  showChat(false);

  // ---------------- Direct JPS Panel "Include archived history (>7d / >14d)" Toggle ----------------
  // Mounts a clean checkbox right below .jps-layer-buttons inside the JPS monitoring panel so visitors
  // can view historical Flood News, Social Media News (X), and Potholes directly on the map without Ask Hermes.
  (() => {
    const AP_PIN_SRC = 'selangor-archived-panel-pins-src';
    const AP_AREA_SRC = 'selangor-archived-panel-areas-src';
    const AP_AREA_FILL = 'selangor-archived-panel-areas-fill';
    const AP_AREA_LINE = 'selangor-archived-panel-areas-line';
    const AP_HALO = 'selangor-archived-panel-pins-halo';
    const AP_DOT = 'selangor-archived-panel-pins-dots';

    let archEnabled = false;
    let archMapBound = null;
    let archSyncing = false;
    let archLastSig = '';
    let archLastGeo = { pins: [], areas: [] };
    let archNoteEl = null;

    if (!document.getElementById('selangor-archive-toggle-style')) {
      const st = document.createElement('style');
      st.id = 'selangor-archive-toggle-style';
      st.textContent = `
        .jps-archive-wrap {
          margin: 4px 0 6px;
          padding: 5px 7px;
          border-radius: 6px;
          border: 1px solid rgba(168, 85, 247, 0.34);
          background: rgba(30, 20, 52, 0.48);
          display: flex;
          flex-direction: column;
          gap: 3px;
          box-sizing: border-box;
        }
        .jps-archive-wrap label {
          display: flex;
          align-items: center;
          justify-content: flex-start;
          gap: 6px;
          width: auto;
          margin: 0;
          cursor: pointer;
          color: #e9d5ff;
          font-size: 10.5px;
          font-weight: 600;
          line-height: 1.3;
          user-select: none;
        }
        .jps-archive-wrap input[type="checkbox"] {
          width: 13px !important;
          height: 13px !important;
          min-width: 13px !important;
          max-width: 13px !important;
          flex: 0 0 auto !important;
          padding: 0 !important;
          margin: 0 !important;
          accent-color: #a855f7;
          cursor: pointer;
        }
        .jps-archive-note {
          font-size: 9.5px;
          color: #c4b5fd;
          line-height: 1.3;
        }
      `;
      (document.head || document.documentElement).appendChild(st);
    }

    function isMapReady(map) {
      if (!map) return false;
      if (map.isStyleLoaded?.()) return true;
      try {
        const st = map.getStyle?.();
        return Boolean(st && Array.isArray(st.layers) && st.layers.length > 0);
      } catch {
        return false;
      }
    }

    function clearArchivePanelLayers() {
      const map = window.__selangorDashboardViz?.getMap?.();
      if (!map) return;
      try {
        for (const lid of [AP_DOT, AP_HALO, AP_AREA_LINE, AP_AREA_FILL]) {
          if (map.getLayer?.(lid)) map.removeLayer(lid);
        }
        for (const sid of [AP_PIN_SRC, AP_AREA_SRC]) {
          if (map.getSource?.(sid)) map.removeSource(sid);
        }
      } catch {}
    }

    function drawArchivePanelLayers(pins, areas) {
      archLastGeo = { pins, areas };
      const map = window.__selangorDashboardViz?.getMap?.();
      if (!map || !isMapReady(map)) return;
      if (!archEnabled || (!pins.length && !areas.length)) {
        clearArchivePanelLayers();
        return;
      }
      try {
        const areaFc = { type: 'FeatureCollection', features: areas };
        if (areas.length) {
          if (map.getSource(AP_AREA_SRC)) {
            map.getSource(AP_AREA_SRC).setData(areaFc);
          } else {
            map.addSource(AP_AREA_SRC, { type: 'geojson', data: areaFc });
          }
          if (!map.getLayer(AP_AREA_FILL)) {
            map.addLayer({
              id: AP_AREA_FILL,
              type: 'fill',
              source: AP_AREA_SRC,
              paint: {
                'fill-color': ['coalesce', ['get', '_arch_color'], '#a855f7'],
                'fill-opacity': 0.09,
              },
            });
          }
          if (!map.getLayer(AP_AREA_LINE)) {
            map.addLayer({
              id: AP_AREA_LINE,
              type: 'line',
              source: AP_AREA_SRC,
              paint: {
                'line-color': ['coalesce', ['get', '_arch_color'], '#a855f7'],
                'line-width': 2.0,
                'line-dasharray': [2, 1.5],
                'line-opacity': 0.9,
              },
            });
          }
        } else {
          if (map.getLayer(AP_AREA_LINE)) map.removeLayer(AP_AREA_LINE);
          if (map.getLayer(AP_AREA_FILL)) map.removeLayer(AP_AREA_FILL);
          if (map.getSource(AP_AREA_SRC)) map.removeSource(AP_AREA_SRC);
        }
        const pinFc = { type: 'FeatureCollection', features: pins };
        if (pins.length) {
          if (map.getSource(AP_PIN_SRC)) {
            map.getSource(AP_PIN_SRC).setData(pinFc);
          } else {
            map.addSource(AP_PIN_SRC, { type: 'geojson', data: pinFc });
          }
          if (!map.getLayer(AP_HALO)) {
            map.addLayer({
              id: AP_HALO,
              type: 'circle',
              source: AP_PIN_SRC,
              paint: {
                'circle-radius': 13,
                'circle-color': ['coalesce', ['get', '_arch_color'], '#a855f7'],
                'circle-opacity': 0.24,
                'circle-blur': 0.55,
              },
            });
          }
          if (!map.getLayer(AP_DOT)) {
            map.addLayer({
              id: AP_DOT,
              type: 'circle',
              source: AP_PIN_SRC,
              paint: {
                'circle-radius': 6.5,
                'circle-color': ['coalesce', ['get', '_arch_color'], '#a855f7'],
                'circle-stroke-color': '#f3e8ff',
                'circle-stroke-width': 2.0,
              },
            });
          }
        } else {
          if (map.getLayer(AP_DOT)) map.removeLayer(AP_DOT);
          if (map.getLayer(AP_HALO)) map.removeLayer(AP_HALO);
          if (map.getSource(AP_PIN_SRC)) map.removeSource(AP_PIN_SRC);
        }
        if (archMapBound !== map) {
          archMapBound = map;
          map.on('styledata', () => {
            if (!archEnabled) return;
            if ((archLastGeo.pins.length && !map.getSource(AP_PIN_SRC)) || (archLastGeo.areas.length && !map.getSource(AP_AREA_SRC))) {
              drawArchivePanelLayers(archLastGeo.pins, archLastGeo.areas);
            }
          });
          map.on('click', AP_DOT, (ev) => {
            const f = ev.features?.[0];
            if (!f) return;
            showHpPopup(f.properties || {}, ev.point, map.getCanvas?.()?.getBoundingClientRect?.());
          });
          map.on('click', AP_AREA_FILL, (ev) => {
            const pinHits = map.getLayer(AP_DOT) ? map.queryRenderedFeatures(ev.point, { layers: [AP_DOT] }) : [];
            if (pinHits.length) return;
            const f = ev.features?.[0];
            if (!f) return;
            showHpPopup(f.properties || {}, ev.point, map.getCanvas?.()?.getBoundingClientRect?.());
          });
          map.on('mouseenter', AP_DOT, () => { try { map.getCanvas().style.cursor = 'pointer'; } catch {} });
          map.on('mouseleave', AP_DOT, () => { try { map.getCanvas().style.cursor = ''; } catch {} });
        }
      } catch {}
    }

    function activeArchiveKinds() {
      const scope = document.getElementById('selangor-reports-card') || document.querySelector('.selangor-jps-panel');
      const btns = [
        ...Array.from(document.querySelectorAll('#selangor-reports-card [data-rep-layers] button')),
        ...Array.from(document.querySelectorAll('.selangor-jps-panel .jps-layer-buttons button')),
      ];
      if (!scope && !btns.length) return { news: false, social: false, potholes: false };
      const isOn = (label) => {
        const b = btns.find((el) => el.textContent.trim().toLowerCase() === label.toLowerCase());
        return b?.getAttribute('aria-pressed') === 'true';
      };
      return {
        news: isOn('Flood news'),
        social: isOn('Social Media News'),
        potholes: isOn('Potholes'),
      };
    }

    async function syncArchivedOverlay(force = false) {
      if (!archEnabled) {
        archLastSig = '';
        clearArchivePanelLayers();
        archLastGeo = { pins: [], areas: [] };
        if (archNoteEl) archNoteEl.hidden = true;
        return;
      }
      const active = activeArchiveKinds();
      const sig = `${active.news ? 1 : 0}|${active.social ? 1 : 0}|${active.potholes ? 1 : 0}`;
      if (!force && sig === archLastSig) return;
      if (!active.news && !active.social && !active.potholes) {
        archLastSig = sig;
        clearArchivePanelLayers();
        archLastGeo = { pins: [], areas: [] };
        if (archNoteEl) {
          archNoteEl.hidden = false;
          archNoteEl.textContent = 'Turn on Flood news, Social Media News, or Potholes above to show archived history.';
        }
        return;
      }
      if (archSyncing) return;
      archSyncing = true;
      archLastSig = sig;
      if (archNoteEl) {
        archNoteEl.hidden = false;
        archNoteEl.textContent = 'Loading archived history…';
      }
      try {
        const jobs = [];
        if (active.news) {
          jobs.push(
            fetch('/full/flood-news.geojson?historical=1', { cache: 'no-store' }).then((r) => r.json()).then((d) => ({ kind: 'news', geom: 'pin', color: '#818cf8', data: d })),
            fetch('/full/flood-news-areas.geojson?historical=1', { cache: 'no-store' }).then((r) => r.json()).then((d) => ({ kind: 'news', geom: 'area', color: '#818cf8', data: d })),
          );
        }
        if (active.social) {
          jobs.push(
            fetch('/full/x-flood.geojson?historical=1', { cache: 'no-store' }).then((r) => r.json()).then((d) => ({ kind: 'social', geom: 'pin', color: '#c084fc', data: d })),
            fetch('/full/x-flood-areas.geojson?historical=1', { cache: 'no-store' }).then((r) => r.json()).then((d) => ({ kind: 'social', geom: 'area', color: '#c084fc', data: d })),
          );
        }
        if (active.potholes) {
          jobs.push(
            fetch('/full/potholes.geojson?historical=1', { cache: 'no-store' }).then((r) => r.json()).then((d) => ({ kind: 'potholes', geom: 'pin', color: '#e879f9', data: d })),
          );
        }
        const results = await Promise.all(jobs);
        const rawPins = [];
        const rawAreas = [];
        const counts = { news: 0, social: 0, potholes: 0 };
        for (const r of results) {
          const feats = Array.isArray(r.data?.features) ? r.data.features : [];
          for (const f of feats) {
            if (!f?.properties?.is_historical) continue;
            const tagged = {
              ...f,
              properties: { ...f.properties, _archive_kind: r.kind, _arch_color: r.color },
            };
            counts[r.kind] += 1;
            if (r.geom === 'area') rawAreas.push(tagged);
            else rawPins.push(tagged);
          }
        }
        // Slightly separate archived pins that share identical coordinates so each is clickable.
        const seen = new Map();
        const pins = rawPins.map((feat) => {
          const [lon, lat] = feat.geometry?.coordinates || [0, 0];
          const key = `${lon.toFixed(5)},${lat.toFixed(5)}`;
          const c = seen.get(key) || 0;
          seen.set(key, c + 1);
          if (c === 0) return feat;
          const ang = (c - 1) * 1.35 + 0.55;
          const dist = 0.0014 * Math.ceil(c / 6);
          return { ...feat, geometry: { type: 'Point', coordinates: [lon + Math.cos(ang) * dist, lat + Math.sin(ang) * dist] } };
        });
        drawArchivePanelLayers(pins, rawAreas);
        const parts = [];
        if (active.news) parts.push(`${counts.news} archived news`);
        if (active.social) parts.push(`${counts.social} archived X`);
        if (active.potholes) parts.push(`${counts.potholes} archived potholes`);
        if (archNoteEl) {
          archNoteEl.hidden = false;
          archNoteEl.textContent = `Showing on map (purple): ${parts.join(' · ')}. Click any pin for details.`;
        }
      } catch {
        if (archNoteEl) {
          archNoteEl.hidden = false;
          archNoteEl.textContent = 'Could not load archived history.';
        }
      } finally {
        archSyncing = false;
      }
    }

    function mountArchiveToggle() {
      const repCard = document.getElementById('selangor-reports-card');
      const repSlot = repCard?.querySelector('[data-rep-archive-slot]');
      const repLayers = repCard?.querySelector('[data-rep-layers]');
      const panelEl = document.querySelector('.selangor-jps-panel');
      const btnBar = panelEl?.querySelector('.jps-layer-buttons');
      if (!repSlot && !btnBar) return;

      let wrap = document.querySelector('.jps-archive-wrap');
      if (!wrap) {
        wrap = document.createElement('div');
        wrap.className = 'jps-archive-wrap';
        wrap.innerHTML = `
          <label title="Show older archived (>7d news/X, >14d potholes) reports in purple alongside active layers">
            <input type="checkbox" data-jps-archive-chk>
            <span>Include archived history (&gt;7d / &gt;14d)</span>
          </label>
          <div class="jps-archive-note" data-jps-archive-note hidden></div>
        `;
        const chk = wrap.querySelector('[data-jps-archive-chk]');
        archNoteEl = wrap.querySelector('[data-jps-archive-note]');
        chk.addEventListener('change', () => {
          archEnabled = Boolean(chk.checked);
          void syncArchivedOverlay(true);
        });
      }
      if (repSlot && wrap.parentElement !== repSlot) {
        repSlot.appendChild(wrap);
      } else if (!repSlot && btnBar && !wrap.parentElement) {
        const anchor = panelEl.querySelector('.jps-news-controls') || btnBar;
        anchor.after(wrap);
      }
      // Observe aria-pressed changes on whichever container holds the report buttons (deduplicated via dataset flag).
      for (const target of [repLayers, btnBar]) {
        if (target && !target.dataset.archObsBound) {
          target.dataset.archObsBound = '1';
          const obs = new MutationObserver(() => {
            if (archEnabled) void syncArchivedOverlay(false);
          });
          obs.observe(target, { subtree: true, attributes: true, attributeFilter: ['aria-pressed'] });
        }
      }
    }

    const panelObs = new MutationObserver(() => mountArchiveToggle());
    panelObs.observe(document.body || document.documentElement, { childList: true, subtree: true });
    mountArchiveToggle();
    setTimeout(mountArchiveToggle, 600);
    setTimeout(mountArchiveToggle, 1600);
  })();
})();
