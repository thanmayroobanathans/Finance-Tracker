"""VTOP capture pipeline.

The HTML below is SYNTHETIC: written to resemble the kinds of tables a student portal shows (header
words, nested marks tables, a timetable grid, extra personal columns). It is not copied from VTOP,
which could not be inspected from the build environment. Recognition is by header words, so these
tests check that behaviour rather than any particular page layout.
"""
import datetime as dt
import json
from decimal import Decimal

import pytest
from django.core.management import call_command
from django.urls import reverse
from django.utils import timezone

from core import models as cm
from sanctum import engine, models as sm
from sanctum.vtop import schema, sync
from sanctum.vtop.tables import from_html, from_text

pytestmark = pytest.mark.django_db
TODAY = dt.date(2026, 3, 18)

ATTENDANCE_HTML = """
<html><head><script>var secret='ignore me';</script></head><body>
<h3>Attendance</h3>
<table class="any-layout">
 <tr><th>Sl.No.</th><th>Course Code</th><th>Course Title</th><th>Course Type</th><th>Faculty</th><th>Registration Number</th>
     <th>Attended Classes</th><th>Total Classes</th><th>Attendance Percentage</th></tr>
 <tr><td>1</td><td>MAT1001</td><td>Calculus</td><td>ETH</td><td>Dr. A</td><td>25BME0001</td><td>30</td><td>36</td><td>84%</td></tr>
 <tr><td>2</td><td>PHY1001</td><td>Physics</td><td>ETH</td><td>Dr. B</td><td>25BME0001</td><td>20</td><td>30</td><td>67%</td></tr>
 <tr><td>3</td><td>PHY1001</td><td>Physics</td><td>ELA</td><td>Dr. B</td><td>25BME0001</td><td>9</td><td>10</td><td>90%</td></tr>
 <tr><td>4</td><td>MEE1001</td><td>Thermo</td><td>TH</td><td>Dr. C</td><td>25BME0001</td><td>40</td><td>30</td><td>133%</td></tr>
</table></body></html>"""

MARKS_HTML = """
<table><tr><th>Sl.No.</th><th>Class Nbr</th><th>Course Code</th><th>Course Title</th></tr>
<tr><td>1</td><td>VL2025</td><td>MEE1001</td><td>Engineering Thermodynamics</td></tr>
<tr><td colspan="4"><table>
  <tr><th>Sl.No.</th><th>Mark Title</th><th>Max. Mark</th><th>Weightage %</th><th>Status</th><th>Scored Mark</th><th>Weightage Mark</th></tr>
  <tr><td>1</td><td>Continuous Assessment Test - I</td><td>50</td><td>15</td><td>Present</td><td>41</td><td>12.3</td></tr>
  <tr><td>2</td><td>Quiz 1</td><td>10</td><td>5</td><td>Present</td><td>8</td><td>4</td></tr>
</table></td></tr></table>"""

EXAMS_HTML = """
<table><tr><th>S.No.</th><th>Course Code</th><th>Course Title</th><th>Exam Date</th><th>Exam Session</th><th>Venue</th><th>Seat No.</th></tr>
<tr><td colspan="7">CAT2</td></tr>
<tr><td>1</td><td>MEE1001</td><td>Engineering Thermodynamics</td><td>21-Mar-2026</td><td>FN</td><td>SJT 402</td><td>17</td></tr>
<tr><td colspan="7">FAT</td></tr>
<tr><td>2</td><td>MAT1001</td><td>Calculus</td><td>02-May-2026</td><td>09:30 AM</td><td>TT 101</td><td>4</td></tr>
</table>"""

