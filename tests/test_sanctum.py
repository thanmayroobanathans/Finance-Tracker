"""Sanctum modules: pages render, the maths is right, data stays private, backup round-trips."""
import datetime as dt
import json
from decimal import Decimal

import pytest
from django.core.management import call_command
from django.urls import reverse
from django.utils import timezone

from core import models as cm
from sanctum import backup, engine, grades, models as sm, revision, wisdom
from sanctum.views import ambition_progress

pytestmark = pytest.mark.django_db
TODAY = dt.date(2026, 3, 18)


@pytest.fixture
def user(client):
    call_command("seed_demo", password="seed-test-password-123")
    u = cm.User.objects.get(username="demo")
    sm.Profile.objects.update_or_create(user=u, defaults={"onboarded": True, "display_name": "Arjun"})
    client.force_login(u)
    return u


def course(user, **kw):
    return sm.Course.objects.create(user=user, name=kw.pop("name", "Thermodynamics"), code="MEE1001", **kw)


# ---------------------------------------------------------------- pages
STATIC_PAGES = ["sanctuary", "vidya", "revise", "course_add", "tasks", "week", "focus", "calendar", "practices", "urges",
                "ambitions", "ambition_add", "reflect", "mentor", "insight", "notifications", "wealth", "budget", "learn",
                "profile_settings", "data", "settings", "home"]


@pytest.mark.parametrize("name", STATIC_PAGES)
def test_pages_render_for_a_new_user(client, user, name):
    r = client.get(reverse(name))
    assert r.status_code == 200, name


@pytest.mark.parametrize("name", STATIC_PAGES)
def test_pages_need_login(client, name):
    r = client.get(reverse(name))
    assert r.status_code == 302 and reverse("login") in r["Location"]


def test_public_pages(client):
    assert client.get(reverse("welcome")).status_code == 200
    assert client.get(reverse("manifest")).json()["short_name"] == "Sanctum"
    assert client.get(reverse("offline")).status_code == 200
    sw = client.get(reverse("sw"))
    assert sw.status_code == 200 and "Service-Worker-Allowed" in sw and b"fetch" in sw.content
    assert client.get("/no/such/page/").status_code == 404


def test_welcome_redirects_signed_in_users(client, user):
    assert client.get(reverse("welcome")).status_code == 302


def test_unonboarded_user_is_sent_to_begin_then_enters(client, user):
    sm.Profile.objects.filter(user=user).update(onboarded=False)
    assert client.get(reverse("sanctuary"))["Location"] == reverse("begin")
    r = client.post(reverse("begin"), {"display_name": "Arjun", "semester": 1, "intention": "Build well",
                                       "daily_focus_target_min": 90})
    assert r.status_code == 302 and "entered=1" in r["Location"]
    html = client.get(reverse("sanctuary") + "?entered=1").content.decode()
    assert "gate" in html and "Arjun" in html


def test_sanctuary_has_the_whole_experience(client, user):
    html = client.get(reverse("sanctuary")).content.decode()
    for text in ("Good ", "Focus today", "Safe to spend today", "The day's three", "Practices", "आश्रय", "tabs"):
        assert text in html


# ---------------------------------------------------------------- grades
def A(weight, scored, max_marks=100):
    return sm.Assessment(title="x", weight=Decimal(weight), scored=None if scored is None else Decimal(scored), max_marks=Decimal(max_marks))


def test_standing_with_partial_marks():
    st = grades.standing([A(20, 40, 50), A(20, 30, 50), A(60, None)], 80)
    assert st.graded_weight == 40 and st.earned == Decimal(28)       # 16 + 12
    assert st.current_percent == Decimal(70)
    assert st.remaining_weight == 60
    assert st.needed_percent.quantize(Decimal("0.01")) == Decimal("86.67")  # (80-28)/60
    assert st.reachable is True and st.projected_percent == Decimal(70)


