"""Turn the state of your records into a short, calm list of things worth knowing.

Deduplicated by key, so you see each notice once. Nothing is sent anywhere: this is an in-app list.
"""
from __future__ import annotations

import datetime as dt

from django.urls import reverse
from django.utils import timezone

from . import engine, models as sm


def _make(user, key, kind, title, body="", link=""):
    obj, created = sm.Notification.objects.get_or_create(
        user=user, dedupe_key=key, defaults={"kind": kind, "title": title, "body": body, "link": link})
    return created


def refresh(user, on: dt.date | None = None) -> int:
    on = on or engine.today()
    made = 0
    for a in engine.upcoming_assessments(user, on, days=7):
        left = (a.due_on - on).days
        when = "today" if left == 0 else "tomorrow" if left == 1 else f"in {left} days"
        made += _make(user, f"assess-{a.id}-{'d' if left <= 1 else 'w'}", "deadline",
                      f"{a.course.name}: {a.title} {when}", "Recall what you know; then fill the gaps.",
                      reverse("course_detail", args=[a.course_id]))
    overdue = sm.Task.objects.filter(user=user, status=sm.TaskStatus.OPEN, due_on__lt=on).count()
    if overdue:
        made += _make(user, f"overdue-{on.isocalendar()[:2]}", "tasks",
                      f"{overdue} task{'s' if overdue != 1 else ''} past date",
                      "Choose one to finish and one to release.", reverse("tasks") + "?view=overdue")
    due_topics = sm.Topic.objects.filter(user=user, next_review_on__lte=on).count()
    if due_topics >= 3:
        made += _make(user, f"revise-{on}", "revision", f"{due_topics} topics ready for recall",
                      "Ten minutes of recall now saves an hour later.", reverse("revise"))
    for s in engine.practices_overview(user, on):
        if s.missed_twice:
            made += _make(user, f"twice-{s.practice.id}-{on}", "practice", f"“{s.practice.name}” needs a small restart",
                          s.practice.smallest_version or "Do the two-minute version today.", reverse("practices"))
    from .vtop import sync as vsync
    if vsync.link_for(user):
        rows, threshold, _ = vsync.attendance_rows(user)
        for r in rows:
            if r["state"] == "below":
                made += _make(user, f"att-below-{r['a'].id}-{r['a'].attended}-{r['a'].total}", "attendance",
                              f"{r['a'].course.name}: attendance under {threshold:.0f}%",
                              "Look at the next classes you can attend; the projection is on the VTOP page.", reverse("vtop"))
        last = sm.VtopImport.objects.filter(user=user, status="applied", category="attendance").order_by("-applied_at").first()
        if last and (timezone.now() - last.applied_at).days >= 7:
            made += _make(user, f"stale-att-{on.isocalendar()[:2]}", "vtop", "Attendance data is a week old",
                          "Sync again from VTOP when convenient, so projections stay true.", reverse("vtop_capture"))
        pending = sm.VtopImport.objects.filter(user=user, status="preview").count()
        if pending:
            made += _make(user, f"pending-{on}", "vtop", f"{pending} VTOP capture{'s' if pending != 1 else ''} to review",
                          "Nothing changes until you apply.", reverse("vtop_imports"))
    return made


def unread_count(user) -> int:
    return sm.Notification.objects.filter(user=user, read=False).count()