TIMETABLE_HTML = """
<table>
<tr><td>THEORY</td><td>Start</td><td>08:00</td><td>08:55</td><td>09:50</td><td>10:45</td></tr>
<tr><td>THEORY</td><td>End</td><td>08:50</td><td>09:45</td><td>10:40</td><td>11:35</td></tr>
<tr><td>MON</td><td>THEORY</td><td>A1-MAT1001-ETH-SJT402-ALL</td><td>F1</td><td>D1-MEE1001-TH-TT301-ALL</td><td>TB1</td></tr>
<tr><td>TUE</td><td>THEORY</td><td>B1</td><td>G1-PHY1001-ETH-SJT301-ALL</td><td>E1</td><td>TC1</td></tr>
<tr><td>WED</td><td>THEORY</td><td>C1</td><td>A1-MAT1001-ETH-SJT402-ALL</td><td>F1</td><td>TD1</td></tr>
</table>"""

COURSES_TSV = ("Sl.No\tCourse Code\tCourse Title\tCourse Type\tCredits\tSlot\tVenue\tFaculty Details\n"
               "1\tMAT1001\tCalculus for Engineers\tETH\t4\tA1+TA1\tSJT402\tDR A - SAS\n"
               "2\tMAT1001\tCalculus for Engineers\tELA\t1\tL31+L32\tSJT-LAB\tDR A - SAS\n"
               "3\tMEE1001\tEngineering Thermodynamics\tTH\t3\tD1\tTT301\tDR C - SMEC\n")


@pytest.fixture
def user(client):
    call_command("seed_demo", password="seed-test-password-123")
    u = cm.User.objects.get(username="demo")
    sm.Profile.objects.update_or_create(user=u, defaults={"onboarded": True})
    client.force_login(u)
    return u


@pytest.fixture
def linked(user):
    sm.VtopLink.objects.create(user=user)
    return user


def cap(html, only=None, code=None):
    return schema.capture(from_html(html) if "<" in html else from_text(html), TODAY, only=only, course_code=code)


# ---------------------------------------------------------------- reading tables
def test_tables_skip_scripts_and_expand_colspan():
    t = from_html('<script>x</script><table><tr><th colspan="2">AB</th><td>c</td></tr><tr><td>1</td><td><input readonly value="7"></td></tr></table>')
    assert t[0].rows == [["AB", "AB", "c"], ["1", "7"]]


def test_nested_table_context_carries_course_code():
    tables = from_html(MARKS_HTML)
    inner = tables[1]
    assert "MEE1001" in inner.context and inner.rows[0][1] == "Mark Title"


def test_text_paste_tsv_and_csv():
    assert from_text("A\tB\n1\t2")[0].rows == [["A", "B"], ["1", "2"]]
    assert from_text('A,B\n"x, y",2')[0].rows == [["A", "B"], ["x, y", "2"]]


# ---------------------------------------------------------------- recognition and validation
def test_attendance_recognised_validated_and_minimised():
    c = cap(ATTENDANCE_HTML)
    ex = c.found["attendance"]
    assert [(r["code"], r["component"], r["attended"], r["total"]) for r in ex.rows] == [
        ("MAT1001", "ETH", 30, 36), ("PHY1001", "ETH", 20, 30), ("PHY1001", "ELA", 9, 10)]
    assert len(ex.rejected) == 1 and "impossible" in ex.rejected[0]          # 40 of 30 rejected
    assert all("25BME0001" not in json.dumps(r) and "Dr." not in json.dumps(r) for r in ex.rows)  # extra columns dropped


def test_marks_take_code_from_the_surrounding_course_row():
    rows = cap(MARKS_HTML).found["marks"].rows
    assert {r["code"] for r in rows} == {"MEE1001"}
    assert rows[0] == {"code": "MEE1001", "title": "Continuous Assessment Test - I", "max": "50", "scored": "41", "weight": "15"}


def test_marks_without_any_code_need_a_course_choice():
    html = "<table><tr><th>Mark Title</th><th>Max. Mark</th><th>Scored Mark</th></tr><tr><td>Quiz</td><td>10</td><td>9</td></tr></table>"
    assert cap(html).found["marks"].rows == []
    assert cap(html, code="MAT1001").found["marks"].rows[0]["code"] == "MAT1001"


