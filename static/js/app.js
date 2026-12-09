/* Sanctum behaviour. Progressive enhancement: every page works without this file. */
(function () {
  'use strict';
  const $ = (s, r) => (r || document).querySelector(s);
  const $$ = (s, r) => Array.from((r || document).querySelectorAll(s));
  const root = document.documentElement;
  const reduce = () => matchMedia('(prefers-reduced-motion: reduce)').matches || root.classList.contains('reduce-motion');

  /* ---- theme ---- */
  const themeBtn = $('#theme-toggle');
  if (themeBtn) {
    themeBtn.addEventListener('click', function () {
      const cur = root.dataset.theme;
      const dark = cur === 'dark' || (cur === 'system' && matchMedia('(prefers-color-scheme: dark)').matches);
      const next = dark ? 'light' : 'dark';
      root.dataset.theme = next;
      try { localStorage.setItem('sanctum.theme', next); } catch (e) {}
      const form = themeBtn.closest('form');
      if (form && navigator.onLine) {
        const fd = new FormData(form); fd.set('theme', next);
        fetch(form.action, { method: 'POST', body: fd, headers: { 'x-requested-with': 'fetch' } }).catch(function () {});
      }
    });
  }

  /* ---- sheets (native <dialog>) ---- */
  $$('[data-open-sheet]').forEach(function (b) {
    b.addEventListener('click', function () { const d = $('#' + b.dataset.openSheet); if (d && d.showModal) d.showModal(); });
  });
  $$('dialog.sheet').forEach(function (d) {
    d.addEventListener('click', function (e) { if (e.target === d) d.close(); });
    $$('a', d).forEach(function (a) { a.addEventListener('click', function () { d.close(); }); });
  });

  /* ---- toasts: move server messages into a floating stack that clears itself ---- */
  const msgs = $('.messages');
  if (msgs && msgs.children.length) {
    const stack = document.createElement('div'); stack.className = 'toasts'; stack.setAttribute('role', 'status'); stack.setAttribute('aria-live', 'polite');
    $$('.msg', msgs).forEach(function (m, i) {
      stack.appendChild(m);
      setTimeout(function () { m.classList.add('leaving'); setTimeout(function () { m.remove(); }, 400); }, 6500 + i * 1500);
      m.addEventListener('click', function () { m.remove(); });
    });
    msgs.replaceWith(stack);
  }

  /* ---- loading: a thin line at once, the full scene only if the wait is noticeable ---- */
  const line = $('.progress-line'), loader = $('.loader');
  let loadTimer;
  function loading() {
    if (line) line.classList.add('go');
    loadTimer = setTimeout(function () { if (loader) loader.classList.add('show'); }, 700);
  }
  document.addEventListener('click', function (e) {
    const a = e.target.closest('a[href]');
    if (!a || e.defaultPrevented || e.metaKey || e.ctrlKey || e.shiftKey || a.target || a.hasAttribute('download')) return;
    const u = new URL(a.href, location.href);
    if (u.origin === location.origin && u.pathname !== location.pathname && !/export|\.csv|\.json/.test(u.pathname)) loading();
  });
  document.addEventListener('submit', function (e) { if (!e.defaultPrevented && !e.target.hasAttribute('data-quiet')) loading(); });
  addEventListener('pageshow', function () { clearTimeout(loadTimer); if (line) line.classList.remove('go'); if (loader) loader.classList.remove('show'); });

  /* ---- offline awareness ---- */
  const bar = $('.offline-bar');
  function net() { if (bar) bar.classList.toggle('show', !navigator.onLine); }
  addEventListener('online', function () { net(); flushFocus(); }); addEventListener('offline', net); net();

  /* ---- service worker; clear private caches on sign out ---- */
  if ('serviceWorker' in navigator && location.protocol !== 'file:') {
    addEventListener('load', function () { navigator.serviceWorker.register('/sw.js').catch(function () {}); });
  }
  $$('form[action$="/logout/"]').forEach(function (f) {
    f.addEventListener('submit', function () {
      try { localStorage.removeItem('sanctum.focusQueue'); } catch (e) {}
      if (window.caches) caches.keys().then(function (ks) { ks.forEach(function (k) { if (k.indexOf('sanctum-pages') === 0) caches.delete(k); }); });
    });
  });

  /* ---- draft autosave for long text (kept on this device only) ---- */
  $$('textarea[data-draft]').forEach(function (t) {
    const key = 'sanctum.draft.' + t.dataset.draft;
    try { if (!t.value) { const v = localStorage.getItem(key); if (v) t.value = v; } } catch (e) {}
    t.addEventListener('input', function () { try { localStorage.setItem(key, t.value); } catch (e) {} });
    t.form && t.form.addEventListener('submit', function () { try { localStorage.removeItem(key); } catch (e) {} });
  });

  /* ---- count-up for big numbers ---- */
  if (!reduce()) {
    $$('[data-count]').forEach(function (el) {
      const target = parseFloat(el.dataset.count), t0 = performance.now(), dur = 900, suffix = el.dataset.suffix || '';
      if (isNaN(target)) return;
      (function step(t) { const p = Math.min((t - t0) / dur, 1), e = 1 - Math.pow(1 - p, 3); el.textContent = Math.round(target * e) + suffix; if (p < 1) requestAnimationFrame(step); })(t0);
    });
  }

  /* ---- subtle parallax on hero scenes ---- */
  if (!reduce() && matchMedia('(hover: hover)').matches) {
    const layers = $$('.parallax');
    if (layers.length) addEventListener('pointermove', function (e) {
      const x = (e.clientX / innerWidth - 0.5), y = (e.clientY / innerHeight - 0.5);
      layers.forEach(function (l) { const d = parseFloat(l.dataset.depth || 10); l.style.transform = 'translate3d(' + (x * d) + 'px,' + (y * d * 0.6) + 'px,0)'; });
    }, { passive: true });
  }

  /* ---- gate: entering the sanctuary ---- */
  const gate = $('.gate');
  if (gate) {
    const open = function () { gate.classList.add('open'); setTimeout(function () { gate.remove(); }, 3000); };
    gate.addEventListener('click', open);
    setTimeout(open, 600);
    history.replaceState(null, '', location.pathname);
  }

  /* ---- welcome slides ---- */
  const slides = $$('.slide');
  if (slides.length) {
    let i = 0;
    const pips = $$('.pips i'), next = $('#next'), enter = $('#enter-actions');
    function show(n) {
      i = Math.max(0, Math.min(slides.length - 1, n));
      slides.forEach(function (s, k) { s.classList.toggle('on', k === i); });
      pips.forEach(function (p, k) { p.classList.toggle('on', k === i); });
      const last = i === slides.length - 1;
      if (next) next.hidden = last; if (enter) enter.hidden = !last;
    }
    if (next) next.addEventListener('click', function () { show(i + 1); });
    addEventListener('keydown', function (e) { if (e.key === 'ArrowRight' || e.key === 'Enter' && e.target === document.body) show(i + 1); if (e.key === 'ArrowLeft') show(i - 1); });
    let x0 = null;
    addEventListener('touchstart', function (e) { x0 = e.touches[0].clientX; }, { passive: true });
    addEventListener('touchend', function (e) { if (x0 === null) return; const dx = e.changedTouches[0].clientX - x0; if (Math.abs(dx) > 50) show(i + (dx < 0 ? 1 : -1)); x0 = null; });
    const skip = $('.skip'); if (skip) skip.addEventListener('click', function () { show(slides.length - 1); });
    show(0);
  }

  /* ---- focus timer ---- */
  const timer = $('#timer');
  let flushFocus = function () {};
  const QKEY = 'sanctum.focusQueue';
  const form = $('#focus-log');
  function queue() { try { return JSON.parse(localStorage.getItem(QKEY) || '[]'); } catch (e) { return []; } }
  function send(entry) {
    const fd = new FormData(); Object.keys(entry).forEach(function (k) { fd.set(k, entry[k]); });
    const tok = $('input[name=csrfmiddlewaretoken]'); if (tok) fd.set('csrfmiddlewaretoken', tok.value);
    return fetch('/karma/focus/log/', { method: 'POST', body: fd, headers: { 'x-requested-with': 'fetch' }, credentials: 'same-origin' }).then(function (r) { if (!r.ok) throw new Error('bad'); return r.json(); });
  }
  flushFocus = function () {
    const q = queue(); if (!q.length || !navigator.onLine) return;
    const rest = [];
    q.reduce(function (p, e) { return p.then(function () { return send(e).catch(function () { rest.push(e); }); }); }, Promise.resolve())
      .then(function () { try { localStorage.setItem(QKEY, JSON.stringify(rest)); } catch (e) {} });
  };
  flushFocus();

  if (timer) {
    const display = $('#t-display'), arc = $('.t-fg'), status = $('#t-status'), startBtn = $('#t-start'), driftBtn = $('#t-drift'), endBtn = $('#t-end');
    const R = 46, C = 2 * Math.PI * R; arc.style.strokeDasharray = C; arc.style.strokeDashoffset = 0;
    let planned = 25, startedAt = null, running = false, drifts = 0, tick, lock;
    const driftLines = JSON.parse($('#drift-lines').textContent);
    function fmt(s) { s = Math.max(0, Math.round(s)); return String(Math.floor(s / 60)).padStart(2, '0') + ':' + String(s % 60).padStart(2, '0'); }
    function paint() {
      const el = running ? (Date.now() - startedAt) / 1000 : 0, left = planned * 60 - el;
      display.textContent = fmt(running ? left : planned * 60);
      arc.style.strokeDashoffset = C * (running ? Math.min(el / (planned * 60), 1) : 0);
      if (running && left <= 0) finish(true);
    }
    $$('input[name=dur]').forEach(function (r) { r.addEventListener('change', function () { if (!running) { planned = parseInt(r.value, 10); paint(); } }); });
    const custom = $('#dur-custom'); if (custom) custom.addEventListener('input', function () { const v = parseInt(custom.value, 10); if (!running && v >= 1 && v <= 240) { planned = v; paint(); } });
    startBtn.addEventListener('click', async function () {
      if (running) return;
      running = true; startedAt = Date.now(); drifts = 0; timer.classList.add('running');
      startBtn.hidden = true; driftBtn.hidden = false; endBtn.hidden = false; status.textContent = 'One thing. Begin.';
      $$('.pre-session').forEach(function (e) { e.hidden = true; });
      try { if (navigator.wakeLock) lock = await navigator.wakeLock.request('screen'); } catch (e) {}
      tick = setInterval(paint, 500); paint();
    });
    driftBtn.addEventListener('click', function () { drifts++; status.textContent = driftLines[drifts % driftLines.length]; driftBtn.textContent = 'Noticed · ' + drifts; });
    endBtn.addEventListener('click', function () { finish(false); });
    function finish(done) {
      if (!running) return; running = false; clearInterval(tick); if (lock) lock.release().catch(function () {});
      const mins = Math.max(0, Math.round((Date.now() - startedAt) / 60000 * 10) / 10);
      timer.classList.remove('running'); try { navigator.vibrate && navigator.vibrate([120, 80, 120]); } catch (e) {}
      $('#t-run').hidden = true; $('#t-after').hidden = false;
      $('#t-after-text').textContent = done ? 'Time. Well held.' : 'You gave it ' + Math.round(mins) + ' minute' + (Math.round(mins) === 1 ? '' : 's') + '. That counts.';
      timer.dataset.minutes = Math.max(0, Math.round(mins)); timer.dataset.done = done ? '1' : '0';
    }
    $$('#t-after [data-depth]').forEach(function (b) {
      b.addEventListener('click', function () {
        const fields = { started_at: new Date(startedAt).toISOString(), planned_min: planned, actual_min: timer.dataset.minutes, drifts: drifts, completed: timer.dataset.done, depth: b.dataset.depth,
          intention: $('#f-intention').value, task: $('#f-task').value, course: $('#f-course').value };
        b.disabled = true;
        send(fields).then(function (r) { location.href = r.url; }).catch(function () {
          const q = queue(); q.push(fields); try { localStorage.setItem(QKEY, JSON.stringify(q)); } catch (e) {}
          $('#t-after').innerHTML = '<p>You are offline. This session is saved on this device and will be added when you reconnect.</p><a class="btn" href="/karma/focus/">Back</a>';
        });
      });
    });
    addEventListener('beforeunload', function (e) { if (running) { e.preventDefault(); e.returnValue = ''; } });
    paint();
  }
})();
