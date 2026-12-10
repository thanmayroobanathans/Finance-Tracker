"""In-app VTOP sign-in, against a FAKE VTOP.

The fake below imitates the general flow student apps describe (open page → CSRF → pre-login → login form with a
CAPTCHA image → content page carrying authorizedID and a CSRF value → menu and data pages). It is synthetic: the
real portal could not be reached from the build environment. The tests check Sanctum's behaviour around it:
CAPTCHA relayed not solved, password never stored, honest errors, expiry, throttling, sign-out.
"""
import json
from urllib.parse import urlparse

import pytest
import requests
from django.contrib.sessions.models import Session
from django.urls import reverse

from sanctum import models as sm
from sanctum.vtop import portal
from tests.test_vtop import ATTENDANCE_HTML, COURSES_TSV, EXAMS_HTML, MARKS_HTML, TIMETABLE_HTML

pytestmark = pytest.mark.django_db

PNG = "data:image/png;base64," + "iVBORw0KGgo" + "A" * 400
USER, PASSWORD, CAPTCHA = "22BME0001", "right-pass-123", "AB12"
COURSES_HTML = "<table>" + "".join("<tr>" + "".join(f"<td>{c}</td>" for c in line.split("\t")) + "</tr>" for line in COURSES_TSV.strip().splitlines()) + "</table>"
GRADES_HTML = ("<table><tr><th>Course Code</th><th>Course Title</th><th>Credits</th><th>Grade</th><th>Exam Month</th></tr>"
               "<tr><td>MAT1001</td><td>Calculus</td><td>4</td><td>A</td><td>Nov-2025</td></tr></table>")
SEMESTERS = '<select name="semesterSubId" id="semesterSubId"><option value="">-- Choose --</option><option value="VL20252605">Winter 2025-26</option><option value="VL20251001">Fall 2025-26</option></select>'
LOGIN_PAGE = ('<form action="/vtop/login" method="post" id="vtopLoginForm"><input type="hidden" name="_csrf" value="c2-secret">'
              '<input type="text" name="username"><input type="password" name="password">'
              '<img src="{img}" alt="vtopCaptcha"><input type="text" name="captchaStr">{msg}<button type="submit">Sign In</button></form>')


class Resp:
    def __init__(self, url, text="", status=200, content=b"", ctype="text/html"):
        self.url, self.text, self.status_code, self.content = url, text, status, content or text.encode()
        self.headers = {"Content-Type": ctype}


class FakeVTOP:
    """Shared server state across Portal instances (each web request builds a new one)."""
    received = []
    logged_in = set()
    logouts = 0
    mode = "normal"
    seq = 0

    def __init__(self):
        self.headers, self.cookies = {}, requests.cookies.RequestsCookieJar()

    @classmethod
    def reset(cls, mode="normal"):
        cls.received, cls.logged_in, cls.logouts, cls.mode, cls.seq = [], set(), 0, mode, 0

    def _sid(self):
        return self.cookies.get("JSESSIONID")

    def request(self, method, url, data=None, headers=None, timeout=None, allow_redirects=True):
        if FakeVTOP.mode == "down":
            raise requests.ConnectionError("down")
        path = urlparse(url).path
        data = data or {}
        FakeVTOP.received.append((method, path, dict(data)))
        if path == "/vtop/open/page":
            FakeVTOP.seq += 1
            self.cookies.set("JSESSIONID", f"sid-{FakeVTOP.seq}", domain="vtop.vit.ac.in", path="/")
            return Resp(url, '<form><input type="hidden" name="_csrf" value="c1-secret"></form>')
        if path == "/vtop/prelogin/setup":
            assert data.get("_csrf") == "c1-secret"
            if FakeVTOP.mode == "recaptcha":
                return Resp(url, LOGIN_PAGE.format(img="", msg="") + '<div class="g-recaptcha" data-sitekey="x"></div>')
            if FakeVTOP.mode == "both":
                return Resp(url, LOGIN_PAGE.format(img=PNG, msg="") + '<script src="https://www.google.com/recaptcha/api.js"></script>')
            if FakeVTOP.mode == "odd":
                return Resp(url, "<p>Maintenance notice</p>")
            return Resp(url, LOGIN_PAGE.format(img=PNG, msg=""))
        if path == "/vtop/login" and method == "GET":
            return Resp(url, "<p>Something else</p>")
        if path == "/vtop/login":
            if data.get("captchaStr") != CAPTCHA:
                return Resp(url, LOGIN_PAGE.format(img=PNG, msg='<span class="text-danger">Invalid Captcha</span>'))
            if (data.get("username"), data.get("password")) != (USER, PASSWORD):
                return Resp(url, LOGIN_PAGE.format(img=PNG, msg='<span>Invalid LoginId/Password</span>'))
            FakeVTOP.logged_in.add(self._sid())
            return Resp("https://vtop.vit.ac.in/vtop/content", f'<input type="hidden" id="authorizedIDX" value="{USER}">'
                        '<script>var csrfValue = "tok-123abc";</script><a href="#">Logout</a>')
        if path == "/vtop/logout":
            FakeVTOP.logouts += 1
            FakeVTOP.logged_in.discard(self._sid())
            return Resp(url, "<p>Logged out</p>")
        # everything below needs a signed-in session
        if self._sid() not in FakeVTOP.logged_in or data.get("_csrf") != "tok-123abc" or data.get("authorizedID") != USER:
            return Resp(url, LOGIN_PAGE.format(img=PNG, msg="<p>Session expired, please login again" + " " * 200 + "</p>"))
        menus = {"/vtop/academics/common/StudentTimeTable", "/vtop/academics/common/StudentAttendance",
                 "/vtop/examinations/StudentMarkView", "/vtop/examinations/StudExamSchedule"}
        if path in menus:
            return Resp(url, "<h3>Choose semester</h3>" + SEMESTERS)
        assert data.get("semesterSubId", "VL20252605") == "VL20252605"
        bodies = {"/vtop/processViewTimeTable": COURSES_HTML + TIMETABLE_HTML,
                  "/vtop/processViewStudentAttendance": ATTENDANCE_HTML,
                  "/vtop/examinations/doStudentMarkView": MARKS_HTML,
                  "/vtop/examinations/doSearchExamScheduleForStudent": EXAMS_HTML,
                  "/vtop/examinations/examGradeView/StudentGradeHistory": GRADES_HTML}
        if path in bodies:
            return Resp(url, bodies[path])
        return Resp(url, "Not found", status=404)