def test_target_out_of_reach_is_flagged():
    st = grades.standing([A(80, 20)], 90)    # 16 earned, 20 left, needs 74/20 = 370%
    assert st.reachable is False and st.needed_percent > 100


def test_unlisted_weight_counts_as_remaining():
    st = grades.standing([A(30, 30)], 80)
    assert st.remaining_weight == 70 and st.weights_declared == 30


def test_nothing_graded():
    st = grades.standing([A(30, None)], 80)
    assert st.current_percent is None and st.projected_percent is None
    assert grades.band(None) == "—" and grades.band(Decimal(92)) == "S" and grades.band(Decimal(35)) == "F"
    assert grades.gpa_estimate([(4, Decimal(85)), (2, Decimal(65)), (3, None)]) == Decimal(4 * 9 + 2 * 7) / 6


# ---------------------------------------------------------------- revision
def test_revision_ladder_grows_and_resets():
    t = sm.Topic(confidence=1, interval_days=0)
    seen = []
    for _ in range(7):
        t.interval_days, t.confidence, nxt = revision.next_step(t, True, TODAY)
        seen.append(t.interval_days)
    assert seen == [1, 3, 7, 14, 30, 60, 60] and t.confidence == 5
    t.interval_days, t.confidence, nxt = revision.next_step(t, False, TODAY)
    assert (t.interval_days, t.confidence, nxt) == (1, 4, TODAY + dt.timedelta(days=1))


def test_topic_review_view(client, user):
    c = course(user)
    t = sm.Topic.objects.create(user=user, course=c, title="Entropy", next_review_on=engine.today())
    client.post(reverse("topic_review", args=[t.pk]), {"recalled": "1"})
    t.refresh_from_db()
    assert t.interval_days == 1 and t.next_review_on == engine.today() + dt.timedelta(days=1)


def test_assessment_score_validates(client, user):
    a = sm.Assessment.objects.create(user=user, course=course(user), title="CAT 1", weight=15, max_marks=50)
    client.post(reverse("assessment_score", args=[a.pk]), {"scored": "60"})
    a.refresh_from_db(); assert a.scored is None
    client.post(reverse("assessment_score", args=[a.pk]), {"scored": "41.5"})
    a.refresh_from_db(); assert a.scored == Decimal("41.5")
    html = client.get(reverse("course_detail", args=[a.course_id])).content.decode()
    assert "Projected" in html and "83%" in html


# ---------------------------------------------------------------- practices
def make_practice(user, per_week=7, started=TODAY - dt.timedelta(days=40)):
    return sm.Practice.objects.create(user=user, name="Morning run", per_week=per_week, started_on=started)


def log(p, *days):
    for d in days:
        sm.PracticeLog.objects.create(practice=p, day=d)


def test_run_counts_back_from_today_or_yesterday(user):
    p = make_practice(user)
    d = lambda n: TODAY - dt.timedelta(days=n)
    log(p, d(1), d(2), d(3), d(5))
    s = engine.practice_stats(p, TODAY)
    assert s.run == 3 and not s.done_today and not s.missed_twice
    log(p, TODAY)
    assert engine.practice_stats(p, TODAY).run == 4


def test_never_miss_twice(user):
    p = make_practice(user)
    log(p, TODAY - dt.timedelta(days=4))
    assert engine.practice_stats(p, TODAY).missed_twice is True
    p2 = make_practice(user, started=TODAY - dt.timedelta(days=1))
    assert engine.practice_stats(p2, TODAY).missed_twice is False   # too new to have missed twice


def test_consistency_is_forgiving_and_capped(user):
    p = make_practice(user, per_week=3)
    log(p, *[TODAY - dt.timedelta(days=i) for i in range(0, 28, 2)])  # 14 days of 28
    assert engine.practice_stats(p, TODAY).consistency == 100        # 14 >= 3/week * 4 weeks (12)


def test_toggle_is_idempotent_per_day(client, user):
    p = make_practice(user)
    client.post(reverse("practice_toggle", args=[p.pk]))
    assert p.logs.count() == 1
    client.post(reverse("practice_toggle", args=[p.pk]))
    assert p.logs.count() == 0


