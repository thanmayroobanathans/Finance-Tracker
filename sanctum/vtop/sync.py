"""Plan and apply VTOP records. Previews are computed against the live database, so what you approve is
exactly what changes. Records you created yourself are never overwritten without your choice."""
from __future__ import annotations

import datetime as dt
import math
from dataclasses import dataclass, field
from decimal import Decimal

from django.db import transaction
from django.utils import timezone

from .. import models as sm
from . import schema

KIND_FROM_TITLE = [("fat", "fat"), ("cat", "cat"), ("quiz", "quiz"), ("lab", "lab"), ("project", "project"), ("review", "project"),
                   ("digital", "da"), ("assign", "da"), ("da", "da")]


def _kind(title: str) -> str:
    t = title.lower()
    for k, v in KIND_FROM_TITLE:
        if k in t:
            return v
    return "other"


@dataclass
class Change:
    action: str          # create | update | same | conflict
    key: str
    label: str
    diffs: list = field(default_factory=list)   # [(field, mine, vtop)]


@dataclass
class Plan:
    category: str
    changes: list[Change] = field(default_factory=list)
    new_courses: list[str] = field(default_factory=list)

    def count(self, action):
        return sum(1 for c in self.changes if c.action == action)

    @property
    def summary(self):
        return {a: self.count(a) for a in ("create", "update", "same", "conflict")}


class _Ctx:
    def __init__(self, user, dry, resolutions):
        self.user, self.dry, self.res = user, dry, resolutions or {}
        self.now = timezone.now()
        self.courses = {c.code.upper(): c for c in sm.Course.objects.filter(user=user) if c.code}
        self.plan: Plan | None = None

    def course(self, code, title=""):
        code = (code or "").upper()
        if not code:
            return None
        c = self.courses.get(code)
        if c is None:
            if code not in self.plan.new_courses:
                self.plan.new_courses.append(code)
            if self.dry:
                return None
            c = sm.Course.objects.create(user=self.user, code=code, name=title or code, source=sm.Source.VTOP, synced_at=self.now)
            self.courses[code] = c
        return c

    def upsert(self, model, lookup: dict, values: dict, key: str, label: str, provenance=True):
        """lookup may contain course=None in a dry run (course not created yet): then it is a create."""
        if any(v is None for k, v in lookup.items() if k == "course"):
            self.plan.changes.append(Change("create", key, label))
            return None
        obj = model.objects.filter(user=self.user, **lookup).first()
        if obj is None:
            self.plan.changes.append(Change("create", key, label))
            if not self.dry:
                extra = {"source": sm.Source.VTOP} if provenance and hasattr(model, "source") else {}
                if hasattr(model, "synced_at"):
                    extra["synced_at"] = self.now
                obj = model.objects.create(user=self.user, **lookup, **values, **extra)
            return obj
        diffs = []
        for f, v in values.items():
            cur = getattr(obj, f)
            if isinstance(cur, Decimal) and v is not None:
                same = cur == Decimal(str(v))
            else:
                same = (cur or None) == (v or None)
            if not same:
                diffs.append((f, cur, v))
        is_user = getattr(obj, "source", sm.Source.VTOP) == sm.Source.USER
        if not diffs:
            self.plan.changes.append(Change("same", key, label))
            if not self.dry and hasattr(obj, "synced_at"):
                obj.synced_at = self.now
                obj.save(update_fields=["synced_at"])
            return obj
        if is_user and self.res.get(key) != "vtop":
            self.plan.changes.append(Change("conflict", key, label, diffs))
            return obj
        self.plan.changes.append(Change("update", key, label, diffs))
        if not self.dry:
            for f, v in values.items():
                setattr(obj, f, v)
            if hasattr(obj, "source"):
                obj.source = sm.Source.VTOP
            if hasattr(obj, "synced_at"):
                obj.synced_at = self.now
            obj.save()
        return obj


def _d(s):
    return None if s is None else dt.date.fromisoformat(s)


def _dec(s):
    return None if s in (None, "") else Decimal(str(s))


def run(user, category: str, rows: list[dict], *, dry: bool, resolutions=None, link=None) -> Plan:
    ctx = _Ctx(user, dry, resolutions)
    plan = ctx.plan = Plan(category)
    with transaction.atomic():
        getattr(_Apply, category)(ctx, rows, link)
        if dry:
            transaction.set_rollback(True)
    return plan


