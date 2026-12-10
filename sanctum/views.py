"""Screens for everything that is not the ledger. Same rules as core: sign-in required, rows scoped to the user."""
from __future__ import annotations

import calendar as pycal
import datetime as dt
import functools
import json
from decimal import Decimal, InvalidOperation

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db import IntegrityError
from django.http import HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from core import dashboard, forms as cforms, ledger, models as cm
from core import finance as f
from core.money import fmt_inr, round_money
from core.provision import is_provisioned, provision_user

from . import backup, charts, engine, finance_extra, forms, grades, notify, revision, wisdom
from . import models as sm


def ensure_profile(user) -> sm.Profile:
    prof, _ = sm.Profile.objects.get_or_create(user=user)
    return prof


def sanctum_view(view=None, *, needs_onboarding=True):
    """Login required; finance defaults provisioned; profile exists; first-run users meet the welcome step."""

    def deco(fn):
        @login_required
        @functools.wraps(fn)
        def wrapper(request, *args, **kwargs):
            if not is_provisioned(request.user):
                provision_user(request.user)
            prof = ensure_profile(request.user)
            if needs_onboarding and not prof.onboarded:
                return redirect("begin")
            return fn(request, *args, **kwargs)
        return wrapper

    return deco(view) if view else deco


def owned(model, user, pk, **kw):
    return get_object_or_404(model, pk=pk, user=user, **kw)


def _form_page(request, form, title, submit, back, intro="", extra=None):
    ctx = {"form": form, "title": title, "submit": submit, "back": back, "intro": intro}
    ctx.update(extra or {})
    return render(request, "core/form_page.html", ctx)


# --------------------------------------------------------------------------- public: welcome and onboarding
def welcome(request):
    if request.user.is_authenticated:
        return redirect("sanctuary")
    from core.models import User
    return render(request, "sanctum/welcome.html", {
        "slides": wisdom.ONBOARDING, "line": wisdom.PHILOSOPHY_LINE,
        "first_run": not User.objects.exists(), "signup_open": settings.SIGNUP_MODE != "closed",
    })


@login_required
def begin(request):
    """Second half of onboarding: who you are and what you are here for. Ends at the gate."""
    if not is_provisioned(request.user):
        provision_user(request.user)
    prof = ensure_profile(request.user)
    if request.method == "POST":
        form = forms.ProfileForm(request.POST, instance=prof)
        if form.is_valid():
            p = form.save(commit=False)
            p.onboarded = True
            p.save()
            return redirect(reverse("sanctuary") + "?entered=1")
    else:
        form = forms.ProfileForm(instance=prof)
    return render(request, "sanctum/begin.html", {"form": form, "line": wisdom.PHILOSOPHY_LINE})


# --------------------------------------------------------------------------- sanctuary (dashboard)
@sanctum_view
def sanctuary(request):
    user = request.user
    on = engine.today()
    prof = user.profile
    notify.refresh(user, on)
    plan = engine.today_plan(user, on)
    ins = engine.insights(user, on)
    money = engine.dashboard.home_numbers(user, on)
    ws = engine.week_start(on)
    focus_today = engine.focus_minutes_by_day(user, on, on)[on]
    week = engine.focus_minutes_by_day(user, ws, ws + dt.timedelta(days=6))
    target = prof.daily_focus_target_min
    hour = timezone.localtime().hour
    greeting = "Good morning" if hour < 12 else "Good afternoon" if hour < 17 else "Good evening"
    pool = wisdom.DAWN if hour < 17 else wisdom.DUSK
    ups = engine.upcoming_assessments(user, on, 14)[:3]
    practices = engine.practices_overview(user, on)
    return render(request, "sanctum/sanctuary.html", {
        "prof": prof, "greeting": greeting, "line": wisdom.pick(pool, on), "plan": plan,
        "insights": ins[:3], "n": money, "focus_today": focus_today, "focus_target": target,
        "focus_ring": charts.ring(min(focus_today / target, 1) if target else 0, label="Focus today"),
        "week_bars": charts.bars(list(week.values()), [d.strftime("%a")[0] for d in week], unit=" min"),
        "upcoming": ups, "practices": practices[:5], "entered": request.GET.get("entered") == "1",
        "reflected": sm.Reflection.objects.filter(user=user, day=on).exists(), "today": on,
        "practices_empty": wisdom.EMPTY["practices"], "practices_url": reverse("practices"),
        **_vtop_glance(user, on),
    })