# ---------------------------------------------------------------- urges
def test_urge_patterns(user):
    now = timezone.now().replace(hour=23, minute=0)
    for trig, outcome, amt in [("boredom", "paused", "250.00"), ("boredom", "yielded", "120.00"), ("stress", "redirected", "80.00"), ("boredom", "paused", "0")]:
        sm.Urge.objects.create(user=user, trigger=trig, outcome=outcome, amount=Decimal(amt), occurred_at=now)
    p = engine.urge_patterns(user)
    assert p.total == 4 and p.top_trigger == "boredom" and p.pause_rate == 75
    assert p.kept == Decimal("330.00") and p.peak_band is not None


def test_urge_form_rejects_bad_intensity(client, user):
    r = client.post(reverse("urges"), {"u-kind": "spend", "u-trigger": "boredom", "u-intensity": 9, "u-outcome": "paused"})
    assert r.status_code == 200 and sm.Urge.objects.count() == 0
    r = client.post(reverse("urges"), {"u-kind": "spend", "u-trigger": "boredom", "u-intensity": 3, "u-outcome": "paused", "u-amount": "199.50"})
    assert r.status_code == 302 and sm.Urge.objects.get().amount == Decimal("199.50")


# ---------------------------------------------------------------- tasks, planning, focus
def test_task_lifecycle(client, user):
    client.post(reverse("tasks"), {"n-title": "Solve problem set", "n-weight": 1, "n-est_minutes": 45})
    t = sm.Task.objects.get()
    client.post(reverse("task_action", args=[t.pk, "plan"]), {"day": "tomorrow"})
    t.refresh_from_db(); assert t.planned_for == engine.today() + dt.timedelta(days=1)
    client.post(reverse("task_action", args=[t.pk, "done"]))
    t.refresh_from_db(); assert t.status == "done" and t.done_at
    assert client.post(reverse("task_action", args=[t.pk, "explode"])).status_code == 404


def test_today_plan_prefers_essentials_and_overdue(user):
    on = TODAY
    sm.Task.objects.create(user=user, title="optional", weight=3)
    sm.Task.objects.create(user=user, title="late", weight=2, due_on=on - dt.timedelta(days=2))
    sm.Task.objects.create(user=user, title="core", weight=1)
    plan = engine.today_plan(user, on)
    assert [t.title for t in plan["essentials"]][:2] == ["late", "core"] and plan["overdue"] == 1


def test_focus_log_saves_once_even_if_queued_twice(client, user):
    data = {"started_at": "2026-03-18T05:00:00Z", "planned_min": 25, "actual_min": 24, "drifts": 2, "completed": "1", "depth": 4}
    r1 = client.post(reverse("focus_log"), data, headers={"x-requested-with": "fetch"})
    r2 = client.post(reverse("focus_log"), data, headers={"x-requested-with": "fetch"})
    assert r1.json()["created"] is True and r2.json()["created"] is False
    assert sm.FocusSession.objects.count() == 1
    assert client.get(r1.json()["url"]).status_code == 200
    assert client.post(reverse("focus_log"), {**data, "planned_min": "abc"}).status_code == 400


def test_focus_values_are_clamped(client, user):
    client.post(reverse("focus_log"), {"started_at": "2026-03-18T05:00:00Z", "planned_min": 9999, "actual_min": 9999, "drifts": 9999})
    s = sm.FocusSession.objects.get()
    assert (s.planned_min, s.actual_min, s.drifts) == (240, 240, 99)


# ---------------------------------------------------------------- calendar
def test_calendar_shows_weekly_and_dated_items(client, user):
    c = course(user)
    sm.CalendarEvent.objects.create(user=user, title="Thermo class", kind="class", weekday=engine.today().weekday())
    sm.Assessment.objects.create(user=user, course=c, title="CAT 2", due_on=engine.today(), weight=15)
    html = client.get(reverse("calendar")).content.decode()
    assert "Thermo class" in html and "CAT 2" in html


