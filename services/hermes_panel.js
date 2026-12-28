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
      if (layers.length === 1 && layers[0].toLowerCase() === 'potholes') {
        return {
          spec: { type: 'potholes', district, includeHistorical: true },
          label: `Visualize on map · All potholes incl. historical${district === 'ALL' ? '' : ` · ${areaLabel}`}`,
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
    const potholes = /^\[\[viz:potholes:([A-Z_]{2,40}):(all|recent)\]\]$/i.exec(token);
    if (potholes) {
      const district = potholes[1].replace(/_/g, ' ').toUpperCase();
      const includeHistorical = potholes[2].toLowerCase() === 'all';
      const areaLabel = district === 'ALL' ? '' : ` · ${district.toLowerCase().replace(/\b\w/g, (c) => c.toUpperCase())}`;
      return {
        spec: { type: 'potholes', district, includeHistorical },
        label: includeHistorical
          ? `Visualize on map · All potholes incl. historical${areaLabel}`
          : `Visualize on map · Recent potholes 14d${areaLabel}`,
      };
    }
    return null;
  }

  const HP_SRC_ID = 'selangor-hermes-potholes-src';
  const HP_HALO_ID = 'selangor-hermes-potholes-halo';
  const HP_DOT_ID = 'selangor-hermes-potholes-dots';
  let hpPopupEl = null;
  let hpClickBoundMap = null;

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
          max-width: 19rem;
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
      for (const lid of [HP_DOT_ID, HP_HALO_ID]) {
        if (map.getLayer?.(lid)) map.removeLayer(lid);
      }
      if (map.getSource?.(HP_SRC_ID)) map.removeSource(HP_SRC_ID);
    } catch {}
  }

  function showHpPopup(props, pointPx, canvasRect) {
    const el = ensureHpPopup();
    const esc = (v) => String(v ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
    const isHist = props.is_historical === true || props.is_historical === 'true';
    const badgeCls = isHist ? 'hp-hist' : 'hp-recent';
    const badgeTxt = isHist ? 'Historical (>14d archived)' : 'Recent (≤14d)';
    const link = props['View photo or post'];
    const conf = props['AI confidence'] ? ` · AI ${esc(props['AI confidence'])}` : '';
    el.innerHTML =
      `<div class="hp-head"><strong>${esc(props.Location || 'Reported pothole')}</strong><button type="button" class="hp-close" aria-label="Close">×</button></div>` +
      `<span class="hp-pill ${badgeCls}">${badgeTxt}</span>` +
      `<div style="color:#cbd5e1;">${esc(props.District || 'Selangor')} · <strong>${esc(props.Severity || 'Unverified')}</strong> (${esc(props.Verification || 'Unverified')}${conf})</div>` +
      `<div style="color:#94a3b8;font-size:10px;">${esc(props['Reported (MYT)'] || '')} (${esc(props['Report age'] || '')}) · ${esc(props.Source || '')}</div>` +
      (props.Headline ? `<div style="margin-top:4px;color:#e2e8f0;">${esc(props.Headline)}</div>` : '') +
      (link ? `<div style="margin-top:4px;"><a href="${esc(link)}" target="_blank" rel="noopener noreferrer">View photo or post ↗</a></div>` : '');
    el.hidden = false;
    el.querySelector('.hp-close')?.addEventListener('click', () => { el.hidden = true; });
    const sx = (canvasRect?.left || 0) + pointPx.x;
    const sy = (canvasRect?.top || 0) + pointPx.y;
    const w = el.offsetWidth || 260;
    const h = el.offsetHeight || 130;
    el.style.left = `${Math.round(Math.max(10, Math.min(window.innerWidth - w - 10, sx + 14)))}px`;
    el.style.top = `${Math.round(Math.max(10, Math.min(window.innerHeight - h - 10, sy - h - 14)))}px`;
  }

  async function showHermesPotholesOnMap(spec) {
    const map = window.__selangorDashboardViz?.getMap?.();
    if (!map) {
      status.textContent = 'The map is still loading. Try Visualize on map again shortly.';
      return;
    }
    window.__selangorDashboardViz?.clear?.();
    clearHermesPotholesOverlay();
    const qs = new URLSearchParams();
    if (spec.includeHistorical) qs.set('historical', '1');
    if (spec.district && spec.district !== 'ALL') qs.set('district', spec.district);
    status.textContent = 'Loading pothole locations onto the map…';
    try {
      const res = await fetch(`/full/potholes.geojson?${qs.toString()}`, { cache: 'no-store' });
      const fc = await res.json();
      const rawFeats = Array.isArray(fc?.features) ? fc.features : [];
      if (!rawFeats.length) {
        status.textContent = 'No saved pothole locations matched that filter.';
        if (clearViz) clearViz.hidden = true;
        return;
      }
      // Slightly fan out stacked pins sharing identical coordinates so every report is individually visible & clickable.
      const seenCoord = new Map();
      const features = rawFeats.map((feat) => {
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
      const data = { type: 'FeatureCollection', features };
      map.addSource(HP_SRC_ID, { type: 'geojson', data });
      map.addLayer({
        id: HP_HALO_ID,
        type: 'circle',
        source: HP_SRC_ID,
        paint: {
          'circle-radius': ['case', ['==', ['get', 'is_historical'], true], 14, 15],
          'circle-color': ['coalesce', ['get', 'marker-color'], '#f97316'],
          'circle-opacity': ['case', ['==', ['get', 'is_historical'], true], 0.26, 0.30],
          'circle-blur': 0.55,
        },
      });
      map.addLayer({
        id: HP_DOT_ID,
        type: 'circle',
        source: HP_SRC_ID,
        paint: {
          'circle-radius': ['case', ['==', ['get', 'is_historical'], true], 7, 8],
          'circle-color': ['coalesce', ['get', 'marker-color'], '#f97316'],
          'circle-stroke-color': ['case', ['==', ['get', 'is_historical'], true], '#f3e8ff', '#ffffff'],
          'circle-stroke-width': 2.2,
        },
      });
      if (hpClickBoundMap !== map) {
        hpClickBoundMap = map;
        map.on('click', HP_DOT_ID, (ev) => {
          const f = ev.features?.[0];
          if (!f) return;
          showHpPopup(f.properties || {}, ev.point, map.getCanvas?.()?.getBoundingClientRect?.());
        });
        map.on('mouseenter', HP_DOT_ID, () => { try { map.getCanvas().style.cursor = 'pointer'; } catch {} });
        map.on('mouseleave', HP_DOT_ID, () => { try { map.getCanvas().style.cursor = ''; } catch {} });
      }
      // Fit map smoothly around all plotted potholes.
      let minLon = Infinity, minLat = Infinity, maxLon = -Infinity, maxLat = -Infinity;
      for (const f of features) {
        const [lo, la] = f.geometry.coordinates;
        if (lo < minLon) minLon = lo;
        if (lo > maxLon) maxLon = lo;
        if (la < minLat) minLat = la;
        if (la > maxLat) maxLat = la;
      }
      if (features.length === 1) {
        map.easeTo?.({ center: [minLon, minLat], zoom: 13.5, duration: 750 });
      } else {
        map.fitBounds?.([[minLon, minLat], [maxLon, maxLat]], { padding: 72, maxZoom: 13.2, duration: 750 });
      }
      const histCount = features.filter((f) => f.properties?.is_historical).length;
      const recentCount = features.length - histCount;
      status.textContent = spec.includeHistorical
        ? `Showing all ${features.length} saved potholes (${recentCount} recent orange/red · ${histCount} historical >14d purple). Click any pin for details.`
        : `Showing ${features.length} recent potholes (≤14d). Click any pin for details.`;
      if (clearViz) clearViz.hidden = false;
      if (matchMedia('(max-width: 899px)').matches) showChat(false);
    } catch {
      status.textContent = 'Could not load pothole locations onto the map.';
    }
  }

  function runMapViz(spec) {
    if (spec?.type === 'potholes') {
      void showHermesPotholesOnMap(spec);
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
})();
