// Bottom-center Flood Outlook time-horizon bar (Now / +1h / +3h / +6h) for the Flood Risk Forecast layer.
(() => {
  if (document.getElementById('selangor-flood-outlook-bar')) return;

  const style = document.createElement('style');
  style.id = 'selangor-flood-outlook-style';
  style.textContent = `
    #selangor-flood-outlook-bar {
      position: fixed;
      left: 50%;
      bottom: 14px;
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
    #selangor-flood-outlook-bar[hidden] { display: none !important; }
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
    #selangor-flood-outlook-bar button:disabled {
      opacity: 0.65;
      cursor: wait;
    }
    #selangor-flood-outlook-bar .outlook-note {
      color: #93abc2;
      font-size: 11px;
      margin-left: 4px;
    }
    @media (max-width: 720px) {
      #selangor-flood-outlook-bar { bottom: 56px; padding: 5px 8px; gap: 4px; font-size: 11px; }
      #selangor-flood-outlook-bar .outlook-note { display: none; }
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
  const buttons = new Map();

  function renderActive(horizon) {
    activeHorizon = Number(horizon);
    for (const [val, btn] of buttons.entries()) {
      btn.setAttribute('aria-pressed', String(val === activeHorizon));
    }
  }

  for (const h of horizons) {
    const btn = document.createElement('button');
    btn.type = 'button';
    btn.textContent = h.text;
    btn.setAttribute('aria-pressed', String(h.value === activeHorizon));
    btn.addEventListener('click', async () => {
      const bridge = window.__selangorDashboardViz;
      if (!bridge?.setFloodForecast) return;
      renderActive(h.value);
      for (const b of buttons.values()) b.disabled = true;
      note.textContent = '· Updating…';
      try {
        await bridge.setFloodForecast(true, h.value);
        note.textContent = '· Experimental estimate';
      } catch {
        note.textContent = '· Refresh failed';
      } finally {
        for (const b of buttons.values()) b.disabled = false;
      }
    });
    buttons.set(h.value, btn);
    bar.append(btn);
  }

  const note = document.createElement('span');
  note.className = 'outlook-note';
  note.textContent = '· Experimental estimate';
  bar.append(note);

  (document.body || document.documentElement).appendChild(bar);

  function syncState(detail) {
    if (detail && typeof detail.visible === 'boolean') {
      bar.hidden = !detail.visible;
      if (Number.isFinite(detail.horizon)) renderActive(detail.horizon);
      return;
    }
    const bridge = window.__selangorDashboardViz;
    if (bridge?.getFloodForecastState) {
      const st = bridge.getFloodForecastState();
      bar.hidden = !st.visible;
      if (Number.isFinite(st.horizon)) renderActive(st.horizon);
    }
  }

  window.addEventListener('selangor:flood-forecast-state', (ev) => syncState(ev.detail));
  setInterval(() => syncState(), 1200);
})();
