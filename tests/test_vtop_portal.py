"""On-device VTOP sign-in (sanctum.vtop.portal + the vtop_pull command), against a FAKE VTOP.

The fake imitates the general flow student apps describe (open page -> CSRF -> pre-login -> login form with
a CAPTCHA image -> content page with authorizedID + csrfValue -> menu and data pages). It is SYNTHETIC: the
real portal could not be reached from the build environment, so NONE of this is verification against live
VTOP. The tests check the on-device client's behaviour: the CAPTCHA is relayed to the user not solved, the
password is sent once to VTOP and never stored, reCAPTCHA stops the flow, and sign-out happens.

The website itself has no VTOP login endpoint (that would send the password to the server); it imports by
paste only. Those paste tests live in test_vtop.py.
"""
import io
from urllib.parse import urlparse

import pytest
import requests
from django.core.management import call_command

from core.models import User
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
def linked():
    call_command("seed_demo", password="seed-test-password-123")
    u = User.objects.get(username="demo")
    sm.Profile.objects.update_or_create(user=u, defaults={"onboarded": True})
    sm.VtopLink.objects.create(user=u)
    return u


def new_portal():
    return portal.Portal(state={"base": "https://vtop.vit.ac.in"})


# --------------------------------------------------------------- the Portal client (used on-device)
def test_full_flow_reads_every_page():
    p = new_portal()
    s = p.start()
    assert s["needs_captcha"] and s["captcha"] == PNG
    p.login(USER, PASSWORD, CAPTCHA)
    from sanctum.vtop.tables import from_html
    from sanctum.vtop import schema
    import datetime as dt
    got = {}
    for page in portal.pages():
        htmls, meta = p.fetch(page)
        cap = schema.capture([t for h in htmls for t in from_html(h)], dt.date(2026, 3, 18))
        got[page["key"]] = {c: len(ex.rows) for c, ex in cap.found.items() if c in page["categories"]}
        assert meta["semester_label"] == "Winter 2025-26" or page["key"] == "grades"
    assert got["attendance"]["attendance"] == 3
    assert got["timetable"].get("timetable", 0) == 4 and got["timetable"].get("courses", 0) >= 1
    assert got["grades"]["grades"] == 1
    p.logout()
    assert FakeVTOP.logouts == 1


def test_password_is_sent_once_to_vtop_only():
    p = new_portal()
    p.start()
    p.login(USER, PASSWORD, CAPTCHA)
    posts = [(path, d) for m, path, d in FakeVTOP.received if path == "/vtop/login" and m == "POST"]
    assert posts == [("/vtop/login", {"_csrf": "c2-secret", "username": USER, "password": PASSWORD, "captchaStr": CAPTCHA})]
    # the password appears nowhere else it was sent
    assert not any(PASSWORD in str(d) for m, path, d in FakeVTOP.received if path != "/vtop/login")


def test_wrong_captcha_then_wrong_password():
    p = new_portal()
    p.start()
    with pytest.raises(portal.PortalError) as e1:
        p.login(USER, PASSWORD, "ZZZZ")
    assert e1.value.kind == "captcha"
    p.start()
    with pytest.raises(portal.PortalError) as e2:
        p.login(USER, "nope-nope-nope", CAPTCHA)
    assert e2.value.kind == "credentials"


def test_recaptcha_stops_before_any_login():
    FakeVTOP.mode = "recaptcha"
    p = new_portal()
    with pytest.raises(portal.PortalError) as e:
        p.start()
    assert e.value.kind == "challenge" and "not a robot" in str(e.value)
    assert not any(path == "/vtop/login" and m == "POST" for m, path, d in FakeVTOP.received)


def test_picture_captcha_used_when_offered_with_a_challenge_script():
    FakeVTOP.mode = "both"
    p = new_portal()
    s = p.start()
    assert s["captcha"] == PNG
    p.login(USER, PASSWORD, CAPTCHA)   # does not raise


def test_vtop_down_is_unavailable():
    FakeVTOP.mode = "down"
    with pytest.raises(portal.PortalError) as e:
        new_portal().start()
    assert e.value.kind == "unavailable"


def test_unexpected_layout_reports_structure_only():
    FakeVTOP.mode = "odd"
    with pytest.raises(portal.PortalError) as e:
        new_portal().start()
    assert e.value.kind == "layout"
    steps = [s["step"] for s in e.value.diag]
    assert steps == ["open", "prelogin", "login-page"]
    assert all("c1-secret" not in str(s) and "sid-" not in str(s) for s in e.value.diag)


def test_session_expiry_mid_fetch():
    p = new_portal()
    p.start()
    p.login(USER, PASSWORD, CAPTCHA)
    FakeVTOP.logged_in.clear()
    with pytest.raises(portal.PortalError) as e:
        p.fetch(portal.pages()[1])  # attendance
    assert e.value.kind == "expired"


# --------------------------------------------------------------- the on-device command
def _answers(monkeypatch, captcha=CAPTCHA, username=None):
    replies = iter([x for x in ([] if username else [USER]) + [captcha]])
    monkeypatch.setattr("builtins.input", lambda *a: next(replies))
    monkeypatch.setattr("getpass.getpass", lambda *a: PASSWORD)


def test_vtop_pull_imports_and_never_stores_the_password(monkeypatch, linked, tmp_path):
    _answers(monkeypatch)
    out = io.StringIO()
    call_command("vtop_pull", "--user", "demo", "--apply-safe", "--captcha-out", str(tmp_path / "c.png"), stdout=out, stderr=out)
    assert sm.Attendance.objects.filter(user=linked).count() == 3
    assert sm.Course.objects.filter(user=linked, code="MEE1001", source="vtop").exists()
    assert sm.GradeRecord.objects.filter(user=linked, grade="A").exists()
    assert sm.CalendarEvent.objects.filter(user=linked, kind="class", source="vtop").count() == 4
    assert FakeVTOP.logouts == 1
    # the password is in no record Sanctum stored
    blob = "".join(i.message or "" for i in sm.VtopImport.objects.all()) + out.getvalue()
    assert PASSWORD not in blob
    assert set(sm.VtopImport.objects.values_list("origin", flat=True)) == {"device"}


