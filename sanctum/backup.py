"""Export and restore. Your data, in plain JSON and CSV you can open anywhere.

The export holds both sanctum data and the finance ledger. Restore handles sanctum data
(the ledger is protected by PostgreSQL's double-entry trigger and is restored from the
database backup instead); the page says so.
"""
from __future__ import annotations

import csv
import io
import json
from datetime import date, datetime, time
from decimal import Decimal

from django.db import DatabaseError, transaction as dbt

from core import models as cm

from . import models as sm

VERSION = 1
SANCTUM_MODELS = [
    ("profile", sm.Profile, "user"), ("courses", sm.Course, "user"), ("ambitions", sm.Ambition, "user"),
    ("assessments", sm.Assessment, "user"), ("topics", sm.Topic, "user"), ("milestones", sm.Milestone, "user"),
    ("tasks", sm.Task, "user"), ("focus_sessions", sm.FocusSession, "user"), ("events", sm.CalendarEvent, "user"),
    ("practices", sm.Practice, "user"), ("urges", sm.Urge, "user"), ("reflections", sm.Reflection, "user"),
    ("mentor_messages", sm.MentorMessage, "user"), ("attendance", sm.Attendance, "user"),
    ("attendance_history", sm.AttendanceSnapshot, "user"), ("grades", sm.GradeRecord, "user"),
    ("announcements", sm.Announcement, "user"),
]


def _val(v):
    if isinstance(v, (datetime, date, time)):
        return v.isoformat()
    if isinstance(v, Decimal):
        return str(v)
    return v


def _row(obj):
    out = {}
    for f in obj._meta.concrete_fields:
        if f.name == "user":
            continue
        out[f.attname] = _val(getattr(obj, f.attname))
    return out


def export_all(user) -> dict:
    data = {"app": "sanctum", "version": VERSION, "exported_at": datetime.now().isoformat(timespec="seconds"), "sanctum": {}, "finance": {}}
    for key, model, _ in SANCTUM_MODELS:
        data["sanctum"][key] = [_row(o) for o in model.objects.filter(**{"user": user})]
    data["sanctum"]["practice_logs"] = [_row(o) for o in sm.PracticeLog.objects.filter(practice__user=user)]
    data["finance"]["accounts"] = [_row(o) for o in cm.Account.objects.filter(user=user)]
    data["finance"]["categories"] = [_row(o) for o in cm.Category.objects.filter(user=user)]
    txns = cm.Transaction.objects.filter(user=user).prefetch_related("lines")
    data["finance"]["transactions"] = [
        {**_row(t), "lines": [{"account_id": l.account_id, "amount": str(l.amount)} for l in t.lines.all()]} for t in txns]
    data["finance"]["settings"] = [_row(cm.UserSettings.objects.get(user=user))] if cm.UserSettings.objects.filter(user=user).exists() else []
    return data


def transactions_csv(user) -> str:
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["date", "description", "kind", "status", "category", "amount_inr"])
    qs = cm.Transaction.objects.filter(user=user).exclude(kind=cm.TransactionKind.OPENING).select_related("category").prefetch_related("lines__account").order_by("occurred_on", "id")
    for t in qs:
        amt = sum((l.amount for l in t.lines.all() if l.account.kind == cm.AccountKind.EXPENSE), Decimal(0))
        w.writerow([t.occurred_on, t.description, t.kind, t.status, t.category.name if t.category else "", amt])
    return buf.getvalue()


def wipe_sanctum(user):
    """Delete the non-financial data (the ledger is never deleted here)."""
    with dbt.atomic():
        for _, model, _ in SANCTUM_MODELS[1:]:
            model.objects.filter(user=user).delete()
        sm.Notification.objects.filter(user=user).delete()
        sm.VtopImport.objects.filter(user=user).delete()
        sm.Profile.objects.filter(user=user).update(onboarded=False)


class RestoreError(ValueError):
    pass


def _parse(model, row):
    kwargs = {}
    for f in model._meta.concrete_fields:
        if f.name in ("id", "user") or f.attname not in row:
            continue
        v = row[f.attname]
        if v is None:
            kwargs[f.attname] = None
            continue
        t = f.get_internal_type()
        if t == "DateField":
            v = date.fromisoformat(v)
        elif t == "DateTimeField":
            v = datetime.fromisoformat(v)
        elif t == "TimeField":
            v = time.fromisoformat(v)
        elif t == "DecimalField" or f.__class__.__name__ == "MoneyField":
            v = Decimal(v)
        kwargs[f.attname] = v
    return kwargs


def restore_sanctum(user, payload: dict) -> int:
    """Replace this user's sanctum data with the file's. All or nothing."""
    if payload.get("app") != "sanctum" or payload.get("version") != VERSION or "sanctum" not in payload:
        raise RestoreError("This does not look like a Sanctum export.")
    s = payload["sanctum"]
    count = 0
    try:
        with dbt.atomic():
            wipe_sanctum(user)
            idmap: dict[str, dict] = {}

            def make(key, model, extra=None, ref=()):
                nonlocal count
                m = idmap.setdefault(key, {})
                for row in s.get(key, []):
                    kw = _parse(model, row)
                    for fk_attr, fk_key in ref:
                        old = row.get(fk_attr)
                        kw[fk_attr] = idmap[fk_key].get(old) if old is not None else None
                    obj = model.objects.create(user=user, **kw)
                    m[row["id"]] = obj.id
                    count += 1

            prof = s.get("profile", [])
            if prof:
                kw = _parse(sm.Profile, prof[0])
                kw.pop("created_at", None)
                sm.Profile.objects.update_or_create(user=user, defaults=kw)
            make("courses", sm.Course)
            make("ambitions", sm.Ambition)
            make("assessments", sm.Assessment, ref=[("course_id", "courses")])
            make("topics", sm.Topic, ref=[("course_id", "courses")])
            make("milestones", sm.Milestone, ref=[("ambition_id", "ambitions")])
            make("tasks", sm.Task, ref=[("course_id", "courses"), ("ambition_id", "ambitions")])
            make("focus_sessions", sm.FocusSession, ref=[("task_id", "tasks"), ("course_id", "courses")])
            make("events", sm.CalendarEvent, ref=[("course_id", "courses")])
            make("practices", sm.Practice, ref=[("ambition_id", "ambitions")])
            make("urges", sm.Urge)
            make("reflections", sm.Reflection)
            make("mentor_messages", sm.MentorMessage)
            make("attendance", sm.Attendance, ref=[("course_id", "courses")])
            make("attendance_history", sm.AttendanceSnapshot, ref=[("course_id", "courses")])
            make("grades", sm.GradeRecord)
            make("announcements", sm.Announcement)
            for row in s.get("practice_logs", []):
                pid = idmap["practices"].get(row["practice_id"])
                if pid:
                    sm.PracticeLog.objects.get_or_create(practice_id=pid, day=date.fromisoformat(row["day"]), defaults={"note": row.get("note", "")})
                    count += 1
    except (KeyError, ValueError, TypeError, AttributeError, DatabaseError) as exc:
        raise RestoreError(f"The file is damaged or from a different version ({exc}). Nothing was changed.") from exc
    return count


def to_json(data) -> str:
    return json.dumps(data, indent=1, ensure_ascii=False)