def _vtop_glance(user, on):
    from .vtop import sync as vsync
    link = vsync.link_for(user)
    if link is None:
        return {"vtop_link": None}
    rows, threshold, confirmed = vsync.attendance_rows(user)
    return {"vtop_link": link, "vtop_health": vsync.health(user), "vtop_threshold": threshold,
            "vtop_low": sorted([r for r in rows if r["state"] in ("below", "watch")], key=lambda r: r["computed"] or 0)[:3],
            "vtop_att_n": len(rows), "vtop_classes": [e for e in plan_classes(user, on)]}


def plan_classes(user, on):
    return [e for e in engine.events_on(user, on) if e.kind == "class"]


# --------------------------------------------------------------------------- Vidya: academics
@sanctum_view
def vidya(request):
    user = request.user
    rows, est = engine.course_rows(user)
    ups = engine.upcoming_assessments(user, engine.today(), 30)
    due = sm.Topic.objects.filter(user=user, next_review_on__lte=engine.today()).count()
    return render(request, "sanctum/vidya.html", {"rows": rows, "gpa": est, "upcoming": ups, "due_topics": due, "empty": wisdom.EMPTY["courses"]})


@sanctum_view
def course_add(request):
    form = forms.CourseForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        c = form.save(commit=False)
        c.user = request.user
        c.save()
        messages.success(request, f"{c.name} added.")
        return redirect("course_detail", pk=c.pk)
    return _form_page(request, form, "Add a course", "Add course", reverse("vidya"))


@sanctum_view
def course_edit(request, pk):
    c = owned(sm.Course, request.user, pk)
    form = forms.CourseForm(request.POST or None, instance=c)
    if request.method == "POST" and form.is_valid():
        form.save()
        return redirect("course_detail", pk=c.pk)
    return _form_page(request, form, f"Edit {c.name}", "Save", reverse("course_detail", args=[c.pk]))


@sanctum_view
@require_POST
def course_archive(request, pk):
    c = owned(sm.Course, request.user, pk)
    c.is_archived = True
    c.save(update_fields=["is_archived", "updated_at"])
    messages.success(request, f"{c.name} archived. Its records are kept.")
    return redirect("vidya")


@sanctum_view
def course_detail(request, pk):
    c = owned(sm.Course, request.user, pk)
    assessments = list(c.assessments.all())
    st = grades.standing(assessments, c.target_percent)
    topics = list(c.topics.all())
    return render(request, "sanctum/course.html", {
        "course": c, "assessments": assessments, "st": st, "band": grades.band(st.projected_percent),
        "topics": topics, "today": engine.today(), "attendance": list(c.attendance.all()),
        "a_form": forms.AssessmentForm(prefix="a"), "t_form": forms.TopicForm(prefix="t"),
    })


@sanctum_view
@require_POST
def assessment_add(request, pk):
    c = owned(sm.Course, request.user, pk)
    form = forms.AssessmentForm(request.POST, prefix="a")
    if form.is_valid():
        a = form.save(commit=False)
        a.user, a.course = request.user, c
        a.save()
        messages.success(request, f"{a.title} added.")
    else:
        messages.error(request, "Check the assessment: " + "; ".join(sum((e for e in form.errors.values()), [])))
    return redirect("course_detail", pk=c.pk)


@sanctum_view
@require_POST
def assessment_score(request, pk):
    a = owned(sm.Assessment, request.user, pk)
    raw = request.POST.get("scored", "").strip()
    try:
        scored = Decimal(raw) if raw else None
        if scored is not None and (scored < 0 or scored > a.max_marks):
            raise InvalidOperation
    except InvalidOperation:
        messages.error(request, f"Enter marks between 0 and {a.max_marks:g}.")
        return redirect("course_detail", pk=a.course_id)
    a.scored = scored
    a.save(update_fields=["scored", "updated_at"])
    if scored is not None:
        pct = scored / a.max_marks * 100
        target = a.course.target_percent
        if pct >= target:
            messages.success(request, f"{a.title}: {scored:g}/{a.max_marks:g}. " + wisdom.pick(wisdom.SUCCESS, a.pk))
        else:
            messages.info(request, f"{a.title}: {scored:g}/{a.max_marks:g}. " + wisdom.pick(wisdom.FAILURE, a.pk))
    return redirect("course_detail", pk=a.course_id)


@sanctum_view
@require_POST
def assessment_delete(request, pk):
    a = owned(sm.Assessment, request.user, pk)
    cid = a.course_id
    a.delete()
    return redirect("course_detail", pk=cid)


@sanctum_view
@require_POST
def topic_add(request, pk):
    c = owned(sm.Course, request.user, pk)
    form = forms.TopicForm(request.POST, prefix="t")
    if form.is_valid():
        for title in [x.strip() for x in form.cleaned_data["title"].splitlines() if x.strip()][:30]:
            sm.Topic.objects.create(user=request.user, course=c, title=title[:100], next_review_on=engine.today())
        messages.success(request, "Topics added and ready for recall.")
    return redirect("course_detail", pk=c.pk)


