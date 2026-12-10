"""Sign in to VTOP from Sanctum's server, the way student apps do, then read the pages a student can already see.

What this does and does not do:

* The student types their VTOP username, password and the CAPTCHA that VTOP itself shows. Sanctum never solves
  the CAPTCHA, never guesses, and stops if VTOP shows a challenge that cannot be relayed (Google reCAPTCHA).
* The password is sent once, to VTOP, over HTTPS, and is never stored, logged or returned.
* While a sync runs, VTOP's session cookies are kept only in the student's own server-side Sanctum session,
  encrypted, for at most ``LIVE_MINUTES``; the sync logs out of VTOP and erases them when it ends.
* Requests are few and sequential (one page at a time, a short pause between them), only to pages the student
  could open in their browser.

VTOP's markup is not documented and changes, so nothing here depends on exact HTML: the login form is found by its
password field, the CAPTCHA by its image, and data pages are read with the same header-based table recognition
as every other capture method. Page addresses are defaults that can be replaced with ``PFMS_VTOP_PAGES``.
Every step records a structure-only diagnostic (status, field names, table headings; never values) so a mismatch
can be fixed without guessing.
"""
from __future__ import annotations

import base64
import hashlib
import json
import re
import time
from dataclasses import dataclass, field
from html.parser import HTMLParser
from urllib.parse import urljoin, urlparse

from django.conf import settings

LIVE_MINUTES = 10
TIMEOUT = 25
PAUSE = 0.6          # seconds between page requests: polite, never bursty
MAX_IMAGE = 300_000
UA = ("Mozilla/5.0 (Linux; Android 14) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36")

DEFAULT_PAGES = [
    {"key": "timetable", "label": "Timetable and courses", "menu": "academics/common/StudentTimeTable",
     "process": "processViewTimeTable", "categories": ["timetable", "courses"]},
    {"key": "attendance", "label": "Attendance", "menu": "academics/common/StudentAttendance",
     "process": "processViewStudentAttendance", "categories": ["attendance"]},
    {"key": "marks", "label": "Internal marks", "menu": "examinations/StudentMarkView",
     "process": "examinations/doStudentMarkView", "categories": ["marks"]},
    {"key": "exams", "label": "Exam schedule", "menu": "examinations/StudExamSchedule",
     "process": "examinations/doSearchExamScheduleForStudent", "categories": ["exams"]},
    {"key": "grades", "label": "Grades", "menu": "examinations/examGradeView/StudentGradeHistory",
     "process": None, "categories": ["grades"]},
]


def pages() -> list[dict]:
    custom = getattr(settings, "VTOP_PAGES", None)
    return custom if custom else DEFAULT_PAGES


CHALLENGE_MSG = ("VTOP is asking for Google's \"I'm not a robot\" check right now. That check only works on VTOP's own website, "
                 "so Sanctum cannot sign in for you. Use one of the other ways below.")


class PortalError(Exception):
    """Something the student should read. ``kind`` lets the page react (e.g. show a fresh CAPTCHA)."""

    def __init__(self, message, kind="error", diag=None):
        super().__init__(message)
        self.kind = kind
        self.diag = diag or []


# --------------------------------------------------------------------------- reading HTML without trusting its shape
@dataclass
class Form:
    action: str = ""
    method: str = "get"
    inputs: list = field(default_factory=list)      # (name, type, value, id)
    imgs: list = field(default_factory=list)        # (src, id, alt, cls)

    def has_password(self):
        return any(t == "password" for _, t, _, _ in self.inputs)


