/* Sign in to VTOP from Sanctum: open → CAPTCHA → sign in → one page at a time → sign out. */
(function () {
  var root = document.getElementById('vt');
  if (!root) return;
  var tok = root.querySelector('#vt-csrf input[name=csrfmiddlewaretoken]').value;
  var $ = function (s) { return root.querySelector(s); };
  var cancelled = false;

  function phase(name) {
    root.querySelectorAll('[data-phase]').forEach(function (el) { el.hidden = el.getAttribute('data-phase') !== name; });
  }
  function post(url, data) {
    var body = new URLSearchParams(data || {});
    return fetch(url, { method: 'POST', credentials: 'same-origin', headers: { 'X-CSRFToken': tok }, body: body })
      .then(function (r) { return r.json().catch(function () { return { ok: false, error: 'Sanctum could not read the answer (' + r.status + ').' }; }); })
      .catch(function () { return { ok: false, error: 'No connection to Sanctum. Check your internet and try again.', kind: 'offline' }; });
  }
  function report(text) {
    var d = root.querySelector('.vt-report');
    if (!text) { d.hidden = true; return; }
    $('#vt-report-text').textContent = text; d.hidden = false;
  }
  function showError(msg) { var e = $('.vt-err'); e.textContent = msg; e.hidden = !msg; }

  function open() {
    phase('loading'); report('');
    $('.vt-msg').textContent = 'Getting VTOP’s sign-in page…';
    post(root.dataset.start).then(function (r) {
      if (!r.ok) { blocked(r); return; }
      phase('login');
      showError('');
      $('#vt-cap-wrap').hidden = !r.needs_captcha;
      if (r.needs_captcha) { $('#vt-cap-img').src = r.captcha; $('#vt-cap').value = ''; }
      ($('#vt-user').value ? (r.needs_captcha ? $('#vt-cap') : $('#vt-pass')) : $('#vt-user')).focus();
    });
  }

  function signIn(ev) {
    ev.preventDefault();
    report('');
    var user = $('#vt-user').value.trim(), pass = $('#vt-pass').value, cap = $('#vt-cap').value.trim();
    if (!user || !pass) { showError('Enter your VTOP username and password.'); return; }
    if (!$('#vt-cap-wrap').hidden && !cap) { showError('Type the CAPTCHA shown.'); $('#vt-cap').focus(); return; }
    var btn = $('#vt-login button[type=submit]'); btn.disabled = true; btn.textContent = 'Signing in…';
    post(root.dataset.login, { username: user, password: pass, captcha: cap }).then(function (r) {
      btn.disabled = false; btn.textContent = 'Sign in and sync';
      $('#vt-pass').value = r.ok ? '' : $('#vt-pass').value;
      if (!r.ok) {
        showError(r.error); report(r.report);
        if (r.kind === 'credentials' || r.kind === 'captcha' || r.kind === 'expired') { if (r.kind === 'credentials') $('#vt-pass').value = ''; refreshCaptcha(); }
        return;
      }
      sync(r.pages);
    });
  }

  function blocked(r) {
    phase('blocked');
    var challenge = r.kind === 'challenge';
    $('.vt-block-head').textContent = challenge ? 'VTOP wants its Google check' : 'Sanctum could not open VTOP’s sign-in';
    $('.vt-block-msg').textContent = r.error || 'VTOP did not answer as expected.';
    // On reCAPTCHA, signing in again only hits the same check, so paste is the real way forward.
    $('#vt-retry').hidden = challenge;
    report(r.report);
    if (challenge) { var d = document.querySelector('.vt-other'); if (d) d.open = true; }
  }

  function refreshCaptcha() {
    post(root.dataset.start).then(function (r) {
      if (r.ok && r.needs_captcha) { $('#vt-cap-img').src = r.captcha; $('#vt-cap').value = ''; $('#vt-cap').focus(); }
      else if (!r.ok) { blocked(r); }
    });
  }

  function sync(pages) {
    cancelled = false; phase('sync'); report('');
    var results = [], i = 0, apply = $('#vt-apply').checked ? '1' : '0';
    function step() {
      var pct = Math.round(i / pages.length * 100);
      $('#vt-bar').style.width = pct + '%'; $('#vt-pct').textContent = pct + '%';
      if (cancelled || i >= pages.length) return finish(results);
      var p = pages[i];
      root.querySelector('[data-phase=sync] .vt-msg').textContent = 'Syncing ' + p.label.toLowerCase() + '…';
      post(root.dataset.fetch.replace('KEY', p.key), { apply: apply }).then(function (r) {
        results.push({ label: p.label, r: r }); i++;
        if (r.report) report(r.report);
        if (!r.ok && (r.kind === 'expired' || r.kind === 'unavailable')) { cancelled = true; }
        step();
      });
    }
    step();
  }

  function finish(results) {
    post(root.dataset.finish).then(function (f) {
      phase('done');
      var ul = $('#vt-results'); ul.innerHTML = '';
      var good = 0;
      results.forEach(function (x) {
        var li = document.createElement('li'), what = document.createElement('div'), pill = document.createElement('span');
        what.className = 'what'; pill.className = 'pill';
        var line = x.label;
        if (x.r.ok) {
          good++;
          var parts = (x.r.imports || []).map(function (m) {
            var c = m.counts || {};
            if (m.status === 'applied') return m.category + ': ' + (c.create || 0) + ' new, ' + (c.update || 0) + ' updated';
            if (m.status === 'preview') return m.category + ': ' + (c.conflict ? c.conflict + ' to review' : 'ready to review');
            return m.category + ': ' + (m.message || m.status);
          });
          line += (x.r.semester ? ' · ' + x.r.semester : '') + (parts.length ? ' — ' + parts.join('; ') : '');
          pill.textContent = 'read';
        } else { line += ' — ' + x.r.error; pill.textContent = 'not read'; li.className = 'bad'; }
        what.textContent = line; li.appendChild(what); li.appendChild(pill); ul.appendChild(li);
      });
      var msg = root.querySelector('[data-phase=done] .vt-msg');
      msg.textContent = cancelled && results.length < 1 ? 'Sync stopped' : good === results.length ? 'Sync complete' : good ? 'Partly synced' : 'Nothing could be read';
      $('#vt-review').hidden = !(f && f.pending);
      $('#vt-review').textContent = f && f.pending ? 'Review ' + f.pending + ' change set' + (f.pending > 1 ? 's' : '') : 'Review changes';
    });
  }

  $('#vt-open').addEventListener('click', open);
  $('#vt-again').addEventListener('click', open);
  $('#vt-retry').addEventListener('click', open);
  $('#vt-other').addEventListener('click', function () {
    var d = document.querySelector('.vt-other'); d.open = true; d.scrollIntoView({ behavior: 'smooth', block: 'start' });
  });
  $('#vt-cap-new').addEventListener('click', refreshCaptcha);
  $('#vt-login').addEventListener('submit', signIn);
  $('#vt-cancel').addEventListener('click', function () { cancelled = true; });
  $('#vt-copy').addEventListener('click', function () {
    var t = $('#vt-report-text').textContent;
    (navigator.clipboard ? navigator.clipboard.writeText(t) : Promise.reject()).then(function () { $('#vt-copy').textContent = 'Copied'; },
      function () { var r = document.createRange(); r.selectNodeContents($('#vt-report-text')); getSelection().removeAllRanges(); getSelection().addRange(r); });
  });
})();