@sanctum_view
@require_POST
def topic_review(request, pk):
    t = owned(sm.Topic, request.user, pk)
    on = engine.today()
    recalled = request.POST.get("recalled") == "1"
    t.interval_days, t.confidence, t.next_review_on = revision.next_step(t, recalled, on)
    t.last_revised_on = on
    t.save()
    return redirect(request.POST.get("next") or reverse("course_detail", args=[t.course_id]))


@sanctum_view
@require_POST
def topic_delete(request, pk):
    t = owned(sm.Topic, request.user, pk)
    cid = t.course_id
    t.delete()
    return redirect("course_detail", pk=cid)


@sanctum_view
def revise(request):
    on = engine.today()
    due = list(sm.Topic.objects.filter(user=request.user, next_review_on__lte=on).select_related("course")[:30])
    upcoming = sm.Topic.objects.filter(user=request.user, next_review_on__gt=on).select_related("course").order_by("next_review_on")[:8]
    return render(request, "sanctum/revise.html", {"due": due, "upcoming": upcoming, "empty": wisdom.EMPTY["topics"]})


# --------------------------------------------------------------------------- Karma: tasks, week, focus
@sanctum_view
def tasks(request):
    user = request.user
    on = engine.today()
    view = request.GET.get("view", "open")
    qs = sm.Task.objects.filter(user=user).select_related("course")
    if view == "done":
        qs = qs.filter(status=sm.TaskStatus.DONE).order_by("-done_at")[:50]
    elif view == "overdue":
        qs = qs.filter(status=sm.TaskStatus.OPEN, due_on__lt=on)
    elif view == "today":
        qs = qs.filter(status=sm.TaskStatus.OPEN, planned_for=on)
    else:
        qs = qs.filter(status=sm.TaskStatus.OPEN)
    form = forms.TaskForm(user=user, prefix="n")
    if request.method == "POST":
        form = forms.TaskForm(request.POST, user=user, prefix="n")
        if form.is_valid():
            t = form.save(commit=False)
            t.user = user
            t.save()
            messages.success(request, "Added. Now it is out of your head.")
            return redirect(request.get_full_path())
    return render(request, "sanctum/tasks.html", {
        "tasks": list(qs), "view": view, "form": form, "today": on, "empty": wisdom.EMPTY["tasks"],
        "counts": {
            "open": sm.Task.objects.filter(user=user, status="open").count(),
            "overdue": sm.Task.objects.filter(user=user, status="open", due_on__lt=on).count(),
            "today": sm.Task.objects.filter(user=user, status="open", planned_for=on).count(),
        },
    })


@sanctum_view
@require_POST
def task_action(request, pk, action):
    t = owned(sm.Task, request.user, pk)
    on = engine.today()
    if action == "done":
        t.status, t.done_at = sm.TaskStatus.DONE, timezone.now()
        messages.success(request, f"“{t.title}” done.")
    elif action == "reopen":
        t.status, t.done_at = sm.TaskStatus.OPEN, None
    elif action == "drop":
        t.status = sm.TaskStatus.DROPPED
        messages.info(request, f"Let go of “{t.title}”. Releasing what no longer serves you is a decision, not a failure.")
    elif action == "plan":
        raw = request.POST.get("day", "today")
        try:
            day = on if raw == "today" else on + dt.timedelta(days=1) if raw == "tomorrow" else dt.date.fromisoformat(raw)
        except ValueError:
            day = on
        if t.planned_for and day > t.planned_for:
            t.postponed += 1
        t.planned_for = day
    elif action == "delete":
        t.delete()
        return redirect(request.POST.get("next") or "tasks")
    else:
        return HttpResponse(status=404)
    t.save()
    return redirect(request.POST.get("next") or "tasks")


@sanctum_view
def week(request):
    user = request.user
    on = engine.today()
    start = engine.week_start(on, user.profile.week_start) + dt.timedelta(weeks=int(request.GET.get("w", 0) or 0))
    days = []
    for i in range(7):
        d = start + dt.timedelta(days=i)
        days.append({
            "date": d, "is_today": d == on,
            "tasks": list(sm.Task.objects.filter(user=user, status="open", planned_for=d)),
            "done": list(sm.Task.objects.filter(user=user, status="done", done_at__date=d)),
            "events": engine.events_on(user, d),
            "due": list(sm.Assessment.objects.filter(user=user, due_on=d).select_related("course")),
        })
    unplanned = list(sm.Task.objects.filter(user=user, status="open", planned_for__isnull=True).order_by("weight", "due_on")[:10])
    return render(request, "sanctum/week.html", {
        "days": days, "start": start, "unplanned": unplanned, "w": int(request.GET.get("w", 0) or 0),
    })