class Doc(HTMLParser):
    def __init__(self, html: str):
        super().__init__(convert_charrefs=True)
        self.forms: list[Form] = []
        self.inputs: list = []
        self.imgs: list = []
        self.selects: list = []      # {"name", "id", "options": [(value, text, selected)]}
        self.text: list[str] = []
        self._form = None
        self._select = None
        self._option = None
        self._skip = 0
        self.html = html
        try:
            self.feed(html)
            self.close()
        except Exception:  # noqa: BLE001 - malformed markup must not stop a sync
            pass

    def handle_starttag(self, tag, attrs):
        a = {k: (v or "") for k, v in attrs}
        if tag in ("script", "style", "noscript"):
            self._skip += 1
        elif tag == "form":
            self._form = Form(action=a.get("action", ""), method=a.get("method", "get").lower())
            self.forms.append(self._form)
        elif tag in ("input", "button", "textarea") and a.get("name"):
            item = (a["name"], a.get("type", "text" if tag != "button" else "submit").lower(), a.get("value", ""), a.get("id", ""))
            self.inputs.append(item)
            if self._form is not None:
                self._form.inputs.append(item)
        elif tag == "img":
            item = (a.get("src", ""), a.get("id", ""), a.get("alt", ""), a.get("class", ""))
            self.imgs.append(item)
            if self._form is not None:
                self._form.imgs.append(item)
        elif tag == "select":
            self._select = {"name": a.get("name", ""), "id": a.get("id", ""), "options": []}
            self.selects.append(self._select)
        elif tag == "option" and self._select is not None:
            self._option = [a.get("value", ""), "", "selected" in a]
            self._select["options"].append(self._option)

    def handle_endtag(self, tag):
        if tag in ("script", "style", "noscript"):
            self._skip = max(0, self._skip - 1)
        elif tag == "form":
            self._form = None
        elif tag == "select":
            self._select = None
        elif tag == "option":
            self._option = None

    def handle_data(self, data):
        if self._option is not None:
            self._option[1] += data
        if not self._skip and data.strip():
            self.text.append(data.strip())

    # -- queries
    def visible_text(self):
        return " ".join(self.text)

    def value_of(self, *names):
        low = [n.lower() for n in names]
        for n, _, v, i in self.inputs:
            if (n.lower() in low or i.lower() in low) and v:
                return v
        return ""

    def login_form(self):
        return next((f for f in self.forms if f.has_password()), None)

    def has_login(self):
        return self.login_form() is not None or bool(re.search(r'type=["\']?password', self.html, re.I))


CSRF_RE = [re.compile(r'name=["\']_csrf["\'][^>]*value=["\']([^"\']+)', re.I),
           re.compile(r'value=["\']([^"\']+)["\'][^>]*name=["\']_csrf["\']', re.I),
           re.compile(r'csrfValue\s*[:=]\s*["\']([A-Za-z0-9\-_]{8,})', re.I)]
AUTH_RE = [re.compile(r'id=["\']authorizedIDX?["\'][^>]*value=["\']([A-Za-z0-9]+)', re.I),
           re.compile(r'value=["\']([A-Za-z0-9]+)["\'][^>]*id=["\']authorizedIDX?["\']', re.I),
           re.compile(r'name=["\']authorizedID["\'][^>]*value=["\']([A-Za-z0-9]+)', re.I),
           re.compile(r'authorizedID\s*[:=]\s*["\']([A-Za-z0-9]+)', re.I)]
RECAPTCHA_RE = re.compile(r"g-recaptcha|recaptcha/api\.js|hcaptcha|cf-turnstile", re.I)
MESSAGE_RE = re.compile(r"((?:invalid|incorrect|wrong|locked|blocked|expired|not\s+valid|maximum|too\s+many|try\s+again)[^.!<\n]{0,90})", re.I)


def find(patterns, html):
    for p in patterns:
        m = p.search(html)
        if m:
            return m.group(1)
    return ""


def describe(stage: str, status: int | None, path: str, doc: Doc | None, tables=None, note: str = "") -> dict:
    """A diagnostic with structure only: never field values, cookies or table contents beyond headings."""
    d = {"step": stage, "status": status, "path": path, "note": note[:200]}
    if doc is not None:
        d["forms"] = [{"action": urlparse(f.action).path[:80], "fields": [f"{n}:{t}" for n, t, _, _ in f.inputs][:20]} for f in doc.forms][:5]
        d["selects"] = [s["name"] or s["id"] for s in doc.selects][:8]
        d["password_field"] = doc.has_login()
        d["challenge"] = bool(RECAPTCHA_RE.search(doc.html))
    if tables is not None:
        d["tables"] = [" | ".join(c[:24] for c in t.rows[0][:10])[:200] for t in tables if t.rows][:12]
    return d