class _Apply:
    @staticmethod
    def courses(ctx, rows, link):
        merged = {}
        for r in rows:   # theory and lab components of one course arrive as separate rows
            m = merged.setdefault(r["code"], {**r, "components": set()})
            m["components"].add(r["component"])
            for f in ("credits", "slot", "venue", "faculty", "title"):
                if not m.get(f) and r.get(f):
                    m[f] = r[f]
            if r.get("credits") and m.get("credits") and Decimal(r["credits"]) > Decimal(m["credits"]):
                m["credits"] = r["credits"]
            if r.get("slot") and r["slot"] not in (m.get("slot") or ""):
                m["slot"] = "+".join(filter(None, [m.get("slot"), r["slot"]]))[:20]
        for code, r in merged.items():
            comps = {c for c in r["components"] if c}
            kind = ("embedded" if any("E" in c for c in comps) and len(comps) > 1 else
                    "lab" if comps and all(c in ("LO", "ELA", "LAB") for c in comps) else
                    "project" if comps and all("P" in c for c in comps) else "theory")
            values = {"name": r["title"] or code, "kind": kind, "slot": r.get("slot") or "", "venue": r.get("venue") or "",
                      "faculty": r.get("faculty") or ""}
            if r.get("credits"):
                values["credits"] = int(Decimal(r["credits"]))
            obj = ctx.upsert(sm.Course, {"code": code}, values, f"course:{code}", f"{code} {r['title']}")
            if obj is not None:
                ctx.courses[code] = obj

    @staticmethod
    def timetable(ctx, rows, link):
        for r in rows:
            c = ctx.course(r["code"])
            title = c.name if c else r["code"]
            key = f"tt:{r['code']}:{r['weekday']}:{r['start']}"
            ctx.upsert(sm.CalendarEvent, {"vtop_key": key},
                       {"title": title, "kind": "class", "weekday": r["weekday"], "starts_at": dt.time.fromisoformat(r["start"]),
                        "ends_at": (dt.datetime.combine(dt.date.today(), dt.time.fromisoformat(r["start"])) + dt.timedelta(minutes=50)).time(),
                        "location": r.get("venue") or "", "course": c, "on_date": None},
                       key, f"{['Mon','Tue','Wed','Thu','Fri','Sat','Sun'][r['weekday']]} {r['start']} {title}")

    @staticmethod
    def attendance(ctx, rows, link):
        for r in rows:
            c = ctx.course(r["code"], r.get("title"))
            key = f"att:{r['code']}:{r['component']}"
            obj = ctx.upsert(sm.Attendance, {"course": c, "component": r["component"]},
                             {"attended": r["attended"], "total": r["total"], "official_percent": _dec(r.get("percent"))},
                             key, f"{r['code']} {r['component']} {r['attended']}/{r['total']}")
            if obj is not None and not ctx.dry:
                last = sm.AttendanceSnapshot.objects.filter(user=ctx.user, course=c, component=r["component"]).first()
                if last is None or (last.attended, last.total) != (r["attended"], r["total"]):
                    sm.AttendanceSnapshot.objects.create(user=ctx.user, course=c, component=r["component"],
                                                         attended=r["attended"], total=r["total"], taken_on=ctx.now.date())

    @staticmethod
    def marks(ctx, rows, link):
        for r in rows:
            c = ctx.course(r["code"])
            values = {"max_marks": _dec(r["max"]), "scored": _dec(r.get("scored")), "kind": _kind(r["title"])}
            if r.get("weight") is not None:
                values["weight"] = _dec(r["weight"])
            ctx.upsert(sm.Assessment, {"course": c, "title": r["title"]}, values, f"mark:{r['code']}:{r['title']}",
                       f"{r['code']} {r['title']}: {r.get('scored') or '—'}/{r['max']}")

    @staticmethod
    def exams(ctx, rows, link):
        for r in rows:
            c = ctx.course(r["code"], r.get("title"))
            title = r["exam"].replace("CAT1", "CAT 1").replace("CAT2", "CAT 2")
            values = {"kind": _kind(title) if _kind(title) != "other" else "other", "due_on": _d(r["date"]),
                      "session": r.get("session") or "", "venue": r.get("venue") or ""}
            ctx.upsert(sm.Assessment, {"course": c, "title": title}, values, f"exam:{r['code']}:{title}",
                       f"{r['code']} {title} on {r['date']}")

    @staticmethod
    def assignments(ctx, rows, link):
        for r in rows:
            c = ctx.course(r["code"]) if r.get("code") else None
            if c is not None or (r.get("code") and ctx.dry):
                ctx.upsert(sm.Assessment, {"course": c, "title": r["title"]}, {"kind": "da", "due_on": _d(r["due"])},
                           f"da:{r['code']}:{r['title']}", f"{r['code']} {r['title']} due {r['due']}")
            if link is None or link.tasks_from_assignments:
                key = f"da:{r.get('code') or ''}:{r['title']}"[:120]
                ctx.upsert(sm.Task, {"vtop_key": key},
                           {"title": f"{r['title']}" + (f" ({r['code']})" if r.get("code") else ""), "due_on": _d(r["due"]), "course": c, "weight": 1},
                           "task:" + key, f"Task: {r['title']} due {r['due']}")

    @staticmethod
    def calendar(ctx, rows, link):
        for r in rows:
            key = f"cal:{r['date']}:{r['title']}"[:120]
            ctx.upsert(sm.CalendarEvent, {"vtop_key": key}, {"title": r["title"], "kind": "event", "on_date": _d(r["date"]), "weekday": None},
                       key, f"{r['date']} {r['title']}")

    @staticmethod
    def grades(ctx, rows, link):
        for r in rows:
            ctx.upsert(sm.GradeRecord, {"code": r["code"], "term": r.get("term") or ""},
                       {"title": r.get("title") or "", "credits": _dec(r.get("credits")) or Decimal(0), "grade": r["grade"]},
                       f"grade:{r['code']}:{r.get('term')}", f"{r['code']} {r['grade']}")

    @staticmethod
    def announcements(ctx, rows, link):
        for r in rows:
            ctx.upsert(sm.Announcement, {"title": r["title"], "posted_on": _d(r.get("date"))}, {"body": r.get("body") or ""},
                       f"ann:{r['title']}:{r.get('date')}", r["title"])