@sanctum_view
def focus(request):
    user = request.user
    on = engine.today()
    open_tasks = sm.Task.objects.filter(user=user, status="open").order_by("weight", "due_on")[:20]
    courses = sm.Course.objects.filter(user=user, is_archived=False)
    recent = list(sm.FocusSession.objects.filter(user=user)[:6])
    today_min = engine.focus_minutes_by_day(user, on, on)[on]
    return render(request, "sanctum/focus.html", {
        "tasks": open_tasks, "courses": courses, "recent": recent, "today_min": today_min,
        "target": user.profile.daily_focus_target_min, "drift": wisdom.DRIFT, "empty": wisdom.EMPTY["focus"],
    })


@sanctum_view
@require_POST
def focus_log(request):
    """Save a finished (or ended-early) session. The timer runs in the browser, so this also receives queued offline sessions."""
    user = request.user
    try:
        started = dt.datetime.fromisoformat(request.POST.get("started_at", "").replace("Z", "+00:00"))
        if timezone.is_naive(started):
            started = timezone.make_aware(started)
        planned = max(1, min(240, int(request.POST.get("planned_min", 25))))
        actual = max(0, min(240, int(request.POST.get("actual_min", 0))))
        drifts = max(0, min(99, int(request.POST.get("drifts", 0))))
    except (ValueError, TypeError):
        return JsonResponse({"ok": False, "error": "bad values"}, status=400)
    depth = request.POST.get("depth")
    s, created = sm.FocusSession.objects.get_or_create(
        user=user, started_at=started,
        defaults=dict(
            planned_min=planned, actual_min=actual, drifts=drifts, intention=request.POST.get("intention", "")[:140],
            completed=request.POST.get("completed") == "1", depth=int(depth) if depth and depth.isdigit() and 1 <= int(depth) <= 5 else None,
            task=sm.Task.objects.filter(user=user, pk=request.POST.get("task") or 0).first(),
            course=sm.Course.objects.filter(user=user, pk=request.POST.get("course") or 0).first(),
        ))
    if request.headers.get("x-requested-with") == "fetch":
        return JsonResponse({"ok": True, "created": created, "url": reverse("focus_done", args=[s.pk])})
    return redirect("focus_done", pk=s.pk)


@sanctum_view
def focus_done(request, pk):
    s = owned(sm.FocusSession, request.user, pk)
    on = engine.today()
    total = engine.focus_minutes_by_day(request.user, on, on)[on]
    return render(request, "sanctum/focus_done.html", {"s": s, "total": total, "target": request.user.profile.daily_focus_target_min, "line": wisdom.pick(wisdom.SUCCESS, s.pk)})


# --------------------------------------------------------------------------- calendar
@sanctum_view
def calendar(request):
    user = request.user
    on = engine.today()
    try:
        y, mth = (int(x) for x in request.GET.get("m", f"{on.year}-{on.month}").split("-"))
        first = dt.date(y, mth, 1)
    except (ValueError, TypeError):
        first = on.replace(day=1)
    last = dashboard.month_end(first)
    grid_start = first - dt.timedelta(days=first.weekday())
    grid_end = last + dt.timedelta(days=6 - last.weekday())
    marks: dict[dt.date, list] = {}

    def add(d, kind, label):
        marks.setdefault(d, []).append((kind, label))

    for e in sm.CalendarEvent.objects.filter(user=user):
        d = grid_start
        while d <= grid_end:
            if (e.on_date == d) or (e.on_date is None and e.weekday == d.weekday()):
                add(d, e.kind, e.title)
            d += dt.timedelta(days=1)
    for a in sm.Assessment.objects.filter(user=user, due_on__range=(grid_start, grid_end)).select_related("course"):
        add(a.due_on, "exam", f"{a.course.name}: {a.title}")
    for t in sm.Task.objects.filter(user=user, status="open", due_on__range=(grid_start, grid_end)):
        add(t.due_on, "task", t.title)
    sel_raw = request.GET.get("d")
    try:
        sel = dt.date.fromisoformat(sel_raw) if sel_raw else on
    except ValueError:
        sel = on
    cells, d = [], grid_start
    while d <= grid_end:
        cells.append({"date": d, "in_month": d.month == first.month, "today": d == on, "selected": d == sel, "marks": marks.get(d, [])})
        d += dt.timedelta(days=1)
    prev_m, next_m = (first - dt.timedelta(days=1)).replace(day=1), last + dt.timedelta(days=1)
    return render(request, "sanctum/calendar.html", {
        "cells": cells, "first": first, "prev": f"{prev_m.year}-{prev_m.month}", "next": f"{next_m.year}-{next_m.month}",
        "sel": sel, "sel_marks": marks.get(sel, []), "form": forms.EventForm(), "empty": wisdom.EMPTY["events"],
        "weekdays": ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"],
        "events": sm.CalendarEvent.objects.filter(user=user, on_date__isnull=True)[:30],
    })