def test_exam_groups_dates_and_sessions():
    rows = cap(EXAMS_HTML).found["exams"].rows
    assert [(r["code"], r["exam"], r["date"], r["session"]) for r in rows] == [
        ("MEE1001", "CAT2", "2026-03-21", "FN"), ("MAT1001", "FAT", "2026-05-02", "09:30 AM")]
    assert all("seat" not in k for r in rows for k in r)


def test_timetable_grid():
    rows = cap(TIMETABLE_HTML).found["timetable"].rows
    got = {(r["code"], r["weekday"], r["start"], r["venue"]) for r in rows}
    assert got == {("MAT1001", 0, "08:00", "SJT402"), ("MEE1001", 0, "09:50", "TT301"),
                   ("PHY1001", 1, "08:55", "SJT301"), ("MAT1001", 2, "08:55", "SJT402")}


def test_course_registration_paste():
    rows = cap(COURSES_TSV).found["courses"].rows
    assert len(rows) == 3 and rows[0]["faculty"] == "DR A" and rows[0]["slot"] == "A1+TA1"


def test_dates_in_many_formats_and_sanity():
    for s in ("21-Mar-2026", "21-03-2026", "2026-03-21", "21/03/2026", "21 Mar 2026", "21-MAR-2026"):
        assert schema.parse_date(s) == dt.date(2026, 3, 21), s
    html = "<table><tr><th>Course Code</th><th>Exam Date</th></tr><tr><td>MAT1001</td><td>01-Jan-1990</td></tr></table>"
    assert cap(html).found["exams"].rejected


def test_unrelated_tables_are_ignored():
    c = cap("<table><tr><th>Name</th><th>Father's Name</th></tr><tr><td>X</td><td>Y</td></tr></table>")
    assert c.found == {} and c.tables_seen == 1


# ---------------------------------------------------------------- attendance maths
@pytest.mark.parametrize("att,total", [(30, 36), (20, 30), (0, 0), (75, 100), (3, 4), (0, 5), (100, 100)])
def test_can_miss_and_must_attend_are_exact(att, total):
    t = Decimal("0.75")
    k = sync.can_miss(att, total, t)
    if total:
        assert Decimal(att) / (total + k) >= t or att / total < 0.75
        assert Decimal(att) / (total + k + 1) < t
    n = sync.must_attend(att, total, t)
    if total:
        assert Decimal(att + n) / (total + n) >= t
        assert n == 0 or Decimal(att + n - 1) / (total + n - 1) < t


# ---------------------------------------------------------------- staging, preview, apply
def test_stage_needs_consent_and_respects_scopes(user):
    with pytest.raises(PermissionError):
        sync.stage(user, cap(ATTENDANCE_HTML), "paste")
    sm.VtopLink.objects.create(user=user, scopes=["marks"])
    made = sync.stage(user, cap(ATTENDANCE_HTML), "paste")
    assert made[0].status == "failed" and made[0].rows == [] and "not allowed" in made[0].message


def test_preview_changes_nothing_then_apply_and_reapply_is_idempotent(linked):
    imp = sync.stage(linked, cap(ATTENDANCE_HTML), "paste")[0]
    assert imp.counts == {"create": 3, "update": 0, "same": 0, "conflict": 0}
    assert not sm.Attendance.objects.exists() and not sm.Course.objects.filter(code="PHY1001").exists()
    sync.apply_import(imp, {})
    assert sm.Attendance.objects.count() == 3 and imp.rows == [] and imp.status == "applied"
    phy = sm.Course.objects.get(user=linked, code="PHY1001")
    assert phy.source == "vtop"
    again = sync.stage(linked, cap(ATTENDANCE_HTML), "paste")[0]
    assert again.counts["same"] == 3 and again.counts["create"] == 0
    with pytest.raises(ValueError):
        sync.apply_import(imp, {})