# --------------------------------------------------------------------------- import records
RATE_WINDOW = dt.timedelta(minutes=10)
RATE_MAX = 40


class RateLimited(Exception):
    pass


def link_for(user):
    return sm.VtopLink.objects.filter(user=user).first()


def stage(user, cap: schema.Capture, origin: str, course_hint=None) -> list[sm.VtopImport]:
    """Store recognised rows as previews (raw input is discarded). Returns the imports created."""
    link = link_for(user)
    if link is None:
        raise PermissionError("Connect VTOP first, so Sanctum knows which categories you allow.")
    since = timezone.now() - RATE_WINDOW
    if sm.VtopImport.objects.filter(user=user, created_at__gte=since).count() >= RATE_MAX:
        raise RateLimited("Too many imports in a short time. Wait a few minutes; VTOP data does not change that fast.")
    made = []
    for cat, ex in cap.found.items():
        if cat not in link.scopes:
            made.append(sm.VtopImport.objects.create(user=user, category=cat, origin=origin, status="failed",
                                                     message="You have not allowed this category. Nothing was kept.", skipped=len(ex.rows)))
            continue
        if not ex.rows:
            made.append(sm.VtopImport.objects.create(user=user, category=cat, origin=origin, status="failed",
                                                     message=("; ".join(ex.rejected[:3]) or "No usable rows.")[:300], skipped=len(ex.rejected)))
            continue
        plan = run(user, cat, ex.rows, dry=True, link=link)
        made.append(sm.VtopImport.objects.create(
            user=user, category=cat, origin=origin, rows=ex.rows, course_hint=course_hint, counts=plan.summary,
            skipped=len(ex.rejected), message=("Skipped: " + "; ".join(ex.rejected[:3]))[:300] if ex.rejected else ""))
    return made


def apply_import(imp: sm.VtopImport, resolutions: dict) -> Plan:
    if imp.status != "preview":
        raise ValueError("This import was already handled.")
    plan = run(imp.user, imp.category, imp.rows, dry=False, resolutions=resolutions, link=link_for(imp.user))
    imp.status, imp.applied_at, imp.counts = "applied", timezone.now(), plan.summary
    imp.rows = []   # keep only the counts
    imp.save()
    return plan


def discard(imp: sm.VtopImport):
    imp.status, imp.rows = "discarded", []
    imp.save()


# --------------------------------------------------------------------------- health and freshness
def freshness(user, now=None):
    now = now or timezone.now()
    last = {}
    for imp in sm.VtopImport.objects.filter(user=user, status="applied").order_by("category", "-applied_at"):
        last.setdefault(imp.category, imp.applied_at)
    out = []
    for cat in schema.CATEGORIES:
        at = last.get(cat)
        if at is None:
            state = "never"
        else:
            age = (now - at).days
            state = "fresh" if age <= 3 else "ageing" if age <= 14 else "stale"
        out.append({"category": cat, "label": schema.LABELS[cat], "at": at, "state": state})
    return out


def health(user):
    link = link_for(user)
    if link is None:
        return {"state": "disconnected", "label": "Not connected"}
    recent = list(sm.VtopImport.objects.filter(user=user).exclude(status="discarded")[:3])
    fr = freshness(user)
    if recent and recent[0].status == "failed":
        return {"state": "attention", "label": "Last capture failed", "detail": recent[0].message}
    if not any(f["state"] != "never" for f in fr):
        return {"state": "waiting", "label": "Connected, nothing captured yet"}
    if any(f["state"] == "stale" for f in fr if f["category"] in ("attendance", "marks", "exams")):
        return {"state": "attention", "label": "Some data is stale"}
    return {"state": "healthy", "label": "Healthy"}