@sanctum_view
@require_POST
def event_add(request):
    form = forms.EventForm(request.POST)
    if form.is_valid():
        e = form.save(commit=False)
        e.user = request.user
        e.save()
        messages.success(request, f"{e.title} added.")
    else:
        messages.error(request, "; ".join(sum((list(v) for v in form.errors.values()), [])))
    return redirect(request.POST.get("next") or "calendar")


@sanctum_view
@require_POST
def event_delete(request, pk):
    owned(sm.CalendarEvent, request.user, pk).delete()
    return redirect("calendar")


# --------------------------------------------------------------------------- Abhyasa: practices and urges
@sanctum_view
def practices(request):
    user = request.user
    form = forms.PracticeForm(prefix="p")
    if request.method == "POST":
        form = forms.PracticeForm(request.POST, prefix="p")
        if form.is_valid():
            p = form.save(commit=False)
            p.user = user
            p.save()
            messages.success(request, f"“{p.name}” begun. Start small; never miss twice.")
            return redirect("practices")
    stats = engine.practices_overview(user)
    return render(request, "sanctum/practices.html", {
        "stats": stats, "form": form, "empty": wisdom.EMPTY["practices"],
        "done_n": sum(1 for s in stats if s.done_today),
    })


@sanctum_view
@require_POST
def practice_toggle(request, pk):
    p = owned(sm.Practice, request.user, pk)
    on = engine.today()
    log = sm.PracticeLog.objects.filter(practice=p, day=on)
    if log.exists():
        log.delete()
    else:
        sm.PracticeLog.objects.create(practice=p, day=on)
        s = engine.practice_stats(p, on)
        if s.run in (7, 21, 30, 66, 100):
            messages.success(request, f"{s.run} days of “{p.name}”. The practice is shaping you; stay with it, not with the count.")
    if request.headers.get("x-requested-with") == "fetch":
        return JsonResponse({"ok": True})
    return redirect(request.POST.get("next") or "practices")


@sanctum_view
@require_POST
def practice_archive(request, pk):
    p = owned(sm.Practice, request.user, pk)
    p.is_archived = True
    p.save(update_fields=["is_archived", "updated_at"])
    return redirect("practices")


@sanctum_view
def urges(request):
    user = request.user
    form = forms.UrgeForm(prefix="u")
    if request.method == "POST":
        form = forms.UrgeForm(request.POST, prefix="u")
        if form.is_valid():
            u = form.save(commit=False)
            u.user = user
            if u.amount is not None:
                u.amount = round_money(u.amount)
            u.save()
            if u.outcome == sm.UrgeOutcome.YIELDED:
                messages.info(request, "Noted without judgement. What would you do differently next time the same trigger appears?")
            else:
                messages.success(request, "That was a choice, not a reflex. Noted.")
            return redirect("urges")
    pat = engine.urge_patterns(user, engine.today() - dt.timedelta(days=60))
    recent = sm.Urge.objects.filter(user=user)[:10]
    return render(request, "sanctum/urges.html", {"form": form, "pat": pat, "recent": recent, "empty": wisdom.EMPTY["urges"], "pause": wisdom.SPEND_PAUSE})


# --------------------------------------------------------------------------- Sankalpa: ambitions
def ambition_progress(a: sm.Ambition) -> int:
    ms = list(a.milestones.all())
    parts = []
    if ms:
        parts.append(sum(1 for m in ms if m.done_on) / len(ms))
    if a.metric_target is not None and a.metric_start is not None and a.metric_current is not None and a.metric_target != a.metric_start:
        parts.append(float(max(0, min(1, (a.metric_current - a.metric_start) / (a.metric_target - a.metric_start)))))
    if a.status == sm.AmbitionStatus.ACHIEVED:
        return 100
    return int(sum(parts) / len(parts) * 100) if parts else 0


@sanctum_view
def ambitions(request):
    user = request.user
    items = list(sm.Ambition.objects.filter(user=user).prefetch_related("milestones"))
    rows = [{"a": a, "pct": ambition_progress(a), "next": next((m for m in a.milestones.all() if not m.done_on), None)} for a in items]
    return render(request, "sanctum/ambitions.html", {
        "active": [r for r in rows if r["a"].status == "active"], "other": [r for r in rows if r["a"].status != "active"],
        "empty": wisdom.EMPTY["ambitions"],
    })