def test_attendance_change_is_an_update_and_builds_history(linked):
    sync.apply_import(sync.stage(linked, cap(ATTENDANCE_HTML), "paste")[0], {})
    later = ATTENDANCE_HTML.replace("<td>30</td><td>36</td><td>84%</td>", "<td>31</td><td>38</td><td>82%</td>")
    imp = sync.stage(linked, cap(later), "paste")[0]
    assert imp.counts["update"] == 1
    sync.apply_import(imp, {})
    mat = sm.Course.objects.get(user=linked, code="MAT1001")
    hist = sync.attendance_trend(linked, mat, "ETH")
    assert [(h.attended, h.total) for h in hist] == [(30, 36), (31, 38)]


def test_conflict_with_user_entry_keep_mine_or_take_vtop(linked):
    c = sm.Course.objects.create(user=linked, code="MEE1001", name="Thermo (my notes)")
    mine = sm.Assessment.objects.create(user=linked, course=c, title="Quiz 1", max_marks=10, scored=Decimal(7), weight=5)
    imp = sync.stage(linked, cap(MARKS_HTML, only="marks"), "paste")[0]
    assert imp.counts["conflict"] == 1 and imp.counts["create"] == 1
    plan = sync.run(linked, "marks", imp.rows, dry=True)
    key = next(ch.key for ch in plan.changes if ch.action == "conflict")
    sync.apply_import(imp, {key: "mine"})
    mine.refresh_from_db()
    assert mine.scored == 7 and mine.source == "user"
    imp2 = sync.stage(linked, cap(MARKS_HTML, only="marks"), "paste")[0]
    sync.apply_import(imp2, {key: "vtop"})
    mine.refresh_from_db()
    assert mine.scored == 8 and mine.source == "vtop"
    assert c.name == "Thermo (my notes)"  # course name untouched by a marks import


def test_exams_land_in_assessments_and_calendar(client, linked):
    sync.apply_import(sync.stage(linked, cap(EXAMS_HTML), "paste")[0], {})
    a = sm.Assessment.objects.get(user=linked, title="CAT 2")
    assert a.due_on == dt.date(2026, 3, 21) and a.session == "FN" and a.kind == "cat"
    html = client.get(reverse("calendar") + "?m=2026-3&d=2026-03-21").content.decode()
    assert "CAT 2" in html


def test_timetable_becomes_weekly_classes(linked):
    sync.apply_import(sync.stage(linked, cap(TIMETABLE_HTML), "paste")[0], {})
    mon = [e for e in engine.events_on(linked, dt.date(2026, 3, 16)) if e.kind == "class"]
    assert [(e.starts_at.strftime("%H:%M"), e.location) for e in mon] == [("08:00", "SJT402"), ("09:50", "TT301")]
    assert all(e.source == "vtop" for e in mon)


def test_assignments_create_linked_tasks_once(linked):
    html = ("<table><tr><th>Course Code</th><th>Assignment Title</th><th>Due Date</th></tr>"
            "<tr><td>MEE1001</td><td>DA 1: Steam tables</td><td>25-03-2026</td></tr></table>")
    for _ in range(2):
        sync.apply_import(sync.stage(linked, cap(html), "paste")[0], {})
    t = sm.Task.objects.get(user=linked, source="vtop")
    assert t.due_on == dt.date(2026, 3, 25) and t.course.code == "MEE1001" and t.weight == 1
    linked.vtop.tasks_from_assignments = False
    linked.vtop.save()
    html2 = html.replace("DA 1: Steam tables", "DA 2")
    sync.apply_import(sync.stage(linked, cap(html2), "paste")[0], {})
    assert sm.Task.objects.filter(user=linked, source="vtop").count() == 1


def test_courses_merge_components(linked):
    sync.apply_import(sync.stage(linked, cap(COURSES_TSV), "paste")[0], {})
    mat = sm.Course.objects.get(user=linked, code="MAT1001")
    assert mat.kind == "embedded" and mat.credits == 4 and mat.slot == "A1+TA1+L31+L32"[:20] and mat.faculty == "DR A"