# --------------------------------------------------------------------------- attendance maths
def can_miss(attended, total, threshold: Decimal) -> int:
    """Largest k with attended / (total + k) >= threshold."""
    if total == 0 or threshold <= 0:
        return 0
    k = math.floor(Decimal(attended) / threshold - Decimal(total))
    return max(0, k)


def must_attend(attended, total, threshold: Decimal) -> int:
    """Smallest n with (attended + n) / (total + n) >= threshold."""
    if threshold >= 1:
        return 0 if attended == total else 10**6
    need = (threshold * total - attended) / (1 - threshold)
    return max(0, math.ceil(need))


def attendance_rows(user):
    link = link_for(user)
    t = Decimal(link.attendance_threshold if link else 75) / 100
    confirmed = bool(link and link.threshold_confirmed)
    rows = []
    for a in sm.Attendance.objects.filter(user=user).select_related("course"):
        pct = Decimal(a.attended) / a.total * 100 if a.total else None
        state = "none" if pct is None else "below" if pct < t * 100 else "watch" if pct < t * 100 + 5 else "ok"
        rows.append({"a": a, "computed": pct, "state": state,
                     "can_miss": can_miss(a.attended, a.total, t) if confirmed else None,
                     "must_attend": must_attend(a.attended, a.total, t) if confirmed and state == "below" else None})
    return rows, t * 100, confirmed


def attendance_trend(user, course, component):
    return list(sm.AttendanceSnapshot.objects.filter(user=user, course=course, component=component).order_by("taken_on"))


# --------------------------------------------------------------------------- planning
PREP_HOURS = {"fat": 10, "cat": 5, "quiz": 1, "lab": 2, "project": 4, "da": 3, "other": 2}


def study_suggestions(user, on: dt.date, horizon=21):
    from .. import engine
    out = []
    for a in engine.upcoming_assessments(user, on, horizon):
        days = (a.due_on - on).days
        if days < 1:
            continue
        hours = PREP_HOURS.get(a.kind, 2)
        topics = sm.Topic.objects.filter(user=user, course=a.course).count()
        n = max(1, min(days - (1 if days > 1 else 0), 5, math.ceil(hours * 60 / 50)))
        step = max(1, (days - 1) // n) if days > 1 else 1
        dates = sorted({a.due_on - dt.timedelta(days=1 + i * step) for i in range(n)}) if days > 1 else [on]
        dates = [d for d in dates if d >= on][:n] or [on]
        minutes = max(25, min(120, round(hours * 60 / len(dates) / 5) * 5))
        planned = sm.Task.objects.filter(user=user, vtop_key__startswith=f"plan:{a.id}:").count()
        out.append({"a": a, "days": days, "dates": dates, "minutes": minutes, "hours": hours, "topics": topics, "planned": planned})
    return out


def add_study_plan(user, assessment: sm.Assessment, on: dt.date) -> int:
    sugg = next((s for s in study_suggestions(user, on) if s["a"].id == assessment.id), None)
    if not sugg:
        return 0
    made = 0
    for i, d in enumerate(sugg["dates"], 1):
        key = f"plan:{assessment.id}:{d.isoformat()}"
        _, created = sm.Task.objects.get_or_create(user=user, vtop_key=key, defaults={
            "title": f"Revise {assessment.course.name} for {assessment.title} ({i}/{len(sugg['dates'])})",
            "planned_for": d, "due_on": assessment.due_on, "course": assessment.course, "weight": 1, "est_minutes": sugg["minutes"]})
        made += created
    return made


def workload(user, on: dt.date, days=14):
    """Estimated hours per day: class time from the timetable plus preparation spread before each deadline."""
    from .. import engine
    load = {on + dt.timedelta(days=i): {"classes": 0.0, "prep": 0.0, "items": []} for i in range(days)}
    for d in load:
        load[d]["classes"] = round(sum(50 for e in engine.events_on(user, d) if e.kind == "class") / 60, 1)
    for a in sm.Assessment.objects.filter(user=user, scored__isnull=True, due_on__gte=on, due_on__lt=on + dt.timedelta(days=days)).select_related("course"):
        hours = PREP_HOURS.get(a.kind, 2)
        span = [a.due_on - dt.timedelta(days=i) for i in range(1, 4) if a.due_on - dt.timedelta(days=i) >= on] or [on]
        for d in span:
            if d in load:
                load[d]["prep"] += hours / len(span)
        load[a.due_on]["items"].append(f"{a.course.name}: {a.title}")
    return load


def gpa_from_grades(user):
    points = {"S": 10, "A": 9, "B": 8, "C": 7, "D": 6, "E": 5, "F": 0, "N": 0}
    total = credits = Decimal(0)
    for g in sm.GradeRecord.objects.filter(user=user):
        if g.grade in points and g.credits:
            total += g.credits * points[g.grade]
            credits += g.credits
    return (total / credits if credits else None), credits
