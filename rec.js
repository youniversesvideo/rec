/* REC web — grabador de pantalla en el navegador
   Captura con getDisplayMedia, graba con MediaRecorder y guarda en la carpeta
   elegida (File System Access) o como descarga. Todo ocurre en el equipo. */
'use strict';
{
  const $ = s => document.querySelector(s);

  // ---------------------------------------------------------------- ajustes
  const QUALITY = { 'Máxima': 16, 'Alta': 8, 'Media': 4, 'Ligera': 2 }; // Mbps a 1080p30
  const RES = { 'Original': 0, '1440p': 1440, '1080p': 1080, '720p': 720, '480p': 480 };
  const DEF = { mode: 'screen', sys: true, mic: false, micId: '', quality: 'Alta', fps: 30,
    res: 'Original', fmt: 'auto', countdown: 3, cursor: true, pip: true, shotFmt: 'png',
    shotDelay: 3, autoDl: true };
  const HINTS = {
    screen: 'El navegador te dejará elegir qué pantalla grabar.',
    window: 'Elige la ventana en el diálogo. El sonido de una sola ventana no se puede grabar: usa Pantalla o Pestaña.',
    tab: 'Graba una pestaña del navegador, con su sonido.',
    area: 'Eliges una pantalla y luego recortas la zona con el ratón.'
  };
  const SURFACE = { screen: 'monitor', window: 'window', tab: 'browser', area: 'monitor' };

  let cfg = load();
  function load() {
    try { return { ...DEF, ...JSON.parse(localStorage.getItem('rec.cfg') || '{}') }; }
    catch (e) { return { ...DEF }; }
  }
  function save() { try { localStorage.setItem('rec.cfg', JSON.stringify(cfg)); } catch (e) {} }

  const supported = !!(navigator.mediaDevices && navigator.mediaDevices.getDisplayMedia && window.MediaRecorder);
  const canDir = 'showDirectoryPicker' in window;
  const canPip = 'documentPictureInPicture' in window;

  // ---------------------------------------------------------------- formatos
  // AAC primero: es el audio que reproduce cualquier programa de Windows
  const MP4 = ['video/mp4;codecs=avc1.640028,mp4a.40.2', 'video/mp4;codecs=avc1.42E01E,mp4a.40.2',
    'video/mp4;codecs=avc1,mp4a.40.2', 'video/mp4;codecs=avc1,opus', 'video/mp4;codecs=avc1', 'video/mp4'];
  const WEBM = ['video/webm;codecs=vp9,opus', 'video/webm;codecs=vp8,opus', 'video/webm'];
  const sup = t => { try { return MediaRecorder.isTypeSupported(t); } catch (e) { return false; } };
  const hasMp4 = () => window.MediaRecorder && MP4.some(sup);
  function pickMime() {
    const order = cfg.fmt === 'webm' ? [...WEBM, ...MP4] : [...MP4, ...WEBM];
    return order.find(sup) || '';
  }
  const extOf = mime => (mime.includes('mp4') ? 'mp4' : 'webm');

  // ---------------------------------------------------------------- utilidades
  const pad = n => String(n).padStart(2, '0');
  function stamp() {
    const d = new Date();
    return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}_${pad(d.getHours())}-${pad(d.getMinutes())}-${pad(d.getSeconds())}`;
  }
  function fmtTime(ms) {
    const s = Math.floor(ms / 1000), h = Math.floor(s / 3600), m = Math.floor((s % 3600) / 60);
    return h ? `${h}:${pad(m)}:${pad(s % 60)}` : `${pad(m)}:${pad(s % 60)}`;
  }
  const fmtSize = b => (b > 1048576 ? (b / 1048576).toFixed(1) + ' MB' : Math.max(1, Math.round(b / 1024)) + ' KB');
  const even = n => Math.max(2, Math.floor(n / 2) * 2);
  const sleep = ms => new Promise(r => setTimeout(r, ms));
  const stopAll = stream => stream && stream.getTracks().forEach(t => t.stop());

  function setStatus(text, kind) {
    const s = $('#status');
    s.textContent = text;
    s.className = kind || '';
  }

  // ---------------------------------------------------------------- carpeta
  const idb = {
    open() {
      return new Promise((res, rej) => {
        const r = indexedDB.open('rec', 1);
        r.onupgradeneeded = () => r.result.createObjectStore('kv');
        r.onsuccess = () => res(r.result);
        r.onerror = () => rej(r.error);
      });
    },
    async get(k) {
      const db = await this.open();
      return new Promise(res => {
        const q = db.transaction('kv').objectStore('kv').get(k);
        q.onsuccess = () => res(q.result);
        q.onerror = () => res(undefined);
      });
    },
    async set(k, v) {
      const db = await this.open();
      return new Promise(res => {
        const q = db.transaction('kv', 'readwrite').objectStore('kv').put(v, k);
        q.onsuccess = () => res();
        q.onerror = () => res();
      });
    }
  };
  let dir = null, dirOK = false;

  async function initDir() {
    if (!canDir) {
      $('#browse').disabled = true;
      $('#browse').title = 'Elegir carpeta solo funciona en Chrome y Edge';
      renderFolder();
      return;
    }
    try { dir = await idb.get('dir'); } catch (e) { dir = null; }
    if (dir) {
      try { dirOK = (await dir.queryPermission({ mode: 'readwrite' })) === 'granted'; } catch (e) { dirOK = false; }
    }
    renderFolder();
  }
  function renderFolder() {
    $('#folder').value = dir ? dir.name : 'Descargas del navegador';
    $('#reauth').hidden = !(dir && !dirOK);
  }
  async function browse() {
    try {
      dir = await window.showDirectoryPicker({ id: 'rec', mode: 'readwrite', startIn: 'videos' });
      dirOK = true;
      await idb.set('dir', dir);
      renderFolder();
      setStatus(`Se guardará en «${dir.name}».`, 'ok');
    } catch (e) {
      if (e.name !== 'AbortError') setStatus('No se pudo usar esa carpeta: ' + e.message, 'err');
    }
  }
  async function reauth() {
    if (!dir) return;
    try { dirOK = (await dir.requestPermission({ mode: 'readwrite' })) === 'granted'; } catch (e) { dirOK = false; }
    renderFolder();
  }
  function download(blob, name) {
    const a = document.createElement('a');
    a.href = URL.createObjectURL(blob);
    a.download = name;
    document.body.append(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(a.href), 60000);
  }
  async function saveBlob(blob, name) {
    if (dir && dirOK) {
      try {
        const fh = await dir.getFileHandle(name, { create: true });
        const w = await fh.createWritable();
        await w.write(blob);
        await w.close();
        return 'folder';
      } catch (e) { console.warn(e); }
    }
    if (cfg.autoDl) { download(blob, name); return 'download'; }
    return 'list';
  }
  const WHERE = { folder: () => `en «${dir && dir.name}»`, download: () => 'en Descargas', list: () => 'en la lista' };

  // ---------------------------------------------------------------- captura
  async function getScreen(withAudio) {
    const video = {
      frameRate: { ideal: +cfg.fps, max: +cfg.fps },
      displaySurface: SURFACE[cfg.mode],
      cursor: cfg.cursor ? 'always' : 'never'
    };
    const audio = withAudio
      ? { echoCancellation: false, noiseSuppression: false, autoGainControl: false, suppressLocalAudioPlayback: false }
      : false;
    const opts = { video, audio, systemAudio: withAudio ? 'include' : 'exclude', selfBrowserSurface: 'exclude',
      surfaceSwitching: 'include', monitorTypeSurfaces: 'include', preferCurrentTab: false };
    try {
      return await navigator.mediaDevices.getDisplayMedia(opts);
    } catch (e) {
      if (e.name === 'TypeError' || e.name === 'OverconstrainedError') {
        return navigator.mediaDevices.getDisplayMedia({ video: true, audio: !!withAudio });
      }
      throw e;
    }
  }

  async function downscale(track) {
    const target = RES[cfg.res];
    const s = track.getSettings();
    if (!target || !s.height || s.height <= target) return;
    try {
      await track.applyConstraints({ width: even(s.width * target / s.height), height: target,
        frameRate: { ideal: +cfg.fps, max: +cfg.fps } });
    } catch (e) { /* el navegador grabará a tamaño original */ }
  }

  // Recorta (y si hace falta reduce) la imagen. Usa el procesado de fotogramas
  // de Chrome/Edge, que no se frena en segundo plano; si no existe, un canvas.
  function cropTrack(track, rect) {
    const target = RES[cfg.res];
    let ow = rect.w, oh = rect.h;
    if (target && oh > target) { ow = ow * target / oh; oh = target; }
    ow = even(ow); oh = even(oh);
    const { x, y, w, h } = rect;
    if ('MediaStreamTrackProcessor' in window && 'MediaStreamTrackGenerator' in window && 'OffscreenCanvas' in window) {
      const proc = new MediaStreamTrackProcessor({ track });
      const gen = new MediaStreamTrackGenerator({ kind: 'video' });
      const oc = new OffscreenCanvas(ow, oh);
      const ctx = oc.getContext('2d');
      proc.readable.pipeThrough(new TransformStream({
        transform(frame, ctl) {
          try {
            ctx.drawImage(frame, x, y, w, h, 0, 0, ow, oh);
            ctl.enqueue(new VideoFrame(oc, { timestamp: frame.timestamp }));
          } finally { frame.close(); }
        }
      })).pipeTo(gen.writable).catch(() => {});
      return { track: gen, width: ow, height: oh, stop() { try { gen.stop(); } catch (e) {} } };
    }
    const v = document.createElement('video');
    v.muted = true; v.playsInline = true;
    v.srcObject = new MediaStream([track]);
    v.play().catch(() => {});
    const c = document.createElement('canvas');
    c.width = ow; c.height = oh;
    const ctx = c.getContext('2d');
    const iv = setInterval(() => { if (v.readyState >= 2) ctx.drawImage(v, x, y, w, h, 0, 0, ow, oh); }, 1000 / cfg.fps);
    const out = c.captureStream(+cfg.fps).getVideoTracks()[0];
    return { track: out, width: ow, height: oh, stop() { clearInterval(iv); out.stop(); v.srcObject = null; } };
  }

  // Sonido del sistema + micrófono, mezclados si hay los dos
  async function buildAudio(display) {
    const notes = [];
    const sysT = display.getAudioTracks()[0];
    if (cfg.sys && !sysT) notes.push('sin sonido del sistema (marca «Compartir audio» al elegir)');
    let micStream = null;
    if (cfg.mic) {
      try {
        micStream = await navigator.mediaDevices.getUserMedia({
          audio: cfg.micId ? { deviceId: { exact: cfg.micId } } : true
        });
        fillMics();
      } catch (e) {
        notes.push('sin micrófono (permiso denegado)');
      }
    }
    const srcs = [sysT, micStream && micStream.getAudioTracks()[0]].filter(Boolean);
    const stopMic = () => stopAll(micStream);
    if (srcs.length === 0) return { track: null, notes, stop: stopMic };
    if (srcs.length === 1) return { track: srcs[0], notes, stop: stopMic };
    const ac = new AudioContext();
    const dest = ac.createMediaStreamDestination();
    srcs.forEach(t => ac.createMediaStreamSource(new MediaStream([t])).connect(dest));
    return { track: dest.stream.getAudioTracks()[0], notes, stop() { stopMic(); ac.close().catch(() => {}); } };
  }

  async function fillMics() {
    try {
      const devs = (await navigator.mediaDevices.enumerateDevices()).filter(d => d.kind === 'audioinput' && d.deviceId !== 'default' && d.deviceId !== 'communications');
      const sel = $('#micSel');
      sel.innerHTML = '';
      sel.append(new Option('Micrófono predeterminado', ''));
      devs.forEach((d, i) => sel.append(new Option(d.label || `Micrófono ${i + 1}`, d.deviceId)));
      sel.value = devs.some(d => d.deviceId === cfg.micId) ? cfg.micId : '';
    } catch (e) {}
  }

  // ---------------------------------------------------------------- área
  function selectArea(display, okLabel) {
    return new Promise(resolve => {
      const ov = $('#area'), stage = $('#stage'), v = $('#areaVideo'), sel = $('#sel'), ok = $('#areaOk');
      ok.textContent = okLabel;
      ok.disabled = true;
      sel.hidden = true;
      v.srcObject = display;
      v.play().catch(() => {});
      ov.hidden = false;
      let rect = null, start = null;

      const fit = () => {
        const vw = v.videoWidth || 1920, vh = v.videoHeight || 1080;
        const maxW = window.innerWidth * 0.92, maxH = window.innerHeight * 0.72;
        const k = Math.min(maxW / vw, maxH / vh);
        stage.style.width = Math.round(vw * k) + 'px';
        stage.style.height = Math.round(vh * k) + 'px';
      };
      v.onloadedmetadata = fit;
      v.onresize = fit;
      fit();
      window.addEventListener('resize', fit);

      const pt = e => {
        const r = stage.getBoundingClientRect();
        return { x: Math.min(Math.max(e.clientX - r.left, 0), r.width), y: Math.min(Math.max(e.clientY - r.top, 0), r.height) };
      };
      const draw = (a, b) => {
        const x = Math.min(a.x, b.x), y = Math.min(a.y, b.y), w = Math.abs(a.x - b.x), h = Math.abs(a.y - b.y);
        Object.assign(sel.style, { left: x + 'px', top: y + 'px', width: w + 'px', height: h + 'px' });
        sel.hidden = false;
        const k = (v.videoWidth || 1) / stage.clientWidth;
        rect = { x: even(x * k), y: even(y * k), w: even(w * k), h: even(h * k) };
        $('#selSize').textContent = `${rect.w} × ${rect.h}`;
        ok.disabled = w < 8 || h < 8;
      };
      const down = e => { start = pt(e); stage.setPointerCapture(e.pointerId); };
      const move = e => { if (start) draw(start, pt(e)); };
      const up = e => { if (start) { draw(start, pt(e)); start = null; } };
      const key = e => { if (e.key === 'Escape') done(null); if (e.key === 'Enter' && !ok.disabled) done(rect); };
      stage.addEventListener('pointerdown', down);
      stage.addEventListener('pointermove', move);
      stage.addEventListener('pointerup', up);
      document.addEventListener('keydown', key);
      const onOk = () => done(rect), onFull = () => done('full'), onCancel = () => done(null);
      ok.addEventListener('click', onOk);
      $('#areaFull').addEventListener('click', onFull);
      $('#areaCancel').addEventListener('click', onCancel);
      const ended = () => done(null);
      display.getVideoTracks()[0].addEventListener('ended', ended);

      function done(val) {
        stage.removeEventListener('pointerdown', down);
        stage.removeEventListener('pointermove', move);
        stage.removeEventListener('pointerup', up);
        document.removeEventListener('keydown', key);
        ok.removeEventListener('click', onOk);
        $('#areaFull').removeEventListener('click', onFull);
        $('#areaCancel').removeEventListener('click', onCancel);
        window.removeEventListener('resize', fit);
        display.getVideoTracks()[0].removeEventListener('ended', ended);
        ov.hidden = true;
        v.srcObject = null;
        resolve(val);
      }
    });
  }

  // ---------------------------------------------------------------- cuenta atrás
  function countdown(n, label) {
    return new Promise(resolve => {
      if (n <= 0) return resolve(true);
      const ov = $('#count'), num = $('#countN');
      const title = document.title;
      let left = n, iv;
      const show = () => { num.textContent = left; document.title = `${left}… ${label}`; pipCount(left); };
      const key = e => { if (e.key === 'Escape') end(false); };
      function end(ok) {
        clearInterval(iv);
        document.removeEventListener('keydown', key);
        ov.hidden = true;
        document.title = title;
        resolve(ok);
      }
      ov.hidden = false;
      show();
      document.addEventListener('keydown', key);
      iv = setInterval(() => { left--; if (left <= 0) end(true); else show(); }, 1000);
    });
  }

  // ---------------------------------------------------------------- grabación
  let R = null, busy = false, tickIv = null;
  const BASE_TITLE = document.title;

  function bitrate(w, h) {
    const base = QUALITY[cfg.quality] * 1e6;
    return Math.round(Math.min(40e6, Math.max(5e5, base * (w * h * cfg.fps) / (1920 * 1080 * 30))));
  }
  function elapsed(r) {
    const now = r.pauseAt || performance.now();
    return now - r.t0 - r.pausedMs;
  }

  async function startRecord() {
    if (R || busy || !supported) return;
    busy = true;
    setButtons();
    setStatus('Elige qué quieres grabar en el diálogo del navegador…');
    let display;
    try {
      display = await getScreen(cfg.sys);
    } catch (e) {
      busy = false; setButtons();
      return setStatus(e.name === 'NotAllowedError' ? 'Cancelado.' : 'No se pudo capturar: ' + e.message, e.name === 'NotAllowedError' ? '' : 'err');
    }
    const vtrack = display.getVideoTracks()[0];
    let crop = null;
    if (cfg.mode === 'area') {
      const rect = await selectArea(display, 'Grabar esta zona');
      if (rect === null) { stopAll(display); busy = false; setButtons(); return setStatus('Cancelado.'); }
      if (rect !== 'full') crop = cropTrack(vtrack, rect);
    }
    if (!crop) await downscale(vtrack);
    const audio = await buildAudio(display);
    const tracks = [crop ? crop.track : vtrack];
    if (audio.track) tracks.push(audio.track);
    const stream = new MediaStream(tracks);

    const cleanup = () => { stopAll(display); if (crop) crop.stop(); audio.stop(); };
    if (!(await countdown(+cfg.countdown, 'REC'))) {
      cleanup(); busy = false; setButtons();
      return setStatus('Grabación cancelada.');
    }
    if (vtrack.readyState === 'ended') { cleanup(); busy = false; setButtons(); return setStatus('Se dejó de compartir.'); }

    const s = vtrack.getSettings();
    const w = crop ? crop.width : (s.width || 1920), h = crop ? crop.height : (s.height || 1080);
    const mime = pickMime();
    let rec;
    try {
      rec = new MediaRecorder(stream, { mimeType: mime || undefined, videoBitsPerSecond: bitrate(w, h), audioBitsPerSecond: 192000 });
    } catch (e) {
      try { rec = new MediaRecorder(stream); } catch (e2) {
        cleanup(); busy = false; setButtons();
        return setStatus('El navegador no puede grabar este vídeo: ' + e2.message, 'err');
      }
    }
    const realMime = rec.mimeType || mime || 'video/webm';
    const ext = extOf(realMime);
    const name = `REC_${stamp()}.${ext}`;

    // Si hay carpeta, se escribe mientras se graba (no ocupa memoria)
    let fh = null, writer = null;
    if (dir && dirOK) {
      try { fh = await dir.getFileHandle(name, { create: true }); writer = await fh.createWritable(); }
      catch (e) { fh = null; writer = null; }
    }

    R = { display, crop, audio, stream, rec, name, ext, mime: realMime, chunks: [], fh, writer,
      chain: Promise.resolve(), writeErr: null, t0: performance.now(), pausedMs: 0, pauseAt: 0, w, h };
    const r = R;
    rec.ondataavailable = e => {
      if (!e.data || !e.data.size) return;
      if (r.writer && !r.writeErr) {
        r.chain = r.chain.then(() => r.writer.write(e.data)).catch(err => { r.writeErr = err; });
      } else {
        r.chunks.push(e.data);
      }
    };
    rec.onstop = () => finish(r);
    vtrack.addEventListener('ended', stopRecord);
    rec.start(1000);

    busy = false;
    $('.win').classList.add('recording');
    $('#recExtra').hidden = false;
    $('#pipBtn').hidden = !canPip;
    setButtons();
    const notes = audio.notes.length ? ' · ' + audio.notes.join(', ') : '';
    setStatus(`Grabando ${w}×${h} · ${ext.toUpperCase()}${notes}`, notes ? 'err' : '');
    tick();
    tickIv = setInterval(tick, 500);
    if (cfg.pip) openPip();
  }

  function tick() {
    if (!R) return;
    const t = fmtTime(elapsed(R));
    $('#recTxt').textContent = (R.pauseAt ? 'Detener · en pausa ' : 'Detener  ') + t;
    document.title = (R.pauseAt ? '❚❚ ' : '● ') + t + ' — REC';
    pipUpdate(t);
  }

  function stopRecord() {
    if (R && R.rec.state !== 'inactive') {
      try { R.rec.requestData(); } catch (e) {}
      R.rec.stop();
    }
  }

  function togglePause() {
    if (!R) return;
    if (R.rec.state === 'recording') {
      R.rec.pause();
      R.pauseAt = performance.now();
      $('.win').classList.add('paused');
      $('#pause').textContent = 'Reanudar';
    } else if (R.rec.state === 'paused') {
      R.rec.resume();
      R.pausedMs += performance.now() - R.pauseAt;
      R.pauseAt = 0;
      $('.win').classList.remove('paused');
      $('#pause').textContent = 'Pausa';
    }
    tick();
  }

  async function finish(r) {
    const dur = elapsed(r);
    if (R === r) R = null;
    clearInterval(tickIv);
    closePip();
    stopAll(r.display);
    if (r.crop) r.crop.stop();
    r.audio.stop();
    document.title = BASE_TITLE;
    $('.win').classList.remove('recording', 'paused');
    $('#recExtra').hidden = true;
    $('#pause').textContent = 'Pausa';
    $('#recTxt').textContent = 'Grabar';
    busy = true;
    setButtons();
    setStatus('Guardando…');
    try {
      let file, where;
      if (r.writer) {
        await r.chain;
        await r.writer.close();
        file = await r.fh.getFile();
        where = 'folder';
        if (r.writeErr) throw r.writeErr;
      } else {
        let blob = new Blob(r.chunks, { type: r.mime.split(';')[0] });
        if (r.ext === 'webm' && window.ysFixWebmDuration) {
          try { blob = await window.ysFixWebmDuration(blob, dur, { logger: false }); } catch (e) {}
        }
        file = blob;
        where = await saveBlob(blob, r.name);
      }
      addItem({ kind: 'video', name: r.name, blob: file, dur, where });
      setStatus(`Guardado ${WHERE[where]()}: ${r.name} · ${fmtSize(file.size)}`, 'ok');
    } catch (e) {
      setStatus('Error al guardar: ' + e.message, 'err');
    }
    busy = false;
    setButtons();
  }

  // ---------------------------------------------------------------- captura de imagen
  async function frameToBlob(track, rect) {
    const v = document.createElement('video');
    v.muted = true; v.playsInline = true;
    v.srcObject = new MediaStream([track]);
    await v.play();
    if (!v.videoWidth) await new Promise(r => { v.onloadedmetadata = r; setTimeout(r, 1500); });
    await sleep(120);
    const vw = v.videoWidth, vh = v.videoHeight;
    const { x, y, w, h } = rect || { x: 0, y: 0, w: vw, h: vh };
    const c = document.createElement('canvas');
    c.width = w; c.height = h;
    c.getContext('2d').drawImage(v, x, y, w, h, 0, 0, w, h);
    v.srcObject = null;
    const jpg = cfg.shotFmt === 'jpg';
    return new Promise(res => c.toBlob(res, jpg ? 'image/jpeg' : 'image/png', 0.92));
  }

  async function screenshot() {
    if (!supported) return;
    if (R) { // mientras se graba: foto de lo que se está grabando
      const t = R.crop ? R.crop.track : R.display.getVideoTracks()[0];
      return storeShot(await frameToBlob(t, null));
    }
    if (busy) return;
    busy = true; setButtons();
    setStatus('Elige qué capturar en el diálogo del navegador…');
    let display;
    try { display = await getScreen(false); }
    catch (e) {
      busy = false; setButtons();
      return setStatus(e.name === 'NotAllowedError' ? 'Cancelado.' : 'No se pudo capturar: ' + e.message, e.name === 'NotAllowedError' ? '' : 'err');
    }
    let rect = 'full';
    if (cfg.mode === 'area') {
      rect = await selectArea(display, 'Capturar esta zona');
      if (rect === null) { stopAll(display); busy = false; setButtons(); return setStatus('Cancelado.'); }
    } else if (+cfg.shotDelay > 0) {
      if (!(await countdown(+cfg.shotDelay, 'Captura'))) {
        stopAll(display); busy = false; setButtons(); return setStatus('Captura cancelada.');
      }
    }
    try {
      await storeShot(await frameToBlob(display.getVideoTracks()[0], rect === 'full' ? null : rect));
    } catch (e) {
      setStatus('No se pudo sacar la captura: ' + e.message, 'err');
    }
    stopAll(display);
    busy = false; setButtons();
  }

  async function storeShot(blob) {
    if (!blob) return setStatus('No se pudo sacar la captura.', 'err');
    const name = `Captura_${stamp()}.${cfg.shotFmt === 'jpg' ? 'jpg' : 'png'}`;
    const where = await saveBlob(blob, name);
    addItem({ kind: 'image', name, blob, where });
    if (!R) setStatus(`Captura guardada ${WHERE[where]()}: ${name}`, 'ok');
  }

  // ---------------------------------------------------------------- lista
  function addItem({ kind, name, blob, dur, where }) {
    const url = URL.createObjectURL(blob);
    const el = document.createElement('div');
    el.className = 'item';
    const media = document.createElement(kind === 'video' ? 'video' : 'img');
    media.src = url;
    if (kind === 'video') { media.controls = true; media.preload = 'metadata'; }
    else media.alt = name;
    const meta = document.createElement('div');
    meta.className = 'meta';
    const b = document.createElement('b');
    b.textContent = name;
    const sm = document.createElement('small');
    const parts = [];
    if (dur) parts.push(fmtTime(dur));
    parts.push(fmtSize(blob.size));
    parts.push(where === 'folder' ? 'en tu carpeta' : where === 'download' ? 'descargado' : 'sin guardar');
    sm.textContent = parts.join(' · ');
    meta.append(b, sm);
    const btns = document.createElement('div');
    btns.className = 'btns';
    const a = document.createElement('a');
    a.href = url; a.download = name; a.textContent = 'Descargar';
    const rm = document.createElement('button');
    rm.textContent = 'Quitar';
    rm.addEventListener('click', () => { URL.revokeObjectURL(url); el.remove(); renderEmpty(); });
    btns.append(a, rm);
    el.append(media, meta, btns);
    $('#items').prepend(el);
    renderEmpty();
  }
  function renderEmpty() { $('#empty').hidden = $('#items').children.length > 0; }

  // ---------------------------------------------------------------- barra flotante
  let pipWin = null;
  async function openPip() {
    if (!canPip || pipWin || !R) return;
    try {
      pipWin = await window.documentPictureInPicture.requestWindow({ width: 320, height: 64 });
    } catch (e) {
      pipWin = null;
      return; // necesita un clic: queda el botón «Barra flotante»
    }
    const d = pipWin.document;
    d.title = 'REC';
    const st = d.createElement('style');
    st.textContent = `body{margin:0;background:#1D1D1F;color:#fff;font:600 15px "Segoe UI",system-ui,sans-serif;
      display:flex;align-items:center;gap:10px;padding:0 12px;height:100vh;box-sizing:border-box}
      #d{width:11px;height:11px;border-radius:50%;background:#F0192E;animation:b 1s steps(2,start) infinite}
      @keyframes b{to{visibility:hidden}} #t{flex:1;font-variant-numeric:tabular-nums}
      button{border:0;border-radius:8px;height:36px;padding:0 12px;font:600 13px inherit;cursor:pointer;color:#fff}
      #p{background:#3A3A3C} #s{background:#F0192E} .paused #d{animation:none;opacity:.4}`;
    d.head.append(st);
    d.body.innerHTML = '<span id="d"></span><span id="t">00:00</span><button id="p">Pausa</button><button id="s">■ Detener</button>';
    d.getElementById('p').addEventListener('click', togglePause);
    d.getElementById('s').addEventListener('click', stopRecord);
    pipWin.addEventListener('pagehide', () => { pipWin = null; });
    tick();
  }
  function pipUpdate(t) {
    if (!pipWin || !R) return;
    const d = pipWin.document;
    d.getElementById('t').textContent = t;
    d.getElementById('p').textContent = R.pauseAt ? 'Seguir' : 'Pausa';
    d.body.classList.toggle('paused', !!R.pauseAt);
  }
  function pipCount() {}
  function closePip() { if (pipWin) { try { pipWin.close(); } catch (e) {} pipWin = null; } }

  // ---------------------------------------------------------------- interfaz
  function setButtons() {
    $('#rec').disabled = !supported || (busy && !R);
    $('#shot').disabled = !supported || (busy && !R);
  }

  function updateInfo() {
    const ext = cfg.fmt === 'webm' || !hasMp4() ? 'WebM' : 'MP4';
    const res = cfg.res !== 'Original' ? cfg.res + ' · ' : '';
    $('#qinfo').textContent = `${res}${ext} · ${QUALITY[cfg.quality]} Mbps`;
  }

  function setMode(m) {
    cfg.mode = m; save();
    document.querySelectorAll('#modes button').forEach(b => b.classList.toggle('on', b.dataset.mode === m));
    $('#modeHint').textContent = HINTS[m];
  }

  function bindSettings() {
    const ids = ['fmt', 'res', 'countdown', 'shotFmt', 'shotDelay'];
    const checks = ['cursor', 'pip', 'autoDl'];
    const fill = () => {
      ids.forEach(id => { $('#' + id).value = String(cfg[id]); });
      checks.forEach(id => { $('#' + id).checked = !!cfg[id]; });
    };
    fill();
    ids.forEach(id => $('#' + id).addEventListener('change', e => {
      const v = e.target.value;
      cfg[id] = /^\d+$/.test(v) ? +v : v; save(); updateInfo();
    }));
    checks.forEach(id => $('#' + id).addEventListener('change', e => { cfg[id] = e.target.checked; save(); }));
    $('#gear').addEventListener('click', () => { fill(); $('#settings').showModal(); });
    $('#reset').addEventListener('click', () => {
      const keep = { mode: cfg.mode };
      cfg = { ...DEF, ...keep }; save(); fill(); initMain(); updateInfo();
    });
    const sup = [];
    sup.push(hasMp4() ? 'MP4 disponible' : 'MP4 no disponible en este navegador (se usa WebM)');
    sup.push(canDir ? 'puede guardar en carpeta' : 'guarda en Descargas (elegir carpeta solo en Chrome/Edge)');
    sup.push(canPip ? 'barra flotante disponible' : 'sin barra flotante en este navegador');
    $('#support').textContent = 'En este navegador: ' + sup.join(' · ') + '.';
  }

  function initMain() {
    setMode(cfg.mode);
    $('#sys').checked = !!cfg.sys;
    $('#mic').checked = !!cfg.mic;
    $('#micRow').hidden = !cfg.mic;
    $('#quality').value = cfg.quality;
    $('#fps').value = String(cfg.fps);
  }

  function init() {
    initMain();
    document.querySelectorAll('#modes button').forEach(b => b.addEventListener('click', () => setMode(b.dataset.mode)));
    $('#sys').addEventListener('change', e => { cfg.sys = e.target.checked; save(); });
    $('#mic').addEventListener('change', e => {
      cfg.mic = e.target.checked; save();
      $('#micRow').hidden = !cfg.mic;
      if (cfg.mic) fillMics();
    });
    $('#micSel').addEventListener('change', e => { cfg.micId = e.target.value; save(); });
    $('#micSel').addEventListener('focus', fillMics);
    $('#quality').addEventListener('change', e => { cfg.quality = e.target.value; save(); updateInfo(); });
    $('#fps').addEventListener('change', e => { cfg.fps = +e.target.value; save(); });
    $('#browse').addEventListener('click', browse);
    $('#reauth').addEventListener('click', reauth);
    $('#rec').addEventListener('click', () => (R ? stopRecord() : startRecord()));
    $('#shot').addEventListener('click', screenshot);
    $('#pause').addEventListener('click', togglePause);
    $('#pipBtn').addEventListener('click', openPip);
    document.addEventListener('keydown', e => {
      if (!e.altKey || e.ctrlKey || e.metaKey) return;
      const k = e.key.toLowerCase();
      if (k === 'r') { e.preventDefault(); R ? stopRecord() : startRecord(); }
      else if (k === 's') { e.preventDefault(); screenshot(); }
      else if (k === 'p') { e.preventDefault(); togglePause(); }
    });
    window.addEventListener('beforeunload', e => { if (R) { e.preventDefault(); e.returnValue = ''; } });
    bindSettings();
    updateInfo();
    initDir();
    if (cfg.mic) fillMics();
    if (!supported) {
      $('#unsupported').hidden = false;
    }
    setButtons();
    renderEmpty();

    // En GitHub Pages los enlaces a GitHub apuntan solos al repositorio
    const m = location.hostname.match(/^([^.]+)\.github\.io$/);
    if (m) {
      const repo = location.pathname.split('/').filter(Boolean)[0] || (m[1] + '.github.io');
      document.querySelectorAll('.gh-link').forEach(a => { a.href = `https://github.com/${m[1]}/${repo}`; });
    }
  }

  init();
}
