(() => {
  if (document.getElementById('selangor-pothole-ui')) return;

  const style = document.createElement('style');
  style.id = 'selangor-pothole-style';
  style.textContent = `
    #selangor-pothole-ui {
      position: fixed;
      z-index: 999;
      inset: auto max(9.2rem, calc(env(safe-area-inset-right) + 8.2rem)) max(3.25rem, env(safe-area-inset-bottom)) auto;
      color: #e5edf5;
      font: 13px/1.45 system-ui, sans-serif;
    }
    #selangor-pothole-ui button {
      border: 1px solid #8a6532;
      border-radius: .45rem;
      background: #332512;
      color: #fff3d6;
      padding: .36rem .68rem;
      cursor: pointer;
      font: inherit;
    }
    #selangor-pothole-ui button:hover:not(:disabled) { background: #473318; }
    #selangor-pothole-ui button:disabled { opacity: .55; cursor: default; }
    #selangor-pothole-backdrop {
      position: fixed;
      inset: 0;
      z-index: 1200;
      background: rgba(6, 12, 20, .62);
      display: flex;
      align-items: center;
      justify-content: center;
      padding: 1rem;
    }
    #selangor-pothole-backdrop[hidden],
    #selangor-pothole-pick-banner[hidden] { display: none !important; }
    #selangor-pothole-modal {
      width: min(25rem, 100%);
      max-height: calc(100dvh - 2rem);
      overflow: auto;
      background: #142230;
      color: #e5edf5;
      border: 1px solid #4d6780;
      border-radius: .7rem;
      box-shadow: 0 .6rem 2rem rgba(0, 0, 0, .6);
      font: 13px/1.45 system-ui, sans-serif;
    }
    #selangor-pothole-modal header {
      display: flex;
      align-items: center;
      justify-content: space-between;
      padding: .7rem .85rem;
      border-bottom: 1px solid #324757;
    }
    #selangor-pothole-modal h2 { margin: 0; font-size: 1rem; }
    #selangor-pothole-modal form { display: grid; gap: .6rem; padding: .85rem; }
    #selangor-pothole-modal label { display: grid; gap: .25rem; font-size: 12px; color: #c7d7e6; }
    #selangor-pothole-modal input[type="text"],
    #selangor-pothole-modal textarea {
      width: 100%;
      box-sizing: border-box;
      border: 1px solid #496074;
      border-radius: .35rem;
      background: #0e1b28;
      color: #eff6fd;
      padding: .38rem .5rem;
      font: inherit;
    }
    #selangor-pothole-modal .pothole-row { display: flex; gap: .45rem; flex-wrap: wrap; align-items: center; }
    #selangor-pothole-modal button {
      border: 1px solid #496074;
      border-radius: .4rem;
      background: #23384a;
      color: #eef6ff;
      padding: .35rem .65rem;
      cursor: pointer;
      font: inherit;
    }
    #selangor-pothole-modal button[type="submit"] {
      background: #92400e;
      border-color: #f59e0b;
      color: #fffbeb;
      font-weight: 600;
    }
    #selangor-pothole-modal button:hover:not(:disabled) { filter: brightness(1.12); }
    #selangor-pothole-modal button:disabled { opacity: .55; cursor: wait; }
    #selangor-pothole-preview {
      width: 100%;
      max-height: 11rem;
      object-fit: cover;
      border-radius: .45rem;
      border: 1px solid #3c5268;
    }
    #selangor-pothole-coords { font-size: 11.5px; color: #9bd8ff; }
    #selangor-pothole-status { margin: 0; font-size: 12px; color: #ffd68a; min-height: 1.2rem; }
    #selangor-pothole-pick-banner {
      position: fixed;
      top: 3.6rem;
      left: 50%;
      transform: translateX(-50%);
      z-index: 1250;
      display: flex;
      align-items: center;
      gap: .65rem;
      padding: .45rem .8rem;
      border-radius: 999px;
      background: rgba(20, 34, 48, .95);
      border: 1.5px solid #f59e0b;
      color: #fff3d6;
      font: 600 12.5px/1.3 system-ui, sans-serif;
      box-shadow: 0 4px 16px rgba(0, 0, 0, .55);
    }
    #selangor-pothole-pick-banner button {
      border: 1px solid #6b88a3;
      border-radius: 999px;
      background: #23384a;
      color: #eff6fd;
      padding: .2rem .55rem;
      cursor: pointer;
      font: inherit;
    }
    @media (min-width: 900px) {
      #selangor-pothole-ui { font-size: 12px; }
    }
  `;
  (document.head || document.documentElement).appendChild(style);

  const root = document.createElement('div');
  root.id = 'selangor-pothole-ui';
  const openBtn = document.createElement('button');
  openBtn.type = 'button';
  openBtn.textContent = 'Report Pothole';
  root.append(openBtn);
  document.body.append(root);

  const pickBanner = document.createElement('div');
  pickBanner.id = 'selangor-pothole-pick-banner';
  pickBanner.hidden = true;
  pickBanner.innerHTML = '<span>Click the pothole location on the Selangor map</span><button type="button" data-cancel-pick>Cancel</button>';
  document.body.append(pickBanner);

  const backdrop = document.createElement('div');
  backdrop.id = 'selangor-pothole-backdrop';
  backdrop.hidden = true;
  backdrop.innerHTML = `
    <div id="selangor-pothole-modal" role="dialog" aria-modal="true" aria-labelledby="selangor-pothole-title">
      <header>
        <h2 id="selangor-pothole-title">Report a Pothole (Selangor)</h2>
        <button type="button" data-close>Close</button>
      </header>
      <form>
        <label>
          Photo (JPEG / PNG / WebP)
          <input type="file" accept="image/jpeg,image/png,image/webp" capture="environment" required data-photo>
        </label>
        <img id="selangor-pothole-preview" alt="Selected pothole preview" hidden>
        <div class="pothole-row">
          <button type="button" data-gps>Use my GPS</button>
          <button type="button" data-pick-map>Pick on map</button>
          <span id="selangor-pothole-coords">No location selected yet</span>
        </div>
        <label>
          Road / Landmark name (optional)
          <input type="text" maxlength="100" placeholder="e.g. Jalan Meru near traffic light" data-road>
        </label>
        <label>
          Short note (optional)
          <textarea rows="2" maxlength="240" placeholder="e.g. Deep hole in left lane" data-note></textarea>
        </label>
        <p id="selangor-pothole-status" role="status"></p>
        <div class="pothole-row" style="justify-content: flex-end;">
          <button type="button" data-close>Cancel</button>
          <button type="submit" data-submit>Verify & Submit</button>
        </div>
      </form>
    </div>
  `;
  document.body.append(backdrop);

  const form = backdrop.querySelector('form');
  const photoInput = backdrop.querySelector('[data-photo]');
  const preview = backdrop.querySelector('#selangor-pothole-preview');
  const gpsBtn = backdrop.querySelector('[data-gps]');
  const pickMapBtn = backdrop.querySelector('[data-pick-map]');
  const coordsEl = backdrop.querySelector('#selangor-pothole-coords');
  const roadInput = backdrop.querySelector('[data-road]');
  const noteInput = backdrop.querySelector('[data-note]');
  const statusEl = backdrop.querySelector('#selangor-pothole-status');
  const submitBtn = backdrop.querySelector('[data-submit]');
  const cancelPickBtn = pickBanner.querySelector('[data-cancel-pick]');

  let selectedCoords = null;
  let encodedPhoto = '';
  let cancelPicker = null;

  function setCoords(lon, lat) {
    selectedCoords = [Number(lon), Number(lat)];
    coordsEl.textContent = `Pinned: ${selectedCoords[1].toFixed(5)}, ${selectedCoords[0].toFixed(5)}`;
  }

  function closeModal() {
    backdrop.hidden = true;
  }

  function openModal() {
    backdrop.hidden = false;
    statusEl.textContent = '';
  }

  // Compress large camera photos client-side to crisp JPEG <= 1400px so uploads stay fast over mobile data.
  async function compressImage(file) {
    if (file.size <= 900 * 1024 && ['image/jpeg', 'image/png', 'image/webp'].includes(file.type)) {
      return new Promise((resolve, reject) => {
        const reader = new FileReader();
        reader.onload = () => resolve(String(reader.result || ''));
        reader.onerror = () => reject(new Error('Could not read photo.'));
        reader.readAsDataURL(file);
      });
    }
    const url = URL.createObjectURL(file);
    try {
      const img = await new Promise((resolve, reject) => {
        const node = new Image();
        node.onload = () => resolve(node);
        node.onerror = () => reject(new Error('Could not decode photo.'));
        node.src = url;
      });
      const maxDim = 1400;
      const scale = Math.min(1, maxDim / Math.max(img.width, img.height));
      const canvas = document.createElement('canvas');
      canvas.width = Math.max(1, Math.round(img.width * scale));
      canvas.height = Math.max(1, Math.round(img.height * scale));
      const ctx = canvas.getContext('2d');
      ctx.drawImage(img, 0, 0, canvas.width, canvas.height);
      return canvas.toDataURL('image/jpeg', 0.84);
    } finally {
      URL.revokeObjectURL(url);
    }
  }

  openBtn.addEventListener('click', openModal);
  backdrop.querySelectorAll('[data-close]').forEach((btn) => btn.addEventListener('click', closeModal));
  backdrop.addEventListener('click', (event) => {
    if (event.target === backdrop) closeModal();
  });

  photoInput.addEventListener('change', async () => {
    const file = photoInput.files?.[0];
    encodedPhoto = '';
    if (!file) {
      preview.hidden = true;
      return;
    }
    statusEl.textContent = 'Preparing photo…';
    try {
      encodedPhoto = await compressImage(file);
      preview.src = encodedPhoto;
      preview.hidden = false;
      statusEl.textContent = '';
    } catch (error) {
      preview.hidden = true;
      statusEl.textContent = error.message || 'Could not read image.';
    }
  });

  gpsBtn.addEventListener('click', () => {
    if (!navigator.geolocation) {
      statusEl.textContent = 'GPS is unavailable in this browser. Use "Pick on map" instead.';
      return;
    }
    statusEl.textContent = 'Getting your GPS location…';
    navigator.geolocation.getCurrentPosition(
      (pos) => {
        setCoords(pos.coords.longitude, pos.coords.latitude);
        statusEl.textContent = 'GPS location captured.';
      },
      () => {
        statusEl.textContent = 'Could not read GPS. Try "Pick on map" instead.';
      },
      { enableHighAccuracy: true, timeout: 10000 },
    );
  });

  pickMapBtn.addEventListener('click', () => {
    const bridge = window.__selangorDashboardViz;
    if (!bridge?.pickPoint) {
      statusEl.textContent = 'Map picker is still loading. Try again in a moment.';
      return;
    }
    closeModal();
    pickBanner.hidden = false;
    cancelPicker = bridge.pickPoint((lon, lat) => {
      pickBanner.hidden = true;
      cancelPicker = null;
      setCoords(lon, lat);
      openModal();
      statusEl.textContent = 'Map location selected.';
    });
  });

  cancelPickBtn.addEventListener('click', () => {
    cancelPicker?.();
    cancelPicker = null;
    pickBanner.hidden = true;
    openModal();
  });

  form.addEventListener('submit', async (event) => {
    event.preventDefault();
    if (!encodedPhoto) {
      statusEl.textContent = 'Please attach a photo of the pothole first.';
      return;
    }
    if (!selectedCoords) {
      statusEl.textContent = 'Please select the location using "Use my GPS" or "Pick on map".';
      return;
    }
    submitBtn.disabled = true;
    statusEl.textContent = 'Verifying photo and saving report…';
    try {
      const response = await fetch('/full/potholes/report', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          lon: selectedCoords[0],
          lat: selectedCoords[1],
          road_name: roadInput.value.trim(),
          note: noteInput.value.trim(),
          photo_base64: encodedPhoto,
        }),
      });
      const result = await response.json();
      if (!response.ok) {
        statusEl.textContent = result.error || 'Could not save pothole report.';
        return;
      }
      const rep = result.report;
      const conf = rep.ai_confidence != null ? ` (${rep.ai_confidence}%)` : '';
      statusEl.textContent = `Saved: ${rep.verification_status} · ${rep.severity}${conf}. Updating map…`;
      await window.__selangorDashboardViz?.refreshPotholes?.(selectedCoords[0], selectedCoords[1]);
      form.reset();
      preview.hidden = true;
      encodedPhoto = '';
      selectedCoords = null;
      coordsEl.textContent = 'No location selected yet';
      setTimeout(closeModal, 1400);
    } catch {
      statusEl.textContent = 'Could not reach the dashboard server. Try again shortly.';
    } finally {
      submitBtn.disabled = false;
    }
  });
})();