@sanctum_view
def ambition_add(request):
    form = forms.AmbitionForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        a = form.save(commit=False)
        a.user = request.user
        a.save()
        messages.success(request, "Ambition set. Now break it into milestones you can reach.")
        return redirect("ambition_detail", pk=a.pk)
    return _form_page(request, form, "A new ambition", "Set ambition", reverse("ambitions"),
                      intro="Name what you want, and why. The why is what carries you through the dull middle.")


@sanctum_view
def ambition_detail(request, pk):
    a = owned(sm.Ambition, request.user, pk)
    if request.method == "POST" and "metric_current" in request.POST:
        try:
            a.metric_current = Decimal(request.POST["metric_current"])
            a.save(update_fields=["metric_current", "updated_at"])
        except InvalidOperation:
            messages.error(request, "Enter a number.")
        return redirect("ambition_detail", pk=a.pk)
    ms = list(a.milestones.all())
    return render(request, "sanctum/ambition.html", {
        "a": a, "pct": ambition_progress(a), "milestones": ms, "m_form": forms.MilestoneForm(prefix="m"),
        "tasks": a.tasks.filter(status="open")[:6], "practices": a.practices.filter(is_archived=False),
    })


@sanctum_view
@require_POST
def milestone_add(request, pk):
    a = owned(sm.Ambition, request.user, pk)
    form = forms.MilestoneForm(request.POST, prefix="m")
    if form.is_valid():
        m = form.save(commit=False)
        m.user, m.ambition = request.user, a
        m.save()
    return redirect("ambition_detail", pk=a.pk)


@sanctum_view
@require_POST
def milestone_toggle(request, pk):
    m = owned(sm.Milestone, request.user, pk)
    m.done_on = None if m.done_on else engine.today()
    m.save()
    if m.done_on:
        messages.success(request, f"“{m.title}” reached. " + wisdom.pick(wisdom.SUCCESS, m.pk))
    return redirect("ambition_detail", pk=m.ambition_id)


@sanctum_view
@require_POST
def ambition_status(request, pk):
    a = owned(sm.Ambition, request.user, pk)
    new = request.POST.get("status")
    if new in dict(sm.AmbitionStatus.choices):
        a.status = new
        a.achieved_on = engine.today() if new == "achieved" else None
        a.save()
        if new == "achieved":
            return redirect("achievement", pk=a.pk)
    return redirect("ambition_detail", pk=a.pk)


@sanctum_view
def achievement(request, pk):
    a = owned(sm.Ambition, request.user, pk, status="achieved")
    return render(request, "sanctum/achievement.html", {"a": a, "line": wisdom.pick(wisdom.SUCCESS, a.pk)})


# --------------------------------------------------------------------------- Smriti: reflection
@sanctum_view
def reflect(request):
    user = request.user
    on = engine.today()
    inst = sm.Reflection.objects.filter(user=user, day=on).first()
    if request.method == "POST":
        form = forms.ReflectionForm(request.POST, instance=inst)
        if form.is_valid():
            r = form.save(commit=False)
            r.user, r.day = user, on
            r.save()
            messages.success(request, "Held. " + wisdom.pick(wisdom.DUSK, on))
            return redirect("reflect")
    else:
        form = forms.ReflectionForm(instance=inst)
    history = list(sm.Reflection.objects.filter(user=user).exclude(day=on)[:14])
    focus_today = engine.focus_minutes_by_day(user, on, on)[on]
    done_today = sm.Task.objects.filter(user=user, status="done", done_at__date=on).count()
    return render(request, "sanctum/reflect.html", {
        "form": form, "history": history, "today": on, "saved": inst, "focus_today": focus_today, "done_today": done_today,
        "empty": wisdom.EMPTY["reflections"], "line": wisdom.pick(wisdom.DUSK, on),
    })


# --------------------------------------------------------------------------- mentor
@sanctum_view
def mentor(request):
    user = request.user
    if request.method == "POST":
        text = request.POST.get("text", "").strip()[:500]
        if text:
            sm.MentorMessage.objects.create(user=user, role="user", text=text)
            sm.MentorMessage.objects.create(user=user, role="mentor", text=engine.mentor_reply(user, text))
        return redirect("mentor")
    history = list(sm.MentorMessage.objects.filter(user=user).order_by("-id")[:30])[::-1]
    return render(request, "sanctum/mentor.html", {
        "history": history, "insights": engine.insights(user)[:4], "empty": wisdom.EMPTY["mentor"],
        "starters": ["Plan my day", "I did badly in a test", "I want to order food again", "I can't focus", "Help me pace my next exam", "I feel overwhelmed"],
    })