def test_event_needs_a_when(client, user):
    r = client.post(reverse("event_add"), {"title": "Mystery", "kind": "event"})
    assert sm.CalendarEvent.objects.count() == 0
    r = client.post(reverse("event_add"), {"title": "Lab", "kind": "class", "weekday": 2, "starts_at": "09:00"})
    assert sm.CalendarEvent.objects.count() == 1


# ---------------------------------------------------------------- ambitions
def test_ambition_progress_blends_milestones_and_metric(user):
    a = sm.Ambition.objects.create(user=user, title="CGPA 9", metric_start=Decimal(7), metric_current=Decimal(8), metric_target=Decimal(9))
    sm.Milestone.objects.create(user=user, ambition=a, title="a", done_on=TODAY)
    sm.Milestone.objects.create(user=user, ambition=a, title="b")
    sm.Milestone.objects.create(user=user, ambition=a, title="c")
    sm.Milestone.objects.create(user=user, ambition=a, title="d")
    assert ambition_progress(a) == int((0.25 + 0.5) / 2 * 100)


def test_achieving_leads_to_the_celebration(client, user):
    a = sm.Ambition.objects.create(user=user, title="Finish the semester well")
    r = client.post(reverse("ambition_status", args=[a.pk]), {"status": "achieved"})
    assert r["Location"] == reverse("achievement", args=[a.pk])
    assert "Ambition achieved" in client.get(r["Location"]).content.decode()


# ---------------------------------------------------------------- reflection, mentor, insights, notifications
def test_one_reflection_per_day_is_updated(client, user):
    body = {"action": "Studied", "attachment": "Phone", "learning": "Start early", "tomorrow": "Lab record", "mood": 4, "energy": 3}
    client.post(reverse("reflect"), body)
    client.post(reverse("reflect"), {**body, "mood": 2})
    assert sm.Reflection.objects.count() == 1 and sm.Reflection.objects.get().mood == 2


@pytest.mark.parametrize("text,needle", [
    ("Plan my day", "Do the first one"),
    ("I failed my test", "What happened"),
    ("I want to order food again", "ten minutes"),
    ("I can't focus", "ten-minute timer"),
    ("I feel overwhelmed", "Samatvam"),
    ("Tell me about karma", "In practice"),
    ("xyzzy", "do not have a rule"),
])
def test_mentor_replies_in_character(user, text, needle):
    assert needle.lower() in engine.mentor_reply(user, text, TODAY).lower()


def test_mentor_is_honest_about_what_it_is(client, user):
    html = client.get(reverse("mentor")).content.decode()
    assert "not a divine authority" in html


def test_mentor_conversation_is_saved_and_clearable(client, user):
    client.post(reverse("mentor"), {"text": "plan my day"})
    assert sm.MentorMessage.objects.filter(user=user).count() == 2
    client.post(reverse("mentor_clear"))
    assert sm.MentorMessage.objects.count() == 0


def test_failure_reply_uses_the_users_numbers(user):
    c = course(user, target_percent=90)
    sm.Assessment.objects.create(user=user, course=c, title="CAT 1", weight=20, max_marks=50, scored=Decimal(20))
    reply = engine.mentor_reply(user, "I did badly", TODAY)
    assert "Thermodynamics stands at 40%" in reply and "average" in reply


def test_insights_are_evidence_based(user):
    sm.Task.objects.create(user=user, title="late", due_on=engine.today() - dt.timedelta(days=3))
    ins = engine.insights(user)
    assert ins[0].tone == "alert" and "slipped" in ins[0].title and ins[0].evidence


def test_notifications_dedupe(client, user):
    c = course(user)
    sm.Assessment.objects.create(user=user, course=c, title="CAT 1", due_on=engine.today() + dt.timedelta(days=1), weight=15)
    client.get(reverse("notifications")); client.get(reverse("notifications"))
    assert sm.Notification.objects.filter(user=user, kind="deadline").count() == 1
    client.post(reverse("notifications"))
    assert not sm.Notification.objects.filter(user=user, read=False).exists()