def test_rate_limit(linked, monkeypatch):
    monkeypatch.setattr(sync, "RATE_MAX", 2)
    sync.stage(linked, cap(ATTENDANCE_HTML), "paste")
    sync.stage(linked, cap(ATTENDANCE_HTML), "paste")
    with pytest.raises(sync.RateLimited):
        sync.stage(linked, cap(ATTENDANCE_HTML), "paste")


def test_health_and_freshness(linked):
    assert sync.health(linked)["state"] == "waiting"
    sync.apply_import(sync.stage(linked, cap(ATTENDANCE_HTML), "paste")[0], {})
    f = {x["category"]: x["state"] for x in sync.freshness(linked)}
    assert f["attendance"] == "fresh" and f["marks"] == "never"
    sm.VtopImport.objects.filter(user=linked).update(applied_at=timezone.now() - dt.timedelta(days=20))
    assert {x["category"]: x["state"] for x in sync.freshness(linked)}["attendance"] == "stale"
    assert sync.health(linked)["state"] == "attention"


# ---------------------------------------------------------------- planning
def test_study_plan_suggestion_and_idempotent_tasks(linked):
    on = engine.today()
    c = sm.Course.objects.create(user=linked, code="MEE1001", name="Thermo")
    a = sm.Assessment.objects.create(user=linked, course=c, title="FAT", kind="fat", due_on=on + dt.timedelta(days=8), weight=40)
    s = next(x for x in sync.study_suggestions(linked, on) if x["a"] == a)
    assert all(on <= d < a.due_on for d in s["dates"]) and 25 <= s["minutes"] <= 120
    n = sync.add_study_plan(linked, a, on)
    assert n == len(s["dates"]) and sync.add_study_plan(linked, a, on) == 0
    load = sync.workload(linked, on)
    assert sum(v["prep"] for v in load.values()) == pytest.approx(10)


# ---------------------------------------------------------------- views
def test_vtop_pages(client, user):
    assert client.get(reverse("vtop"))["Location"] == reverse("vtop_connect")
    html = client.get(reverse("vtop_connect")).content.decode()
    assert "never receives your VTOP password" in html
    client.post(reverse("vtop_connect"), {"scopes": ["attendance", "marks", "timetable", "exams"]})
    assert user.vtop.scopes == ["attendance", "marks", "timetable", "exams"]
    for name in ("vtop", "vtop_capture", "vtop_imports", "vtop_settings", "vtop_receive"):
        assert client.get(reverse(name)).status_code == 200, name
    page = client.get(reverse("vtop_capture")).content.decode()
    assert "javascript:" in page and "vtop_connect --user demo" in page


def test_paste_flow_preview_then_apply(client, linked):
    r = client.post(reverse("vtop_capture"), {"text": COURSES_TSV})
    imp = sm.VtopImport.objects.get(user=linked)
    assert r["Location"] == reverse("vtop_import", args=[imp.pk]) and not sm.Course.objects.filter(code="MEE1001").exists()
    assert "MEE1001" in client.get(r["Location"]).content.decode()
    client.post(r["Location"], {"action": "apply"})
    assert sm.Course.objects.filter(user=linked, code="MEE1001", source="vtop").exists()
    assert "Healthy" in client.get(reverse("vtop")).content.decode()


def test_paste_of_nothing_useful_never_claims_success(client, linked):
    r = client.post(reverse("vtop_capture"), {"text": "Hello\tWorld\n1\t2"}, follow=True)
    assert "none looked like VTOP academic data" in r.content.decode()
    assert sm.VtopImport.objects.get().status == "failed"


def test_discard(client, linked):
    client.post(reverse("vtop_capture"), {"text": COURSES_TSV})
    imp = sm.VtopImport.objects.get()
    client.post(reverse("vtop_import", args=[imp.pk]), {"action": "discard"})
    imp.refresh_from_db()
    assert imp.status == "discarded" and imp.rows == [] and not sm.Course.objects.filter(code="MEE1001").exists()


def _payload(html):
    return {"kind": "sanctum-vtop-capture", "tables": [{"rows": t.rows, "context": t.context} for t in from_html(html)]}