@sanctum_view
@require_POST
def mentor_clear(request):
    sm.MentorMessage.objects.filter(user=request.user).delete()
    messages.success(request, "Conversation cleared.")
    return redirect("mentor")


# --------------------------------------------------------------------------- analytics
@sanctum_view
def insight(request):
    user = request.user
    on = engine.today()
    start = on - dt.timedelta(days=13)
    focus = engine.focus_minutes_by_day(user, start, on)
    done = {start + dt.timedelta(days=i): 0 for i in range(14)}
    for t in sm.Task.objects.filter(user=user, status="done", done_at__date__gte=start):
        d = timezone.localtime(t.done_at).date()
        if d in done:
            done[d] += 1
    refl = list(sm.Reflection.objects.filter(user=user, day__gte=on - dt.timedelta(days=29)).order_by("day"))
    prac = engine.practices_overview(user, on)
    rows, gpa = engine.course_rows(user)
    month_start = dashboard.month_start(on)
    spend = finance_extra.category_spend(user, month_start, on)
    pat = engine.urge_patterns(user, on - dt.timedelta(days=60))
    labels = [d.strftime("%d") for d in focus]
    total_focus = sum(focus.values())
    return render(request, "sanctum/insight.html", {
        "focus_chart": charts.bars(list(focus.values()), labels, unit=" min"),
        "done_chart": charts.bars(list(done.values()), labels, unit=" done"),
        "mood_chart": charts.line([("Mood", [r.mood for r in refl]), ("Energy", [r.energy for r in refl])], labels=[refl[0].day.strftime("%d %b"), refl[-1].day.strftime("%d %b")], fmt="{:.0f}") if len(refl) >= 2 else None,
        "total_focus": total_focus, "avg_focus": total_focus // 14, "tasks_done": sum(done.values()),
        "practices": prac, "rows": rows, "gpa": gpa, "spend": spend, "pat": pat,
        "heat": {s.practice.id: charts.heat([(d.strftime("%d %b"), ok) for d, ok in s.last_28]) for s in prac},
        "reflections": len(refl),
    })


# --------------------------------------------------------------------------- notifications
@sanctum_view
def notifications(request):
    user = request.user
    notify.refresh(user)
    if request.method == "POST":
        sm.Notification.objects.filter(user=user, read=False).update(read=True)
        return redirect("notifications")
    items = list(sm.Notification.objects.filter(user=user).order_by("read", "-created_at")[:40])
    return render(request, "sanctum/notifications.html", {"items": items, "empty": wisdom.EMPTY["notifications"]})


# --------------------------------------------------------------------------- Artha additions: wealth, budget, learn
@sanctum_view
def wealth(request):
    user = request.user
    s = user.pfms_settings
    initial = {"start": 0, "monthly": 500, "annual_return": round(s.expected_return * 100, 2), "inflation": round(s.inflation * 100, 2), "years": 30}
    form = forms.WealthForm(request.GET or initial)
    rows = chart = None
    if form.is_valid():
        d = form.cleaned_data
        data = finance_extra.projection(
            start_amount=d["start"], monthly=d["monthly"], annual_return=d["annual_return"] / 100,
            inflation=d["inflation"] / 100, years=d["years"])
        step = max(1, d["years"] // 10)
        rows = [r for r in data if r["year"] % step == 0 or r["year"] == d["years"]]
        chart = charts.line([("Nominal", [r["nominal"] for r in data]), ("Today's money", [r["real"] for r in data]),
                             ("Contributed", [r["contributed"] for r in data])], labels=["Year 0", f"Year {d['years']}"], fmt="₹{:,.0f}")
        final = data[-1]
    else:
        final = None
    return render(request, "sanctum/wealth.html", {
        "form": form, "rows": rows, "chart": chart, "final": final,
        "doubling": f.doubling_time(s.expected_return), "line": wisdom.pick(wisdom.BUFFETT),
    })


@sanctum_view
def budget(request):
    user = request.user
    on = engine.today()
    env_form = forms.EnvelopeForm(user=user)
    plan_form = forms.PlanForm(initial={"save_pct": round(user.pfms_settings.savings_share * 100, 2)})
    plan = None
    if request.method == "POST" and "category" in request.POST:
        env_form = forms.EnvelopeForm(request.POST, user=user)
        if env_form.is_valid():
            finance_extra.set_envelope(user, env_form.cleaned_data["category"], env_form.cleaned_data["amount"], on)
            messages.success(request, "Limit set for this month.")
            return redirect("budget")
    elif request.GET.get("income"):
        plan_form = forms.PlanForm(request.GET)
        if plan_form.is_valid():
            plan = finance_extra.plan_split(plan_form.cleaned_data["income"], plan_form.cleaned_data["save_pct"] / 100)
    spend = finance_extra.category_spend(user, dashboard.month_start(on), on)
    return render(request, "sanctum/budget.html", {
        "env_form": env_form, "plan_form": plan_form, "plan": plan, "envelopes": finance_extra.envelope_rows(user, on),
        "spend": spend, "line": wisdom.BUFFETT[1],
    })


@sanctum_view
def learn(request):
    return render(request, "sanctum/learn.html", {"lessons": finance_extra.LESSONS})


# --------------------------------------------------------------------------- settings extras, data
@sanctum_view
def profile_settings(request):
    form = forms.ProfileForm(request.POST or None, instance=request.user.profile)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "Saved.")
        return redirect("settings")
    return _form_page(request, form, "Your profile", "Save", reverse("settings"))


