// Sanctum in-browser capture. Runs only when you click it, inside your own VTOP tab.
// It reads the tables already on screen (no extra requests to VTOP, no cookies, no passwords),
// keeps only tables whose headers look academic, shows you what it found, and on your click
// hands them to your Sanctum window with postMessage (target origin pinned to Sanctum).
(function () {
  var ORIGIN = "__ORIGIN__";
  var WORDS = __WORDS__;
  if (document.getElementById("sanctum-capture")) { document.getElementById("sanctum-capture").remove(); }
  function txt(n) { return (n.innerText || n.textContent || "").replace(/\s+/g, " ").trim(); }
  function docs() {
    var out = [document];
    Array.prototype.forEach.call(document.querySelectorAll("iframe,frame"), function (f) {
      try { if (f.contentDocument) { out.push(f.contentDocument); } } catch (e) {}
    });
    return out;
  }
  function looksAcademic(rows) {
    var days = 0;
    for (var i = 0; i < rows.length; i++) { if (/^(MON|TUE|WED|THU|FRI|SAT|SUN)/i.test(rows[i][0] || "")) { days++; } }
    if (days >= 3) { return true; }
    for (var r = 0; r < Math.min(rows.length, 8); r++) {
      var hits = 0;
      rows[r].forEach(function (c) {
        var h = c.toLowerCase();
        for (var w = 0; w < WORDS.length; w++) { if (h === WORDS[w] || h.indexOf(WORDS[w]) === 0) { hits++; break; } }
      });
      if (hits >= 2) { return true; }
    }
    return false;
  }
  function context(t) {
    var cell = t.parentElement && t.parentElement.closest("td,th");
    if (cell) {
      var tr = cell.closest("tr");
      var s = tr ? txt(tr) : "";
      var inner = txt(t);
      return s.replace(inner, " ").slice(-300);
    }
    var prev = t.previousElementSibling;
    return prev ? txt(prev).slice(-300) : "";
  }
  function grab() {
    var tables = [];
    docs().forEach(function (d) {
      Array.prototype.forEach.call(d.querySelectorAll("table"), function (t) {
        var rows = [];
        Array.prototype.forEach.call(t.rows, function (r) {
          var cells = [];
          Array.prototype.forEach.call(r.cells, function (c) {
            var clone = c.cloneNode(true);
            Array.prototype.forEach.call(clone.querySelectorAll("table,script,style,select"), function (x) { x.remove(); });
            var s = txt(clone);
            var inp = c.querySelector("input[readonly]");
            if (inp && inp.value) { s = (s + " " + inp.value).trim(); }
            var n = Math.min(parseInt(c.colSpan || 1, 10) || 1, 30);
            for (var i = 0; i < n; i++) { cells.push(s); }
          });
          if (cells.some(function (c) { return c; })) { rows.push(cells); }
        });
        if (rows.length >= 2 && looksAcademic(rows)) { tables.push({ rows: rows.slice(0, 800), context: context(t) }); }
      });
    });
    return tables;
  }
  var tables = grab();
  var payload = { kind: "sanctum-vtop-capture", tables: tables, page: document.title.slice(0, 80) };
  var box = document.createElement("div");
  box.id = "sanctum-capture";
  box.setAttribute("style", "position:fixed;z-index:2147483647;right:16px;bottom:16px;width:320px;padding:16px 18px;border-radius:16px;" +
    "background:#0b1030;color:#f4ecd8;border:1px solid rgba(212,175,106,.5);box-shadow:0 20px 50px rgba(0,0,0,.5);font:14px/1.5 system-ui,sans-serif");
  var rowsN = tables.reduce(function (a, t) { return a + t.rows.length; }, 0);
  box.innerHTML = '<div style="letter-spacing:.16em;font-size:11px;color:#f0d596;text-transform:uppercase">Sanctum capture</div>' +
    '<div style="font:20px Georgia,serif;margin:4px 0 6px">' + (tables.length ? tables.length + " academic table" + (tables.length > 1 ? "s" : "") + " found" : "No academic tables here") + "</div>" +
    '<div style="color:#aab0d6;font-size:13px">' + (tables.length ? rowsN + " rows. Only these tables are sent. No password or cookie leaves this tab. You will review everything before it is saved." :
      "Open the VTOP page that shows the table (attendance, marks, timetable…), wait for it to load, then click the bookmark again.") + "</div>" +
    '<div id="sanctum-status" style="margin-top:8px;font-size:13px;color:#7fe0c8"></div>' +
    '<div style="display:flex;gap:8px;margin-top:12px">' +
    (tables.length ? '<button id="sanctum-send" style="flex:1;padding:9px;border:0;border-radius:10px;background:#d4af6a;color:#1a1303;font-weight:600;cursor:pointer">Send to Sanctum</button>' +
      '<button id="sanctum-copy" style="padding:9px;border-radius:10px;border:1px solid rgba(212,175,106,.5);background:transparent;color:#f4ecd8;cursor:pointer">Copy</button>' : "") +
    '<button id="sanctum-close" style="padding:9px;border-radius:10px;border:1px solid rgba(212,175,106,.3);background:transparent;color:#aab0d6;cursor:pointer">Close</button></div>';
  document.body.appendChild(box);
  var status = document.getElementById("sanctum-status");
  document.getElementById("sanctum-close").onclick = function () { box.remove(); };
  var copy = document.getElementById("sanctum-copy");
  if (copy) {
    copy.onclick = function () {
      var s = JSON.stringify(payload);
      (navigator.clipboard ? navigator.clipboard.writeText(s) : Promise.reject()).then(function () {
        status.textContent = "Copied. Paste it into Sanctum › VTOP › Capture › Paste.";
      }, function () { status.textContent = "Copy was blocked by the browser. Use Send instead."; });
    };
  }
  var send = document.getElementById("sanctum-send");
  if (send) {
    send.onclick = function () {
      var w = window.open(ORIGIN + "/vtop/receive/", "sanctum-receive");
      var done = false;
      status.textContent = "Opening Sanctum…";
      function onMsg(e) {
        if (e.origin !== ORIGIN || !e.data || e.data.type !== "sanctum-ready" || done) { return; }
        done = true;
        w.postMessage({ type: "sanctum-vtop", payload: payload }, ORIGIN);
        status.textContent = "Sent. Review it in the Sanctum window.";
        window.removeEventListener("message", onMsg);
      }
      window.addEventListener("message", onMsg);
      setTimeout(function () {
        if (!done) { status.textContent = "Sanctum did not answer (the portal may isolate pop-ups, or you are signed out of Sanctum). Use Copy, then paste in Sanctum."; }
      }, 12000);
    };
  }
})();