@pytest.fixture(autouse=True)
def fake_vtop(monkeypatch):
    FakeVTOP.reset()
    monkeypatch.setattr(requests, "Session", FakeVTOP)
    monkeypatch.setattr(portal, "PAUSE", 0)
    return FakeVTOP


@pytest.fixture
def linked(client):
    from django.core.management import call_command
    from core import models as cm
    call_command("seed_demo", password="seed-test-password-123")
    u = cm.User.objects.get(username="demo")
    sm.Profile.objects.update_or_create(user=u, defaults={"onboarded": True})
    sm.VtopLink.objects.create(user=u)
    client.force_login(u)
    return u


def start(client):
    return client.post(reverse("vtop_signin_start")).json()


def login(client, user=USER, pw=PASSWORD, cap=CAPTCHA):
    r = client.post(reverse("vtop_signin_login"), {"username": user, "password": pw, "captcha": cap})
    return r.status_code, r.json()


def raw_session(client):
    return Session.objects.get(session_key=client.session.session_key).session_data


def test_full_sign_in_and_sync(client, linked):
    s = start(client)
    assert s["ok"] and s["needs_captcha"] and s["captcha"] == PNG
    code, r = login(client)
    assert code == 200 and r["ok"]
    assert [p["key"] for p in r["pages"]] == ["timetable", "attendance", "marks", "exams", "grades"]
    # the password went to VTOP once, and is nowhere in Sanctum's session store
    sent = [d for m, p, d in FakeVTOP.received if p == "/vtop/login" and m == "POST"]
    assert sent == [{"_csrf": "c2-secret", "username": USER, "password": PASSWORD, "captchaStr": CAPTCHA}]
    stored = raw_session(client) + json.dumps(dict(client.session))
    assert PASSWORD not in stored and "tok-123abc" not in stored and "sid-" not in stored   # encrypted at rest
    out = {}
    for p in r["pages"]:
        res = client.post(reverse("vtop_signin_fetch", args=[p["key"]]), {"apply": "1"}).json()
        out[p["key"]] = res
        assert res["ok"], res
    assert out["attendance"]["semester"] == "Winter 2025-26"
    assert sm.Attendance.objects.filter(user=linked).count() == 3
    assert sm.Course.objects.filter(user=linked, code="MEE1001", source="vtop").exists()
    assert sm.CalendarEvent.objects.filter(user=linked, kind="class", source="vtop").count() == 4
    assert sm.GradeRecord.objects.filter(user=linked, code="MAT1001", grade="A").exists()
    assert set(sm.VtopImport.objects.filter(user=linked).values_list("origin", flat=True)) == {"signin"}
    fin = client.post(reverse("vtop_signin_finish")).json()
    assert fin["ok"] and FakeVTOP.logouts == 1 and portal.SESSION_KEY not in client.session
    # nothing anywhere remembers the password
    blob = json.dumps(list(sm.VtopImport.objects.values()), default=str) + json.dumps(out, default=str)
    assert PASSWORD not in blob