def test_vtop_pull_without_apply_safe_stages_for_review(monkeypatch, linked, tmp_path):
    _answers(monkeypatch)
    call_command("vtop_pull", "--user", "demo", "--captcha-out", str(tmp_path / "c.png"), stdout=io.StringIO(), stderr=io.StringIO())
    assert not sm.Attendance.objects.exists()
    assert sm.VtopImport.objects.filter(status="preview").exists()


def test_vtop_pull_stops_on_recaptcha(monkeypatch, linked, tmp_path):
    FakeVTOP.mode = "recaptcha"
    _answers(monkeypatch)
    from django.core.management.base import CommandError
    with pytest.raises(CommandError):
        call_command("vtop_pull", "--user", "demo", "--captcha-out", str(tmp_path / "c.png"), stdout=io.StringIO(), stderr=io.StringIO())
    assert not sm.Attendance.objects.exists()


def test_vtop_pull_needs_consent(monkeypatch, tmp_path):
    call_command("seed_demo", password="seed-test-password-123")
    from django.core.management.base import CommandError
    with pytest.raises(CommandError):
        call_command("vtop_pull", "--user", "demo", "--captcha-out", str(tmp_path / "c.png"), stdout=io.StringIO(), stderr=io.StringIO())


def test_vtop_pull_retries_a_mistyped_captcha(monkeypatch, linked, tmp_path):
    replies = iter([USER, "WRONG", CAPTCHA])   # first captcha wrong, then correct
    monkeypatch.setattr("builtins.input", lambda *a: next(replies))
    monkeypatch.setattr("getpass.getpass", lambda *a: PASSWORD)
    call_command("vtop_pull", "--user", "demo", "--apply-safe", "--captcha-out", str(tmp_path / "c.png"), stdout=io.StringIO(), stderr=io.StringIO())
    assert sm.Attendance.objects.filter(user=linked).count() == 3


def _gp(passphrase):
    def inner(prompt=""):
        return passphrase if ("passphrase" in prompt.lower() or "unlock" in prompt.lower()) else PASSWORD
    return inner


def test_vault_roundtrip_and_wrong_passphrase(tmp_path):
    from sanctum.vtop import vault
    path = tmp_path / "v.enc"
    vault.save({"username": USER, "password": PASSWORD}, "lock-phrase-9", path)
    assert vault.exists(path)
    # on disk it is ciphertext, not the secrets
    blob = path.read_text()
    assert PASSWORD not in blob and USER not in blob
    assert oct(path.stat().st_mode)[-3:] == "600"
    assert vault.load("lock-phrase-9", path) == {"username": USER, "password": PASSWORD}
    with pytest.raises(vault.VaultError):
        vault.load("wrong-phrase", path)
    assert vault.forget(path) is True
    assert not vault.exists(path)
    assert vault.forget(path) is False


def test_vtop_pull_saves_and_reuses_an_encrypted_login(monkeypatch, linked, tmp_path):
    from sanctum.vtop import vault
    vpath = tmp_path / "vault.enc"
    # first run: type username + captcha, password & passphrase via getpass, and --save
    replies = iter([USER, CAPTCHA])
    monkeypatch.setattr("builtins.input", lambda *a: next(replies))
    monkeypatch.setattr("getpass.getpass", _gp("lock-phrase-9"))
    call_command("vtop_pull", "--user", "demo", "--apply-safe", "--save", "--vault", str(vpath),
                 "--captcha-out", str(tmp_path / "c.png"), stdout=io.StringIO(), stderr=io.StringIO())
    assert vault.exists(vpath)
    assert sm.Attendance.objects.filter(user=linked).count() == 3

    # second run: ONLY the passphrase + captcha. If it tried to read a username, the captcha
    # would be consumed and login would fail — so this proves the login came from the vault.
    FakeVTOP.reset()
    replies2 = iter([CAPTCHA])
    monkeypatch.setattr("builtins.input", lambda *a: next(replies2))
    monkeypatch.setattr("getpass.getpass", _gp("lock-phrase-9"))
    out = io.StringIO()
    call_command("vtop_pull", "--user", "demo", "--apply-safe", "--vault", str(vpath),
                 "--captcha-out", str(tmp_path / "c.png"), stdout=out, stderr=out)
    assert FakeVTOP.logouts == 1
    assert PASSWORD not in out.getvalue()


def test_vtop_pull_forget_erases_the_saved_login(monkeypatch, linked, tmp_path):
    from sanctum.vtop import vault
    vpath = tmp_path / "vault.enc"
    vault.save({"username": USER, "password": PASSWORD}, "lock-phrase-9", vpath)
    out = io.StringIO()
    call_command("vtop_pull", "--forget", "--vault", str(vpath), stdout=out, stderr=out)
    assert not vault.exists(vpath)
    assert FakeVTOP.logouts == 0  # --forget never contacts VTOP


def test_website_has_no_vtop_login_endpoint(client, linked):
    client.force_login(linked)
    from django.urls import NoReverseMatch, reverse
    for name in ("vtop_signin_start", "vtop_signin_login", "vtop_signin_fetch", "vtop_signin_finish"):
        with pytest.raises(NoReverseMatch):
            reverse(name)
    # the import page never asks for a VTOP password
    html = client.get(reverse("vtop_capture")).content.decode()
    assert 'type="password"' not in html and "username and password" in html.lower()