# --------------------------------------------------------------------------- the client
class Portal:
    def __init__(self, state: dict | None = None, http=None):
        import requests
        self.http = http or requests.Session()
        self.http.headers.update({"User-Agent": UA, "Accept-Language": "en-IN,en;q=0.9"})
        self.state = state or {}
        self.base = self.state.get("base") or settings.VTOP_BASE.rstrip("/")
        for c in self.state.get("cookies", []):
            self.http.cookies.set(c["name"], c["value"], domain=c.get("domain", ""), path=c.get("path", "/"))
        self.diag: list[dict] = []

    # -- plumbing
    def url(self, path):
        if path.startswith("http"):
            return path
        if path.startswith("/"):
            return self.base + path
        return f"{self.base}/vtop/{path}"

    def _req(self, method, path, stage, data=None, referer=None):
        import requests
        url = self.url(path)
        if urlparse(url).netloc != urlparse(self.base).netloc:
            raise PortalError("VTOP pointed somewhere other than VTOP; Sanctum stopped.", diag=self.diag)
        headers = {"Referer": referer or f"{self.base}/vtop/"}
        if stage.startswith(("page", "data")):
            headers["X-Requested-With"] = "XMLHttpRequest"   # what VTOP's own menu sends for these
        try:
            r = self.http.request(method, url, data=data, headers={k: v for k, v in headers.items() if v}, timeout=TIMEOUT, allow_redirects=True)
        except requests.Timeout:
            self.diag.append({"step": stage, "status": None, "path": urlparse(url).path, "note": "timed out"})
            raise PortalError("VTOP did not answer in time. It may be busy or down; try again in a few minutes.", "unavailable", self.diag)
        except requests.RequestException as exc:
            self.diag.append({"step": stage, "status": None, "path": urlparse(url).path, "note": type(exc).__name__})
            raise PortalError("Could not reach VTOP from Sanctum's server. It may be down, or blocking this server's network.",
                              "unavailable", self.diag)
        if r.status_code >= 500:
            self.diag.append({"step": stage, "status": r.status_code, "path": urlparse(r.url).path})
            raise PortalError(f"VTOP returned an error ({r.status_code}). It is probably down for maintenance; try later.", "unavailable", self.diag)
        return r

    def dump(self) -> dict:
        cookies = [{"name": c.name, "value": c.value, "domain": c.domain, "path": c.path} for c in self.http.cookies]
        return {**self.state, "base": self.base, "cookies": cookies}

    # -- step 1: open VTOP and get its CAPTCHA
    def start(self) -> dict:
        self.state = {"started": time.time(), "base": self.base}
        r = self._req("GET", "open/page", "open")
        doc = Doc(r.text)
        self.diag.append(describe("open", r.status_code, urlparse(r.url).path, doc))
        csrf = find(CSRF_RE, r.text)
        if csrf and not doc.has_login():
            r = self._req("POST", "prelogin/setup", "prelogin", data={"_csrf": csrf, "flag": "VTOP"}, referer=r.url)
            doc = Doc(r.text)
            self.diag.append(describe("prelogin", r.status_code, urlparse(r.url).path, doc))
        if not doc.has_login():
            r = self._req("GET", "login", "login-page", referer=r.url)
            doc = Doc(r.text)
            self.diag.append(describe("login-page", r.status_code, urlparse(r.url).path, doc))
        challenge = bool(RECAPTCHA_RE.search(r.text))
        form = doc.login_form()
        if form is None:
            if challenge:
                raise PortalError(CHALLENGE_MSG, "challenge", self.diag)
            raise PortalError("Could not find VTOP's login form. VTOP may have changed; copy the report below and send it.", "layout", self.diag)
        names = [(n, t) for n, t, _, _ in form.inputs]
        user_field = next((n for n, t in names if t in ("text", "email") and "captcha" not in n.lower()), "")
        pass_field = next((n for n, t in names if t == "password"), "")
        cap_field = next((n for n, t in names if "captcha" in n.lower() and "recaptcha" not in n.lower() and t != "hidden"), "")
        hidden = {n: v for n, t, v, _ in form.inputs if t == "hidden"}
        if not user_field or not pass_field:
            raise PortalError("VTOP's login form has an unexpected shape. Copy the report below and send it.", "layout", self.diag)
        image = self._captcha_image(form, doc, r.url) if cap_field else ""
        if challenge and not (cap_field and image):
            # Only a Google-style challenge is on offer: it is bound to VTOP's own site and cannot be relayed or bypassed.
            raise PortalError(CHALLENGE_MSG, "challenge", self.diag)
        if challenge:
            self.diag[-1]["note"] = "challenge script present, picture CAPTCHA also offered: using the picture"
        if cap_field and not image:
            raise PortalError("VTOP's CAPTCHA picture could not be read. Tap 'New CAPTCHA' to try again.", "captcha", self.diag)
        self.state.update({"form": {"action": urljoin(r.url, form.action or "login"), "user": user_field, "password": pass_field,
                                    "captcha": cap_field, "hidden": hidden}, "login_url": r.url})
        return {"captcha": image, "needs_captcha": bool(cap_field)}

    def _captcha_image(self, form: Form, doc: Doc, page_url: str) -> str:
        imgs = [i for i in (form.imgs or doc.imgs) if i[0].strip()]   # an <img> without a src is not a picture
        pick = next((i for i in imgs if i[0].startswith("data:image")), None) \
            or next((i for i in imgs if "captcha" in " ".join(i).lower()), None)
        if not pick:
            m = re.search(r'(data:image/[a-z]+;base64,[A-Za-z0-9+/=\s]{200,})', doc.html)
            return re.sub(r"\s", "", m.group(1))[:MAX_IMAGE] if m else ""
        src = pick[0]
        if src.startswith("data:image"):
            return re.sub(r"\s", "", src)[:MAX_IMAGE]
        r = self._req("GET", urljoin(page_url, src), "captcha", referer=page_url)
        ctype = r.headers.get("Content-Type", "image/jpeg").split(";")[0]
        if not ctype.startswith("image/") or len(r.content) > MAX_IMAGE:
            return ""
        return f"data:{ctype};base64,{base64.b64encode(r.content).decode()}"

    # -- step 2: sign in with what the student typed
    def login(self, username: str, password: str, captcha: str) -> None:
        f = self.state.get("form")
        if not f:
            raise PortalError("Start again: the sign-in page expired.", "expired")
        data = dict(f["hidden"])
        data[f["user"]] = username
        data[f["password"]] = password
        if f["captcha"]:
            data[f["captcha"]] = captcha
        r = self._req("POST", f["action"], "login", data=data, referer=self.state.get("login_url"))
        data.clear()   # the password is not kept anywhere after this request
        doc = Doc(r.text)
        self.diag.append(describe("login", r.status_code, urlparse(r.url).path, doc))
        if doc.has_login():
            node = next((t for t in doc.text if MESSAGE_RE.search(t)), "")   # VTOP's own message, not its neighbours
            text = MESSAGE_RE.search(node).group(1).strip() if node else "VTOP did not accept the sign-in."
            kind = "captcha" if "captcha" in text.lower() else "credentials"
            raise PortalError(text[:1].upper() + text[1:] + (". " if not text.endswith(".") else " ")
                              + ("Type the new CAPTCHA." if kind == "captcha" else "Check your username and password, then type the new CAPTCHA."),
                              kind, self.diag)
        if "content" not in urlparse(r.url).path and not find(AUTH_RE, r.text):
            r = self._req("GET", "content", "content", referer=r.url)
            doc = Doc(r.text)
            self.diag.append(describe("content", r.status_code, urlparse(r.url).path, doc))
            if doc.has_login():
                raise PortalError("VTOP sent the sign-in page back. Try again with a new CAPTCHA.", "credentials", self.diag)
        auth, csrf = find(AUTH_RE, r.text), find(CSRF_RE, r.text)
        if not auth or not csrf:
            self.diag[-1]["note"] = f"signed in; authorizedID {'found' if auth else 'missing'}, csrf {'found' if csrf else 'missing'}"
            raise PortalError("Signed in, but VTOP's page did not look as expected, so no data could be requested. "
                              "Copy the report below and send it.", "layout", self.diag)
        self.state.update({"auth": auth, "csrf": csrf, "home": r.url, "signed_in": True})
        self.state.pop("form", None)

    # -- step 3: one data page at a time
    def fetch(self, page: dict, semester: str | None = None) -> tuple[list[str], dict]:
        if not self.state.get("signed_in"):
            raise PortalError("Not signed in to VTOP.", "expired")
        auth, csrf = self.state["auth"], self.state["csrf"]
        time.sleep(PAUSE)
        stamp = str(int(time.time() * 1000))
        r = self._req("POST", page["menu"], "page:" + page["key"], data={"verifyMenu": "true", "authorizedID": auth, "_csrf": csrf,
                                                                       "nocache": "@" + stamp}, referer=self.state.get("home"))
        doc = Doc(r.text)
        if doc.has_login() and len(r.text) > 200:
            self.diag.append(describe("page:" + page["key"], r.status_code, urlparse(r.url).path, doc))
            raise PortalError("Your VTOP session ended. Sign in again to continue.", "expired", self.diag)
        if r.status_code >= 400:
            self.diag.append(describe("page:" + page["key"], r.status_code, urlparse(r.url).path, doc, note="page address not accepted"))
            return [], {"semester": None, "status": r.status_code}
        htmls = [r.text]
        sem_select = next((s for s in doc.selects if "sem" in (s["name"] + s["id"]).lower()), None)
        options = [(v, t.strip()) for v, t, _ in (sem_select["options"] if sem_select else []) if v]
        chosen = semester if semester and any(v == semester for v, _ in options) else (options[0][0] if options else None)
        from .tables import from_html
        self.diag.append(describe("page:" + page["key"], r.status_code, urlparse(r.url).path, doc, from_html(r.text),
                                  note=f"{len(options)} semester option(s)"))
        if page.get("process") and chosen:
            time.sleep(PAUSE)
            r2 = self._req("POST", page["process"], "data:" + page["key"], data={
                "_csrf": csrf, "semesterSubId": chosen, "authorizedID": auth,
                "x": time.strftime("%a, %d %b %Y %H:%M:%S GMT", time.gmtime())}, referer=self.state.get("home"))
            d2 = Doc(r2.text)
            if d2.has_login() and len(r2.text) > 200:
                raise PortalError("Your VTOP session ended. Sign in again to continue.", "expired", self.diag)
            self.diag.append(describe("data:" + page["key"], r2.status_code, urlparse(r2.url).path, d2, from_html(r2.text)))
            if r2.status_code < 400:
                htmls.append(r2.text)
        label = next((t for v, t in options if v == chosen), "")
        return htmls, {"semester": chosen, "semester_label": label[:60], "status": r.status_code}

    def logout(self):
        if not self.state.get("signed_in"):
            return
        try:
            self._req("POST", "logout", "logout", data={"_csrf": self.state.get("csrf", ""), "authorizedID": self.state.get("auth", "")})
        except PortalError:
            pass
        self.state["signed_in"] = False
        self.http.cookies.clear()


# --------------------------------------------------------------------------- keeping the live session in the student's Sanctum session
SESSION_KEY = "vtop_live"


def _fernet():
    from cryptography.fernet import Fernet
    key = base64.urlsafe_b64encode(hashlib.sha256(("sanctum-vtop-live:" + settings.SECRET_KEY).encode()).digest())
    return Fernet(key)


def save(request, portal: Portal):
    request.session[SESSION_KEY] = _fernet().encrypt(json.dumps(portal.dump()).encode()).decode()


def load(request, http=None) -> Portal | None:
    token = request.session.get(SESSION_KEY)
    if not token:
        return None
    try:
        state = json.loads(_fernet().decrypt(token.encode(), ttl=LIVE_MINUTES * 60))
    except Exception:  # noqa: BLE001 - expired or tampered: forget it
        clear(request)
        return None
    if time.time() - state.get("started", 0) > LIVE_MINUTES * 60:
        clear(request)
        return None
    return Portal(state, http=http)


def clear(request):
    request.session.pop(SESSION_KEY, None)
