"""VTOP screens. The website never contacts VTOP and never receives a VTOP password, cookie or session:
data is brought in by paste or upload, or by an on-device companion the student runs themselves."""
from __future__ import annotations

import base64
import hashlib
import json
import secrets

from django.conf import settings
from django.contrib import messages
from django.contrib.staticfiles import finders
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST
from urllib.parse import quote

from .. import charts, engine, models as sm
from ..views import sanctum_view
from . import schema, sync
from .tables import Table, from_any

MAX_BYTES = 3_000_000


def _need_link(request):
    return sync.link_for(request.user)


def _token_hash(raw: str) -> str:
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


# --------------------------------------------------------------------------- dashboard
@sanctum_view
def dashboard(request):
    user = request.user
    link = _need_link(request)
    if link is None:
        return redirect("vtop_connect")
    on = engine.today()
    att, threshold, confirmed = sync.attendance_rows(user)
    today_classes = [e for e in engine.events_on(user, on) if e.kind == "class"]
    load = sync.workload(user, on)
    load_chart = charts.bars([round(v["classes"] + v["prep"], 1) for v in load.values()], [d.strftime("%d") for d in load], unit=" h")
    trends = []
    for c in sm.Course.objects.filter(user=user, is_archived=False):
        marks = [a for a in c.assessments.exclude(scored__isnull=True).order_by("due_on", "id")]
        if len(marks) >= 2:
            trends.append({"course": c, "chart": charts.line([("Score %", [float(a.scored / a.max_marks * 100) for a in marks])],
                                                         labels=[marks[0].title, marks[-1].title], fmt="{:.0f}%")})
    gpa, credits = sync.gpa_from_grades(user)
    graded_weight = {}
    for a in sm.Assessment.objects.filter(user=user, source="vtop").exclude(scored__isnull=True):
        graded_weight[a.course_id] = graded_weight.get(a.course_id, 0) + a.weight
    return render(request, "sanctum/vtop/dashboard.html", {
        "link": link, "health": sync.health(user), "fresh": sync.freshness(user),
        "att": att, "threshold": threshold, "confirmed": confirmed, "today_classes": today_classes,
        "studies": sync.study_suggestions(user, on), "load_chart": load_chart,
        "load_peak": max(load.items(), key=lambda kv: kv[1]["classes"] + kv[1]["prep"]) if load else None,
        "deadlines": sm.Assessment.objects.filter(user=user, scored__isnull=True, due_on__gte=on).select_related("course").order_by("due_on")[:8],
        "trends": trends[:6], "gpa": gpa, "credits": credits, "grades": sm.GradeRecord.objects.filter(user=user)[:30],
        "announcements": sm.Announcement.objects.filter(user=user)[:5],
        "pending": sm.VtopImport.objects.filter(user=user, status="preview").count(), "today": on,
    })


# --------------------------------------------------------------------------- connect, permissions, disconnect
@sanctum_view
def connect(request):
    link = _need_link(request)
    if request.method == "POST":
        scopes = [c for c in request.POST.getlist("scopes") if c in schema.CATEGORIES]
        if not scopes:
            messages.error(request, "Choose at least one kind of data to allow.")
            return redirect("vtop_connect")
        if link is None:
            sm.VtopLink.objects.create(user=request.user, scopes=scopes)
        else:
            link.scopes = scopes
            link.save(update_fields=["scopes"])
        messages.success(request, "Connected. Now sign in to VTOP to bring your data across.")
        return redirect("vtop_capture")
    return render(request, "sanctum/vtop/connect.html", {"link": link, "categories": [(c, schema.LABELS[c]) for c in schema.CATEGORIES],
                                                          "vtop_url": settings.VTOP_LOGIN_URL})


