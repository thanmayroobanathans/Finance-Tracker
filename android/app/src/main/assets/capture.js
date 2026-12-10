// Sanctum companion — reads the academic tables already on the current VTOP page.
// It runs only when you tap "Sync this page". It makes no extra requests to VTOP and
// touches no password or cookie; it returns the recognised tables as a JSON string, which
// the app posts to your Sanctum account with your import key. Adapted from the website's
// capture bookmarklet so the parsing matches.
(function () {
  var WORDS = ["assessment", "attendance", "attended", "calendar", "category", "class", "code", "course", "credit",
    "credits", "date", "day", "deadline", "exam", "faculty", "grade", "mark", "marks", "percentage", "registration",
    "result", "schedule", "scored", "semester", "session", "slot", "subject", "time", "title", "total", "type", "venue"];
  function txt(n) { return (n.innerText || n.textContent || "").replace(/\s+/g, " ").trim(); }
  function docs() {
    var out = [document];
    Array.prototype.forEach.call(document.querySelectorAll("iframe,frame"), function (f) {
      try { if (f.contentDocument) { out.push(f.contentDocument); } } catch (e) {}
    });
    return out;
  }
  function looksAcademic(rows) {
    var days = 0, i;
    for (i = 0; i < rows.length; i++) { if (/^(MON|TUE|WED|THU|FRI|SAT|SUN)/i.test(rows[i][0] || "")) { days++; } }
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
      return s.replace(txt(t), " ").slice(-300);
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
  var payload = { kind: "sanctum-vtop-capture", tables: grab(), page: (document.title || "").slice(0, 80) };
  return JSON.stringify(payload);
})();