# ---------------------------------------------------------------- finance additions
def test_wealth_projection_matches_core_finance(client, user):
    from core import finance as f
    r = client.get(reverse("wealth"), {"start": 500, "monthly": 300, "annual_return": 10, "inflation": 6, "years": 10})
    assert r.status_code == 200
    expected = f.future_value(Decimal(500), Decimal(300), f.monthly_rate(Decimal("0.10")), 120)
    assert "61,256.03" in r.content.decode() and round(expected, 2) == Decimal("61256.03")


def test_wealth_rejects_nonsense(client, user):
    r = client.get(reverse("wealth"), {"start": -5, "monthly": 1, "annual_return": 10, "inflation": 6, "years": 10})
    assert r.status_code == 200 and "61," not in r.content.decode()


def test_budget_envelope_tracks_spend(client, user):
    cat = cm.Category.objects.get(user=user, name="Canteen")
    client.post(reverse("budget"), {"category": cat.pk, "amount": "1000"})
    html = client.get(reverse("budget")).content.decode()
    assert "Canteen" in html and "of ₹1,000.00" in html
    client.post(reverse("budget"), {"category": cat.pk, "amount": "1200"})
    assert cm.Budget.objects.filter(user=user, category=cat).count() == 1


def test_plan_split_adds_up():
    from sanctum.finance_extra import plan_split
    p = plan_split(Decimal("1500.00"), Decimal("0.2"))
    assert p["save"] == Decimal("300.00") and p["save"] + p["needs"] + p["wants"] == Decimal("1500.00")


# ---------------------------------------------------------------- privacy and isolation
def test_users_cannot_touch_each_others_rows(client, user):
    other = cm.User.objects.create_user("ravi", password="another-long-password-1")
    sm.Profile.objects.create(user=other, onboarded=True)
    theirs = sm.Task.objects.create(user=other, title="secret")
    course_theirs = sm.Course.objects.create(user=other, name="Theirs")
    assert client.post(reverse("task_action", args=[theirs.pk, "done"])).status_code == 404
    assert client.get(reverse("course_detail", args=[course_theirs.pk])).status_code == 404
    assert "secret" not in client.get(reverse("tasks")).content.decode()
    assert "secret" not in client.get(reverse("export_json")).content.decode()


def test_state_changing_endpoints_refuse_get(client, user):
    t = sm.Task.objects.create(user=user, title="x")
    for url in (reverse("task_action", args=[t.pk, "done"]), reverse("mentor_clear"), reverse("wipe"), reverse("restore")):
        assert client.get(url).status_code == 405


# ---------------------------------------------------------------- backup
def seed_everything(user):
    c = course(user)
    sm.Assessment.objects.create(user=user, course=c, title="CAT 1", weight=15, max_marks=50, scored=Decimal("41.5"), due_on=TODAY)
    sm.Topic.objects.create(user=user, course=c, title="Entropy")
    a = sm.Ambition.objects.create(user=user, title="CGPA 9", metric_start=Decimal(7), metric_current=Decimal(8), metric_target=Decimal(9))
    sm.Milestone.objects.create(user=user, ambition=a, title="Top 10%")
    t = sm.Task.objects.create(user=user, title="Problem set", course=c, ambition=a, due_on=TODAY)
    sm.FocusSession.objects.create(user=user, actual_min=25, task=t, course=c)
    p = make_practice(user); log(p, TODAY)
    sm.Urge.objects.create(user=user, amount=Decimal("99.50"))
    sm.Reflection.objects.create(user=user, day=TODAY, learning="x")
    sm.MentorMessage.objects.create(user=user, role="user", text="hi")