@sanctum_view
def vtop_settings(request):
    link = _need_link(request)
    if link is None:
        return redirect("vtop_connect")
    new_token = None
    if request.method == "POST":
        action = request.POST.get("action")
        if action == "app_token":
            raw = secrets.token_urlsafe(32)
            link.device_token_hash = _token_hash(raw)
            link.device_token_created = timezone.now()
            link.device_token_used = None
            link.save(update_fields=["device_token_hash", "device_token_created", "device_token_used"])
            new_token = raw
            messages.success(request, "App key created. Copy it now — it is shown only once.")
        elif action == "app_revoke":
            link.device_token_hash = ""
            link.device_token_created = None
            link.device_token_used = None
            link.save(update_fields=["device_token_hash", "device_token_created", "device_token_used"])
            messages.success(request, "App key revoked. The Android app can no longer sync until you create a new one.")
            return redirect("vtop_settings")
        else:
            link.scopes = [c for c in request.POST.getlist("scopes") if c in schema.CATEGORIES] or link.scopes
            try:
                link.attendance_threshold = max(1, min(100, int(request.POST.get("threshold", 75))))
            except ValueError:
                pass
            link.threshold_confirmed = request.POST.get("threshold_confirmed") == "on"
            link.tasks_from_assignments = request.POST.get("tasks_from_assignments") == "on"
            link.save()
            messages.success(request, "Saved.")
            return redirect("vtop_settings")
    pairing = None
    if new_token:
        base = request.build_absolute_uri("/").rstrip("/")
        pairing = base64.urlsafe_b64encode(f"{base}\n{new_token}".encode("utf-8")).decode("ascii")
    return render(request, "sanctum/vtop/settings.html", {
        "link": link, "categories": [(c, schema.LABELS[c]) for c in schema.CATEGORIES],
        "health": sync.health(request.user), "new_token": new_token, "pairing": pairing,
        "app_base": request.build_absolute_uri("/").rstrip("/"),
        "token_active": bool(link.device_token_hash)})


@sanctum_view
@require_POST
def disconnect(request):
    user = request.user
    erase = request.POST.get("erase") == "1"
    sm.VtopLink.objects.filter(user=user).delete()
    sm.VtopImport.objects.filter(user=user).delete()
    if erase:
        sm.Attendance.objects.filter(user=user).delete()
        sm.AttendanceSnapshot.objects.filter(user=user).delete()
        sm.GradeRecord.objects.filter(user=user).delete()
        sm.Announcement.objects.filter(user=user).delete()
        sm.CalendarEvent.objects.filter(user=user, source="vtop").delete()
        sm.Task.objects.filter(user=user, source="vtop").delete()
        sm.Assessment.objects.filter(user=user, source="vtop").delete()
        sm.Course.objects.filter(user=user, source="vtop").update(is_archived=True)
        messages.success(request, "Disconnected. VTOP-sourced records were erased; your own entries were kept.")
    else:
        messages.success(request, "Disconnected. Records already imported stay, marked as from VTOP.")
    return redirect("vtop_connect")


# --------------------------------------------------------------------------- capture: paste/upload, bookmarklet, receiver
def bookmarklet(request) -> str:
    src = open(finders.find("js/vtop-capture.js"), encoding="utf-8").read()
    words = sorted({a for f in schema.FIELDS.values() for al in f.values() for a in al if len(a) >= 4} | {"slot", "code", "date", "grade", "type"})
    origin = request.build_absolute_uri("/").rstrip("/")
    src = src.replace("__ORIGIN__", origin).replace("__WORDS__", json.dumps(words))
    src = "\n".join(l for l in src.splitlines() if not l.strip().startswith("//"))
    return "javascript:" + quote(src, safe="")


@sanctum_view
def capture(request):
    link = _need_link(request)
    if link is None:
        return redirect("vtop_connect")
    user = request.user
    if request.method == "POST":
        upload = request.FILES.get("file")
        if upload is not None:
            if upload.size > MAX_BYTES:
                messages.error(request, "That file is larger than 3 MB. Save only the page with the table.")
                return redirect("vtop_capture")
            data = upload.read().decode("utf-8", errors="replace")
        else:
            data = request.POST.get("text", "")[:MAX_BYTES]
        if not data.strip():
            messages.error(request, "Paste a table or choose a saved page.")
            return redirect("vtop_capture")
        only = request.POST.get("category") or None
        only = only if only in schema.CATEGORIES else None
        hint = sm.Course.objects.filter(user=user, pk=request.POST.get("course") or 0).first()
        tables = _payload_tables(data) or from_any(data)
        return _stage_and_report(request, tables, "file" if upload else "paste", only, hint)
    scoped = [(c, schema.LABELS[c]) for c in schema.CATEGORIES if c in link.scopes]
    return render(request, "sanctum/vtop/capture.html", {
        "link": link, "bookmarklet": bookmarklet(request), "vtop_url": settings.VTOP_LOGIN_URL,
        "categories": scoped, "datasets": scoped,
        "courses": sm.Course.objects.filter(user=user, is_archived=False), "username": user.get_username(),
        "health": sync.health(user), "fresh": sync.freshness(user),
        "pending": sm.VtopImport.objects.filter(user=user, status="preview").count(),
    })