def test_receive_endpoint_and_copy_fallback(client, linked):
    r = client.post(reverse("vtop_receive"), json.dumps(_payload(ATTENDANCE_HTML)), content_type="application/json")
    assert r.status_code == 200 and r.json()["ok"] and r.json()["imports"][0]["counts"]["create"] == 3
    r = client.post(reverse("vtop_receive"), json.dumps({"tables": []}), content_type="application/json")
    assert r.status_code == 400
    r = client.post(reverse("vtop_capture"), {"text": json.dumps(_payload(EXAMS_HTML))})
    assert sm.VtopImport.objects.filter(category="exams", status="preview").exists()


def test_receive_requires_login_and_consent(client, user):
    r = client.post(reverse("vtop_receive"), json.dumps(_payload(ATTENDANCE_HTML)), content_type="application/json")
    assert r.status_code == 403
    client.logout()
    assert client.get(reverse("vtop_receive")).status_code == 302


def test_receive_is_csrf_protected(linked):
    from django.test import Client
    c = Client(enforce_csrf_checks=True)
    c.force_login(linked)
    r = c.post(reverse("vtop_receive"), json.dumps(_payload(ATTENDANCE_HTML)), content_type="application/json")
    assert r.status_code == 403


def _thash(raw):
    import hashlib
    return hashlib.sha256(raw.encode()).hexdigest()


def test_app_token_import_applies_and_rejects_bad_keys(client, linked):
    link = sm.VtopLink.objects.get(user=linked)
    link.device_token_hash = _thash("secret-key-abc")
    link.save()
    url = reverse("vtop_receive_token")
    body = json.dumps(_payload(ATTENDANCE_HTML))
    assert client.post(url, body, content_type="application/json").status_code == 401            # no key
    assert client.post(url, body, content_type="application/json", HTTP_X_SANCTUM_TOKEN="nope").status_code == 401
    r = client.post(url, body, content_type="application/json", HTTP_X_SANCTUM_TOKEN="secret-key-abc")
    j = r.json()
    assert r.status_code == 200 and j["ok"] and j["applied"] == 3
    assert sm.Attendance.objects.filter(user=linked).count() == 3
    link.refresh_from_db()
    assert link.device_token_used is not None


def test_app_token_is_csrf_exempt_and_accepts_bearer(linked):
    from django.test import Client
    link = sm.VtopLink.objects.get(user=linked)
    link.device_token_hash = _thash("k2")
    link.save()
    c = Client(enforce_csrf_checks=True)  # no login, no CSRF token — the key is the auth
    r = c.post(reverse("vtop_receive_token"), json.dumps(_payload(EXAMS_HTML)),
               content_type="application/json", HTTP_AUTHORIZATION="Bearer k2")
    assert r.status_code == 200 and r.json()["ok"]


def test_app_token_generate_shows_once_and_revoke_clears(client, linked):
    r = client.post(reverse("vtop_settings"), {"action": "app_token"})
    assert r.status_code == 200
    link = sm.VtopLink.objects.get(user=linked)
    assert link.device_token_hash and link.device_token_created
    # a working key really was issued: a capture with it imports
    page = r.content.decode()
    import re
    m = re.search(r"Import key</p>\s*<pre class=\"code\"[^>]*>([^<]+)</pre>", page)
    assert m, "the one-time key should be shown on the page"
    raw = m.group(1).strip()
    assert client.post(reverse("vtop_receive_token"), json.dumps(_payload(ATTENDANCE_HTML)),
                       content_type="application/json", HTTP_X_SANCTUM_TOKEN=raw).json()["ok"]
    client.post(reverse("vtop_settings"), {"action": "app_revoke"})
    link.refresh_from_db()
    assert not link.device_token_hash
    assert client.post(reverse("vtop_receive_token"), json.dumps(_payload(ATTENDANCE_HTML)),
                       content_type="application/json", HTTP_X_SANCTUM_TOKEN=raw).status_code == 401