def test_without_apply_everything_waits_for_review(client, linked):
    start(client)
    login(client)
    res = client.post(reverse("vtop_signin_fetch", args=["attendance"])).json()
    assert res["imports"][0]["status"] == "preview" and not sm.Attendance.objects.exists()


def test_wrong_captcha_and_wrong_password_are_reported_plainly(client, linked):
    start(client)
    code, r = login(client, cap="ZZZZ")
    assert code == 401 and r["kind"] == "captcha" and r["error"].startswith("Invalid Captcha. ") and not r["report"]
    assert portal.SESSION_KEY not in client.session        # a new CAPTCHA is needed
    code, r = login(client)
    assert code == 409 and r["kind"] == "expired"
    start(client)
    code, r = login(client, pw="nope-nope-nope")
    assert code == 401 and r["kind"] == "credentials" and "Invalid LoginId/Password" in r["error"]
    assert "nope-nope-nope" not in json.dumps(r)


def test_login_attempts_are_throttled_to_protect_the_account(client, linked):
    for _ in range(5):
        start(client)
        assert login(client, pw="wrong-wrong-wrong")[0] == 401
    start(client)
    code, r = login(client)
    assert code == 429 and r["kind"] == "throttled"
    assert sum(1 for m, p, _ in FakeVTOP.received if p == "/vtop/login" and m == "POST") == 5


def test_session_expiring_mid_sync_stops_honestly(client, linked):
    start(client)
    login(client)
    FakeVTOP.logged_in.clear()                            # VTOP ended the session
    r = client.post(reverse("vtop_signin_fetch", args=["attendance"]))
    assert r.status_code == 409 and r.json()["kind"] == "expired" and "Sign in again" in r.json()["error"]
    assert not sm.Attendance.objects.exists() and portal.SESSION_KEY not in client.session


def test_recaptcha_is_not_relayed_or_bypassed(client, linked):
    FakeVTOP.mode = "recaptcha"
    r = client.post(reverse("vtop_signin_start"))
    assert r.status_code == 422 and r.json()["kind"] == "challenge" and "not a robot" in r.json()["error"]
    assert not any(p == "/vtop/login" and m == "POST" for m, p, _ in FakeVTOP.received)


def test_picture_captcha_is_used_when_offered_alongside_a_challenge_script(client, linked):
    FakeVTOP.mode = "both"
    s = start(client)
    assert s["ok"] and s["captcha"] == PNG
    assert login(client)[1]["ok"]


def test_vtop_down(client, linked):
    FakeVTOP.mode = "down"
    r = client.post(reverse("vtop_signin_start"))
    assert r.status_code == 502 and r.json()["kind"] == "unavailable"


def test_unexpected_layout_gives_a_report_without_secrets(client, linked):
    FakeVTOP.mode = "odd"
    r = client.post(reverse("vtop_signin_start")).json()
    assert r["kind"] == "layout" and r["report"]
    rep = json.loads(r["report"])
    assert [s["step"] for s in rep["steps"]] == ["open", "prelogin", "login-page"]
    assert "c1-secret" not in r["report"] and "sid-" not in r["report"]
    assert rep["steps"][0]["forms"][0]["fields"] == ["_csrf:hidden"]


def test_needs_consent_and_login(client, linked):
    sm.VtopLink.objects.all().delete()
    assert client.post(reverse("vtop_signin_start")).status_code == 403
    client.logout()
    assert client.post(reverse("vtop_signin_start")).status_code == 302


def test_scopes_limit_pages_and_kept_data(client, linked):
    linked.vtop.scopes = ["attendance"]
    linked.vtop.save()
    start(client)
    _, r = login(client)
    assert [p["key"] for p in r["pages"]] == ["attendance"]
    assert client.post(reverse("vtop_signin_fetch", args=["marks"])).status_code == 409


def test_live_session_expires(client, linked, monkeypatch):
    start(client)
    login(client)
    import time
    real = time.time
    monkeypatch.setattr(time, "time", lambda: real() + portal.LIVE_MINUTES * 60 + 5)
    r = client.post(reverse("vtop_signin_fetch", args=["attendance"]))
    assert r.status_code == 409


def test_sync_page_shows_sign_in_first(client, linked):
    html = client.get(reverse("vtop_capture")).content.decode()
    assert html.index("Sign in to VTOP") < html.index("Other ways to sync")
    assert 'autocomplete="current-password"' in html and "vtop-signin.js" in html