def _payload_tables(data: str):
    """The bookmarklet's 'copy' fallback produces JSON; accept it in the paste box."""
    s = data.strip()
    if not s.startswith("{"):
        return None
    try:
        obj = json.loads(s)
    except ValueError:
        return None
    return _tables_from_payload(obj)


def _tables_from_payload(obj):
    if not isinstance(obj, dict) or obj.get("kind") != "sanctum-vtop-capture" or not isinstance(obj.get("tables"), list):
        return None
    out = []
    for t in obj["tables"][:60]:
        rows = t.get("rows") if isinstance(t, dict) else None
        if not isinstance(rows, list):
            continue
        clean_rows = [[str(c)[:500] for c in r[:40]] for r in rows[:800] if isinstance(r, list)]
        out.append(Table(rows=clean_rows, context=str(t.get("context", ""))[:300]))
    return out


def _stage_and_report(request, tables, origin, only=None, hint=None, as_json=False):
    cap = schema.capture(tables, engine.today(), only=only, course_code=hint.code if hint else None)
    if not cap.found:
        msg = (f"Read {cap.tables_seen} table{'s' if cap.tables_seen != 1 else ''}, but none looked like VTOP academic data. "
               "Nothing was imported. Open the page that shows the table itself, then try again.")
        sm.VtopImport.objects.create(user=request.user, category=only or "unknown", origin=origin, status="failed", message=msg[:300])
        if as_json:
            return JsonResponse({"ok": False, "error": msg}, status=422)
        messages.error(request, msg)
        return redirect("vtop_capture")
    try:
        made = sync.stage(request.user, cap, origin, hint)
    except sync.RateLimited as exc:
        if as_json:
            return JsonResponse({"ok": False, "error": str(exc)}, status=429)
        messages.error(request, str(exc))
        return redirect("vtop_capture")
    previews = [m for m in made if m.status == "preview"]
    if as_json:
        return JsonResponse({"ok": True, "imports": [{"id": m.id, "category": schema.LABELS.get(m.category, m.category), "status": m.status,
                                                      "counts": m.counts, "message": m.message} for m in made],
                             "next": reverse("vtop_import", args=[previews[0].id]) if len(previews) == 1 else reverse("vtop_imports")})
    if len(previews) == 1 and len(made) == 1:
        return redirect("vtop_import", pk=previews[0].id)
    for m in made:
        if m.status == "failed":
            messages.error(request, f"{schema.LABELS.get(m.category, m.category)}: {m.message}")
    return redirect("vtop_imports")


@sanctum_view
def receive(request):
    """Target window for the in-browser capture. Only messages from the VTOP origins you configured are accepted."""
    if request.method == "POST":
        if _need_link(request) is None:
            return JsonResponse({"ok": False, "error": "Connect VTOP in Sanctum first."}, status=403)
        if len(request.body) > MAX_BYTES:
            return JsonResponse({"ok": False, "error": "Capture too large."}, status=413)
        try:
            tables = _tables_from_payload(json.loads(request.body))
        except ValueError:
            tables = None
        if tables is None:
            return JsonResponse({"ok": False, "error": "That was not a Sanctum capture."}, status=400)
        return _stage_and_report(request, tables, "browser", as_json=True)
    return render(request, "sanctum/vtop/receive.html", {"origins": settings.VTOP_ORIGINS})


