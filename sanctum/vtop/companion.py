"""The companion: a visible browser on your own computer that you log in to yourself.

What it does: opens the VTOP login page; waits while you sign in (CAPTCHA and any other check are
yours to complete); then, as you open pages in that window, it reads the tables rendered there.
What it never does: type or store your password, solve or skip a CAPTCHA, send cookies anywhere,
or make requests of its own to VTOP. Reading the page you are looking at costs VTOP nothing.
"""
from __future__ import annotations

import hashlib

from . import schema
from .tables import from_html

SESSION_JS = r"""
() => {
  const vis = (el) => !!(el.offsetWidth || el.offsetHeight || el.getClientRects().length);
  const pw = Array.from(document.querySelectorAll('input[type=password]')).some(vis);
  const captcha = Array.from(document.querySelectorAll('img,input,div,canvas')).some(e =>
      /captcha/i.test((e.id || '') + ' ' + (e.name || '') + ' ' + (e.className && e.className.baseVal === undefined ? e.className : '') + ' ' + (e.alt || '')) && vis(e));
  const out = Array.from(document.querySelectorAll('a,button,[onclick]')).some(e =>
      /\b(log\s?out|sign\s?out)\b/i.test((e.innerText || e.value || e.title || '').trim()) && vis(e));
  return {pw, captcha, out};
}
"""


class Companion:
    def __init__(self, page, today, scopes):
        self.page, self.today, self.scopes = page, today, set(scopes)
        self.cap = schema.Capture()
        self.seen: set[str] = set()
        self.state = "unknown"

    def _frames(self):
        try:
            return list(self.page.frames)
        except Exception:  # noqa: BLE001 - page closed
            return []

    def session_state(self) -> str:
        """'login' when a password field is showing, 'authenticated' when a logout control is showing."""
        pw = out = captcha = False
        for f in self._frames():
            try:
                r = f.evaluate(SESSION_JS)
            except Exception:  # noqa: BLE001 - frame navigating or cross-origin
                continue
            pw, out, captcha = pw or r["pw"], out or r["out"], captcha or r["captcha"]
        self.state = "login" if pw else "authenticated" if out else "unknown"
        self.captcha_visible = captcha
        return self.state

    def scan(self) -> dict[str, int]:
        """Read every frame once per distinct content. Returns rows newly added per category."""
        added: dict[str, int] = {}
        for f in self._frames():
            try:
                html = f.content()
            except Exception:  # noqa: BLE001
                continue
            if "<table" not in html.lower():
                continue
            sig = hashlib.sha256(html.encode("utf-8", "replace")).hexdigest()
            if sig in self.seen:
                continue
            self.seen.add(sig)
            got = schema.capture(from_html(html), self.today)
            for cat, ex in got.found.items():
                if cat not in self.scopes:
                    continue
                before = len(self.cap.found[cat].rows) if cat in self.cap.found else 0
                self.cap.add(ex)
                keys, uniq = set(), []
                for r in self.cap.found[cat].rows:
                    k = tuple(sorted((a, str(b)) for a, b in r.items()))
                    if k not in keys:
                        keys.add(k)
                        uniq.append(r)
                self.cap.found[cat].rows = uniq
                if len(uniq) > before:
                    added[cat] = len(uniq) - before
        return added

    def logout(self) -> bool:
        """Click VTOP's own logout control, so the server-side session ends too."""
        for f in self._frames():
            try:
                loc = f.get_by_text(__import__("re").compile(r"^\s*(log\s?out|sign\s?out)\s*$", 2)).first
                if loc.count() and loc.is_visible():
                    loc.click(timeout=3000)
                    return True
            except Exception:  # noqa: BLE001
                continue
        return False