def test_export_contains_everything_and_is_valid_json(client, user):
    seed_everything(user)
    r = client.get(reverse("export_json"))
    data = json.loads(r.content)
    assert r["Content-Disposition"].startswith("attachment") and data["app"] == "sanctum"
    assert len(data["sanctum"]["tasks"]) == 1 and data["sanctum"]["urges"][0]["amount"] == "99.50"
    assert data["finance"]["transactions"] and data["finance"]["accounts"]
    csv = client.get(reverse("export_csv")).content.decode()
    assert csv.splitlines()[0] == "date,description,kind,status,category,amount_inr" and len(csv.splitlines()) > 3


def test_backup_roundtrip_restores_links(client, user):
    seed_everything(user)
    payload = backup.export_all(user)
    backup.wipe_sanctum(user)
    assert not sm.Task.objects.exists()
    n = backup.restore_sanctum(user, json.loads(backup.to_json(payload)))
    assert n > 10
    t = sm.Task.objects.get()
    assert t.course.name == "Thermodynamics" and t.ambition.title == "CGPA 9"
    assert sm.FocusSession.objects.get().task_id == t.id
    assert sm.PracticeLog.objects.count() == 1 and sm.Urge.objects.get().amount == Decimal("99.50")
    assert sm.Assessment.objects.get().scored == Decimal("41.5")


def test_bad_restore_changes_nothing(client, user):
    seed_everything(user)
    with pytest.raises(backup.RestoreError):
        backup.restore_sanctum(user, {"app": "other"})
    bad = backup.export_all(user)
    bad["sanctum"]["tasks"][0]["due_on"] = "not-a-date"
    with pytest.raises(backup.RestoreError):
        backup.restore_sanctum(user, bad)
    assert sm.Task.objects.count() == 1 and sm.Course.objects.count() == 1


def test_restore_upload_flow(client, user):
    from django.core.files.uploadedfile import SimpleUploadedFile
    seed_everything(user)
    blob = backup.to_json(backup.export_all(user)).encode()
    sm.Task.objects.all().delete()
    r = client.post(reverse("restore"), {"backup": SimpleUploadedFile("b.json", blob)})
    assert r.status_code == 302 and sm.Task.objects.count() == 1
    r = client.post(reverse("restore"), {"backup": SimpleUploadedFile("b.json", b"not json")}, follow=True)
    assert "not valid JSON" in r.content.decode() and sm.Task.objects.count() == 1


def test_erase_requires_confirmation_and_spares_finance(client, user):
    seed_everything(user)
    txns = cm.Transaction.objects.filter(user=user).count()
    client.post(reverse("wipe"), {"confirm": "no"})
    assert sm.Task.objects.exists()
    client.post(reverse("wipe"), {"confirm": "ERASE"})
    assert not sm.Task.objects.exists() and cm.Transaction.objects.filter(user=user).count() == txns


# ---------------------------------------------------------------- theme and motion
def test_theme_toggle_persists(client, user):
    assert client.post(reverse("set_theme"), {"theme": "light"}).json()["ok"]
    assert b'data-theme="light"' in client.get(reverse("sanctuary")).content
    client.post(reverse("set_theme"), {"theme": "neon"})
    user.pfms_settings.refresh_from_db(); assert user.pfms_settings.theme == "light"


def test_reduce_motion_setting_reaches_the_page(client, user):
    sm.Profile.objects.filter(user=user).update(reduce_motion=True)
    assert b"reduce-motion" in client.get(reverse("sanctuary")).content


def test_wisdom_is_stable_per_day_and_never_shames():
    assert wisdom.pick(wisdom.DAWN, "2026-03-18") == wisdom.pick(wisdom.DAWN, "2026-03-18")
    banned = ("lazy", "pathetic", "failure!", "worthless", "sin", "punish", "god will")
    pool = [s for p in (wisdom.DAWN, wisdom.DUSK, wisdom.DRIFT, wisdom.FAILURE, wisdom.SUCCESS, wisdom.SPEND_PAUSE) for s in p]
    import re
    assert not [s for s in pool for b in banned if re.search(rf"\b{re.escape(b)}\b", s.lower())]