@csrf_exempt
@require_POST
def receive_token(request):
    """Token-authenticated import for the Android companion app.

    The app logs the student into VTOP on their own device, reads the tables on a page, and POSTs them
    here with the import key (header 'X-Sanctum-Token'). The key is import-only and revocable; no VTOP or
    Sanctum password is ever sent. Non-conflicting rows are applied; conflicts are staged for review on the
    website. Authentication is the secret key, so CSRF (a cookie-session protection) does not apply.
    """
    raw = (request.headers.get("X-Sanctum-Token") or "").strip()
    if not raw:
        auth = request.headers.get("Authorization", "")
        if auth.lower().startswith("bearer "):
            raw = auth[7:].strip()
    if not raw:
        return JsonResponse({"ok": False, "error": "Missing app key."}, status=401)
    link = sm.VtopLink.objects.filter(device_token_hash=_token_hash(raw)).first()
    if link is None:
        return JsonResponse({"ok": False, "error": "This app key is not valid. Create a new one in Sanctum under VTOP settings."}, status=401)
    if len(request.body) > MAX_BYTES:
        return JsonResponse({"ok": False, "error": "Capture too large."}, status=413)
    try:
        tables = _tables_from_payload(json.loads(request.body))
    except ValueError:
        tables = None
    if tables is None:
        return JsonResponse({"ok": False, "error": "That was not a Sanctum capture."}, status=400)

    link.device_token_used = timezone.now()
    link.save(update_fields=["device_token_used"])
    user = link.user
    cap = schema.capture(tables, engine.today())
    cap.found = {c: ex for c, ex in cap.found.items() if c in link.scopes}
    if not cap.found:
        return JsonResponse({"ok": False, "error": "No VTOP academic table was recognised on that page."}, status=422)
    try:
        made = sync.stage(user, cap, "app")
    except sync.RateLimited as exc:
        return JsonResponse({"ok": False, "error": str(exc)}, status=429)
    applied = staged = conflicts = 0
    categories = []
    for imp in made:
        if imp.status != "preview":
            continue
        categories.append(schema.LABELS.get(imp.category, imp.category))
        if imp.counts.get("conflict"):
            conflicts += 1
            staged += 1
        else:
            plan = sync.apply_import(imp, {})
            applied += plan.summary["create"] + plan.summary["update"]
    return JsonResponse({"ok": True, "applied": applied, "staged": staged, "conflicts": conflicts,
                         "categories": categories,
                         "message": f"{applied} applied"
                                    + (f", {conflicts} need review on the website" if conflicts else "")})


# --------------------------------------------------------------------------- imports: preview, conflicts, apply
@sanctum_view
def imports(request):
    items = sm.VtopImport.objects.filter(user=request.user)[:40]
    return render(request, "sanctum/vtop/imports.html", {"items": items, "labels": schema.LABELS})


@sanctum_view
def import_detail(request, pk):
    imp = get_object_or_404(sm.VtopImport, pk=pk, user=request.user)
    plan = sync.run(request.user, imp.category, imp.rows, dry=True, link=sync.link_for(request.user)) if imp.status == "preview" else None
    if request.method == "POST" and imp.status == "preview":
        if request.POST.get("action") == "discard":
            sync.discard(imp)
            messages.info(request, "Discarded. Nothing was changed.")
            return redirect("vtop_imports")
        res = {k[4:]: v for k, v in request.POST.items() if k.startswith("res:") and v in ("vtop", "mine")}
        try:
            result = sync.apply_import(imp, res)
        except Exception as exc:  # noqa: BLE001 - report the failure honestly, nothing was half-applied (atomic)
            imp.status, imp.message = "failed", f"Could not apply: {exc}"[:300]
            imp.save(update_fields=["status", "message", "updated_at"])
            messages.error(request, "Applying failed and nothing was changed. " + str(exc)[:160])
            return redirect("vtop_import", pk=imp.pk)
        s = result.summary
        kept = sum(1 for c in result.changes if c.action == "conflict")
        messages.success(request, f"{schema.LABELS[imp.category]}: {s['create']} added, {s['update']} updated, {s['same']} unchanged"
                                  + (f", {kept} kept as yours" if kept else "") + ".")
        return redirect("vtop")
    return render(request, "sanctum/vtop/import.html", {"imp": imp, "plan": plan, "label": schema.LABELS.get(imp.category, imp.category)})


# --------------------------------------------------------------------------- planning actions
@sanctum_view
@require_POST
def add_plan(request, pk):
    a = get_object_or_404(sm.Assessment, pk=pk, user=request.user)
    n = sync.add_study_plan(request.user, a, engine.today())
    messages.success(request, f"{n} revision session{'s' if n != 1 else ''} added to Karma." if n else "Those sessions are already planned.")
    return redirect(request.POST.get("next") or "vtop")