def test_dashboard_marks_provenance_and_projections(client, linked):
    sync.apply_import(sync.stage(linked, cap(ATTENDANCE_HTML), "paste")[0], {})
    html = client.get(reverse("vtop")).content.decode()
    assert "Confirm the attendance rule" in html and "can miss 4" not in html
    linked.vtop.threshold_confirmed = True
    linked.vtop.save()
    html = client.get(reverse("vtop")).content.decode()
    assert "attend the next 10" in html and "can miss 4" in html     # 20/30 needs 10; 30/36 may miss 4
    assert 'class="src vtop"' in html and 'class="src est"' in html
    assert "attendance under 75%" in client.get(reverse("notifications")).content.decode()
    assert "Classes and attendance" in client.get(reverse("sanctuary")).content.decode()


def test_mentor_knows_attendance(linked):
    sync.apply_import(sync.stage(linked, cap(ATTENDANCE_HTML), "paste")[0], {})
    assert "20/30" in engine.mentor_reply(linked, "can I bunk tomorrow?")


def test_disconnect_keep_or_erase(client, linked):
    mine = sm.Task.objects.create(user=linked, title="my own task")
    sync.apply_import(sync.stage(linked, cap(ATTENDANCE_HTML), "paste")[0], {})
    client.post(reverse("vtop_disconnect"), {"erase": "1"})
    assert not sm.VtopLink.objects.exists() and not sm.Attendance.objects.exists() and not sm.VtopImport.objects.exists()
    assert sm.Task.objects.filter(pk=mine.pk).exists()


def test_backup_includes_vtop_records(linked):
    from sanctum import backup
    sync.apply_import(sync.stage(linked, cap(ATTENDANCE_HTML), "paste")[0], {})
    data = backup.export_all(linked)
    assert len(data["sanctum"]["attendance"]) == 3
    backup.restore_sanctum(linked, json.loads(backup.to_json(data)))
    assert sm.Attendance.objects.filter(user=linked).count() == 3


# ---------------------------------------------------------------- companion (real headless Chromium, synthetic pages)
def _chrome():
    pytest.importorskip("playwright.sync_api")
    import glob
    exe = sorted(glob.glob("/opt/pw-browsers/chromium-*/chrome-linux*/chrome"))
    return {"executable_path": exe[-1]} if exe else {}


def test_companion_session_detection_and_capture():
    kw = _chrome()
    from playwright.sync_api import sync_playwright
    from sanctum.vtop.companion import Companion
    with sync_playwright() as p:
        b = p.chromium.launch(**kw)
        page = b.new_page()
        page.set_content('<form><input name="username"><input type="password"><img id="captchaImg" alt="captcha" width="80" height="20"></form>')
        comp = Companion(page, TODAY, ["attendance", "marks"])
        assert comp.session_state() == "login" and comp.captcha_visible
        page.set_content('<a href="#">Logout</a>' + ATTENDANCE_HTML)
        assert comp.session_state() == "authenticated"
        assert comp.scan() == {"attendance": 3}
        assert comp.scan() == {}                     # same page, nothing new
        page.set_content('<a href="#">Logout</a>' + EXAMS_HTML)  # exams not allowed
        assert comp.scan() == {} and "exams" not in comp.cap.found
        page.set_content('<a href="#" onclick="this.textContent=\'done\'">Logout</a>')
        assert comp.logout() and page.inner_text("a") == "done"
        b.close()


def test_companion_reads_tables_inside_frames():
    kw = _chrome()
    from playwright.sync_api import sync_playwright
    from sanctum.vtop.companion import Companion
    with sync_playwright() as p:
        b = p.chromium.launch(**kw)
        page = b.new_page()
        page.set_content('<a>Logout</a><iframe srcdoc="' + MARKS_HTML.replace('"', "&quot;") + '"></iframe>')
        page.wait_for_timeout(300)
        comp = Companion(page, TODAY, ["marks"])
        assert comp.scan() == {"marks": 2}
        b.close()