@sanctum_view
@require_POST
def set_theme(request):
    value = request.POST.get("theme")
    if value in ("light", "dark", "system"):
        s = request.user.pfms_settings
        s.theme = value
        s.save(update_fields=["theme", "updated_at"])
    return JsonResponse({"ok": True})


@sanctum_view
def data_page(request):
    return render(request, "sanctum/data.html", {"principles": wisdom.PRINCIPLES})


@sanctum_view
def export_json(request):
    resp = HttpResponse(backup.to_json(backup.export_all(request.user)), content_type="application/json; charset=utf-8")
    resp["Content-Disposition"] = f'attachment; filename="sanctum-backup-{engine.today()}.json"'
    return resp


@sanctum_view
def export_csv(request):
    resp = HttpResponse(backup.transactions_csv(request.user), content_type="text/csv; charset=utf-8")
    resp["Content-Disposition"] = f'attachment; filename="transactions-{engine.today()}.csv"'
    return resp


@sanctum_view
@require_POST
def restore(request):
    file = request.FILES.get("backup")
    if not file or file.size > 5_000_000:
        messages.error(request, "Choose a Sanctum backup file under 5 MB.")
        return redirect("data")
    try:
        payload = json.loads(file.read().decode("utf-8"))
        n = backup.restore_sanctum(request.user, payload)
    except (UnicodeDecodeError, json.JSONDecodeError, backup.RestoreError) as exc:
        messages.error(request, str(exc) if isinstance(exc, backup.RestoreError) else "That file is not valid JSON. Nothing was changed.")
        return redirect("data")
    messages.success(request, f"Restored {n} records. Finance data was not touched.")
    return redirect("sanctuary")


@sanctum_view
@require_POST
def wipe(request):
    if request.POST.get("confirm", "").strip().lower() != "erase":
        messages.error(request, "Type ERASE to confirm. Nothing was changed.")
        return redirect("data")
    backup.wipe_sanctum(request.user)
    messages.success(request, "Your study, task, practice, goal and reflection data has been erased. Finance data is untouched.")
    return redirect("begin")


# --------------------------------------------------------------------------- PWA and errors
def service_worker(request):
    from django.contrib.staticfiles import finders
    path = finders.find("js/sw.js")
    body = open(path, encoding="utf-8").read() if path else ""
    resp = HttpResponse(body, content_type="application/javascript")
    resp["Service-Worker-Allowed"] = "/"
    resp["Cache-Control"] = "no-cache"
    return resp


def manifest(request):
    data = {
        "name": "Sanctum · a personal strategic sanctuary", "short_name": "Sanctum", "start_url": "/",
        "display": "standalone", "background_color": "#0b1030", "theme_color": "#0b1030",
        "description": "Finance, study, focus, practice and reflection in one calm place.",
        "icons": [{"src": "/static/img/icon.svg", "sizes": "any", "type": "image/svg+xml", "purpose": "any maskable"}],
    }
    return HttpResponse(json.dumps(data), content_type="application/manifest+json")


def offline(request):
    t = wisdom.ERRORS["offline"]
    return render(request, "sanctum/error.html", {"title": t[0], "body": t[1], "sa": t[2], "code": "offline"})


def error_404(request, exception=None):
    t = wisdom.ERRORS[404]
    return render(request, "sanctum/error.html", {"title": t[0], "body": t[1], "sa": t[2], "code": 404}, status=404)


def error_500(request):
    t = wisdom.ERRORS[500]
    return render(request, "sanctum/error.html", {"title": t[0], "body": t[1], "sa": t[2], "code": 500}, status=500)


def error_403(request, exception=None):
    t = wisdom.ERRORS[403]
    return render(request, "sanctum/error.html", {"title": t[0], "body": t[1], "sa": t[2], "code": 403}, status=403)
