"""Read-side logic: streaks, patterns, today's plan, and the mentor's reasoning.

The mentor is deliberately not a language model. It reads your own records, applies fixed,
explainable rules, and answers in the same tone. Every insight names the data behind it.
"""
from __future__ import annotations

import datetime as dt
from collections import Counter
from dataclasses import dataclass, field
from decimal import Decimal

from django.db.models import Sum
from django.urls import reverse
from django.utils import timezone

from core import dashboard
from core.money import ZERO, fmt_inr

from . import grades, models as sm, wisdom


def today() -> dt.date:
    return timezone.localdate()


def week_start(d: dt.date, start: int = 0) -> dt.date:
    return d - dt.timedelta(days=(d.weekday() - start) % 7)


# --------------------------------------------------------------------------- practices
@dataclass
class PracticeStats:
    practice: sm.Practice
    done_today: bool
    run: int                 # consecutive days up to today (or yesterday)
    week_done: int
    week_target: int
    consistency: int         # percent over the last 28 days (or since start)
    missed_twice: bool
    last_28: list = field(default_factory=list)   # list of (date, bool), oldest first


def practice_stats(practice: sm.Practice, on: dt.date | None = None, logs=None) -> PracticeStats:
    on = on or today()
    if logs is None:
        logs = set(practice.logs.filter(day__gte=on - dt.timedelta(days=400)).values_list("day", flat=True))
    else:
        logs = set(logs)
    done_today = on in logs
    cursor = on if done_today else on - dt.timedelta(days=1)
    run = 0
    while cursor in logs:
        run += 1
        cursor -= dt.timedelta(days=1)
    ws = week_start(on)
    week_done = sum(1 for d in logs if ws <= d <= on)
    span_start = max(practice.started_on, on - dt.timedelta(days=27))
    days = max((on - span_start).days + 1, 1)
    expected = max(Decimal(days) * Decimal(practice.per_week) / 7, Decimal(1))
    done_in_span = sum(1 for d in logs if span_start <= d <= on)
    consistency = int(min(Decimal(100), Decimal(done_in_span) / expected * 100))
    yesterday, before = on - dt.timedelta(days=1), on - dt.timedelta(days=2)
    missed_twice = (
        practice.per_week == 7 and practice.started_on <= before
        and not done_today and yesterday not in logs and before not in logs
    )
    last_28 = [(on - dt.timedelta(days=i), (on - dt.timedelta(days=i)) in logs) for i in range(27, -1, -1)]
    return PracticeStats(practice, done_today, run, week_done, practice.per_week, consistency, missed_twice, last_28)


def practices_overview(user, on=None):
    on = on or today()
    ps = list(sm.Practice.objects.filter(user=user, is_archived=False))
    logs = {}
    for pid, day in sm.PracticeLog.objects.filter(practice__in=ps, day__gte=on - dt.timedelta(days=400)).values_list("practice_id", "day"):
        logs.setdefault(pid, set()).add(day)
    return [practice_stats(p, on, logs.get(p.id, set())) for p in ps]


# --------------------------------------------------------------------------- urges
@dataclass
class UrgePatterns:
    total: int
    pause_rate: int | None
    kept: Decimal
    top_trigger: str | None
    top_trigger_label: str | None
    peak_band: str | None
    by_trigger: list


def _band(hour: int) -> str:
    return ("late night" if hour < 5 else "morning" if hour < 12 else "afternoon" if hour < 17
            else "evening" if hour < 22 else "late night")


def urge_patterns(user, since: dt.date | None = None) -> UrgePatterns:
    qs = sm.Urge.objects.filter(user=user)
    if since:
        qs = qs.filter(occurred_at__date__gte=since)
    rows = list(qs)
    if not rows:
        return UrgePatterns(0, None, ZERO, None, None, None, [])
    counts = Counter(u.trigger for u in rows)
    top, _ = counts.most_common(1)[0]
    held = [u for u in rows if u.outcome != sm.UrgeOutcome.YIELDED]
    kept = sum((u.amount or ZERO for u in held), ZERO)
    bands = Counter(_band(timezone.localtime(u.occurred_at).hour) for u in rows)
    labels = dict(sm.Trigger.choices)
    return UrgePatterns(
        len(rows), int(len(held) * 100 / len(rows)), kept, top, labels.get(top),
        bands.most_common(1)[0][0] if len(rows) >= 3 else None,
        [(labels[k], v) for k, v in counts.most_common()],
    )


# --------------------------------------------------------------------------- focus
def focus_minutes_by_day(user, start: dt.date, end: dt.date) -> dict:
    out = {start + dt.timedelta(days=i): 0 for i in range((end - start).days + 1)}
    for s in sm.FocusSession.objects.filter(user=user, started_at__date__gte=start - dt.timedelta(days=1), started_at__date__lte=end + dt.timedelta(days=1)):
        d = s.day
        if d in out:
            out[d] += s.actual_min
    return out


# --------------------------------------------------------------------------- academics
def course_rows(user):
    courses = list(sm.Course.objects.filter(user=user, is_archived=False).prefetch_related("assessments"))
    rows = []
    for c in courses:
        st = grades.standing(list(c.assessments.all()), c.target_percent)
        rows.append({"course": c, "standing": st, "band": grades.band(st.projected_percent)})
    est = grades.gpa_estimate((r["course"].credits, r["standing"].projected_percent) for r in rows)
    return rows, est


def upcoming_assessments(user, on=None, days=21):
    on = on or today()
    return list(sm.Assessment.objects.filter(
        user=user, scored__isnull=True, due_on__gte=on, due_on__lte=on + dt.timedelta(days=days)
    ).select_related("course").order_by("due_on"))


# --------------------------------------------------------------------------- today
def today_plan(user, on=None) -> dict:
    on = on or today()
    tasks = list(sm.Task.objects.filter(user=user, status=sm.TaskStatus.OPEN).select_related("course"))

    def score(t):
        overdue = 0 if (t.due_on and t.due_on < on) else 1
        planned = 0 if t.planned_for == on else 1
        due = (t.due_on - on).days if t.due_on else 999
        return (planned, overdue, t.weight, due)

    ranked = sorted(tasks, key=score)
    essentials = [t for t in ranked if t.planned_for == on or (t.due_on and t.due_on <= on + dt.timedelta(days=1)) or t.weight == 1][:3]
    rest = [t for t in ranked if t not in essentials][:5]
    revise = list(sm.Topic.objects.filter(user=user, next_review_on__lte=on).select_related("course")[:4])
    pending = [s for s in practices_overview(user, on) if not s.done_today]
    return {
        "essentials": essentials, "rest": rest, "revise": revise, "practices": pending,
        "overdue": sum(1 for t in tasks if t.is_overdue(on)),
        "events": events_on(user, on),
    }


def events_on(user, day: dt.date):
    from django.db.models import Q
    return list(sm.CalendarEvent.objects.filter(user=user).filter(
        Q(on_date=day) | Q(on_date__isnull=True, weekday=day.weekday())).order_by("starts_at"))


# --------------------------------------------------------------------------- insights
@dataclass
class Insight:
    tone: str          # steady | warm | alert
    principle: str     # slug in wisdom.PRINCIPLES
    title: str
    body: str
    action: str = ""
    url: str = ""
    evidence: str = ""

    @property
    def sa(self) -> str:
        return wisdom.principle(self.principle)["sa"].split()[0]


def _money(user, on):
    try:
        return dashboard.home_numbers(user, on)
    except Exception:
        return None


def insights(user, on=None) -> list[Insight]:
    on = on or today()
    out: list[Insight] = []
    plan = today_plan(user, on)

    if plan["overdue"]:
        n = plan["overdue"]
        out.append(Insight("alert", "viveka", f"{n} task{'s' if n != 1 else ''} slipped past its date",
                           "Do not carry all of them. Pick the one that matters most, finish it, and move or release the rest.",
                           "Review tasks", reverse("tasks") + "?view=overdue", f"{n} open tasks with a due date before today"))

    ups = upcoming_assessments(user, on, days=10)
    if ups:
        a = ups[0]
        left = (a.due_on - on).days
        due_topics = sm.Topic.objects.filter(user=user, course=a.course, next_review_on__lte=on).count()
        body = f"{a.course.name} {a.title} is in {left} day{'s' if left != 1 else ''}. "
        body += (f"{due_topics} topic{'s are' if due_topics != 1 else ' is'} due for recall; begin there." if due_topics
                 else "Write the topics you must cover, so recall can be scheduled.")
        out.append(Insight("steady" if left > 3 else "alert", "karma", f"{a.title} approaches", body,
                           "Open the course", reverse("course_detail", args=[a.course_id]), f"Due {a.due_on:%d %b}"))

    week_start_day = week_start(on)
    mins = sum(focus_minutes_by_day(user, week_start_day, on).values())
    target = user.profile.daily_focus_target_min * 5
    days_in = (on - week_start_day).days + 1
    if days_in >= 3 and mins < target * 0.35:
        out.append(Insight("warm", "abhyasa", "Focused time is light this week",
                           f"{mins} minutes so far against a weekly aim of {target}. One honest twenty-five-minute session today will change the shape of the week.",
                           "Begin a session", reverse("focus"), f"{mins} min logged since {week_start_day:%a}"))
    elif mins >= target:
        out.append(Insight("steady", "karma", "You have met your focus aim for the week",
                           "Well done. Rest is part of the discipline. Protect it as carefully as the work.", "", "", f"{mins} min"))

    for s in practices_overview(user, on):
        if s.missed_twice:
            out.append(Insight("warm", "abhyasa", f"“{s.practice.name}” has slipped two days",
                               f"Missing once is life; missing twice is a pattern forming. Do the smallest version today: {s.practice.smallest_version or 'two minutes is enough'}.",
                               "Mark it done", reverse("practices"), f"No log on {on - dt.timedelta(days=1):%d %b} or {on - dt.timedelta(days=2):%d %b}"))
            break

    pat = urge_patterns(user, on - dt.timedelta(days=30))
    if pat.total >= 3 and pat.top_trigger_label:
        extra = f" It tends to come in the {pat.peak_band}." if pat.peak_band else ""
        out.append(Insight("steady", "indriya", f"Your most common trigger is {pat.top_trigger_label.lower()}",
                           f"{pat.total} urges noted in 30 days; you paused or redirected {pat.pause_rate}% of them.{extra} Decide in advance what you will do when it appears.",
                           "See the pattern", reverse("urges"), f"Held-back spend: {fmt_inr(pat.kept)}" if pat.kept else ""))

    money = _money(user, on)
    if money is not None:
        if money.safe_per_day < 0:
            out.append(Insight("alert", "vairagya", "The month is stretched",
                               "You have less to spend than there are days. Pause wants, keep essentials, and look for the one cost you can remove.",
                               "See the numbers", reverse("home"), f"{fmt_inr(money.safe_per_day)} a day"))
        elif money.month_savings_rate is not None and money.month_in > 0 and money.month_savings_rate < Decimal("0.1"):
            out.append(Insight("warm", "vairagya", "Savings are below ten percent",
                               "Pay yourself first: move your share the moment money arrives, then live on the rest.",
                               "Record money in", reverse("money_in"), f"Rate this month: {money.month_savings_rate * 100:.0f}%"))
        if money.months_covered is not None and not money.reserve_funded:
            out.append(Insight("steady", "viveka", "Build the reserve before reaching for returns",
                               "An emergency reserve lets you stay calm when surprises arrive. Fund it first, invest after.",
                               "Plan the future", reverse("wealth"), f"{money.months_covered:.1f} months covered"))

    from .vtop import sync as vsync
    if vsync.link_for(user):
        rows, threshold, confirmed = vsync.attendance_rows(user)
        below = [r for r in rows if r["state"] == "below"]
        if below:
            r = below[0]
            extra = f" Attending the next {r['must_attend']} keeps the rule." if r["must_attend"] else " Confirm the rule in VTOP permissions to see how many classes it takes."
            out.append(Insight("alert", "viveka", f"{r['a'].course.name} attendance is under {threshold:.0f}%",
                               f"{r['a'].attended} of {r['a'].total} classes, from VTOP.{extra} Decide now which classes are non-negotiable.",
                               "See attendance", reverse("vtop"), f"VTOP capture of {r['a'].synced_at:%d %b}"))

    last = sm.Reflection.objects.filter(user=user).order_by("-day").first()
    if last is None or (on - last.day).days >= 3:
        out.append(Insight("steady", "samatvam", "A quiet review would help",
                           "Five minutes of honest reflection steadies the next few days.", "Reflect", reverse("reflect"), "No review in 3 days" if last else "No review yet"))

    if not out:
        out.append(Insight("steady", "karma", "The field is clear",
                           wisdom.pick(wisdom.DAWN, on), "Plan the day", reverse("tasks"), ""))
    order = {"alert": 0, "warm": 1, "steady": 2}
    out.sort(key=lambda i: order[i.tone])
    return out


# --------------------------------------------------------------------------- mentor reply
def _plan_text(user, on):
    plan = today_plan(user, on)
    lines = []
    if plan["essentials"]:
        lines.append("Three things that deserve you today:")
        for t in plan["essentials"]:
            lines.append(f"• {t.title}" + (f" ({t.course.name})" if t.course else ""))
    else:
        lines.append("Nothing is pressing. Choose one task that moves a long-term ambition and make it the day's anchor.")
    if plan["revise"]:
        lines.append(f"Recall due: {', '.join(t.title for t in plan['revise'][:3])}.")
    if plan["practices"]:
        lines.append(f"Still open: {', '.join(s.practice.name for s in plan['practices'][:3])}.")
    lines.append("Do the first one before opening anything else. One focus session of twenty-five minutes is enough to begin.")
    return "\n".join(lines)


def _failure_text(user, on):
    rows, _ = course_rows(user)
    weak = [r for r in rows if r["standing"].current_percent is not None and r["standing"].current_percent < r["course"].target_percent]
    s = wisdom.pick(wisdom.FAILURE, on) + "\n\nA clear way to look at it:\n1. What happened, in one factual sentence.\n2. The cause you controlled (preparation, method, sleep), and the cause you did not.\n3. One change you will make before the next assessment."
    if weak:
        r = weak[0]
        need = r["standing"].needed_percent
        if need is not None:
            reach = "within reach" if need <= 100 else "out of reach as set, so adjust the target honestly"
            s += f"\n\nYour data: {r['course'].name} stands at {r['standing'].current_percent:.0f}% against a target of {r['course'].target_percent}%. To still get there, the remaining work must average {min(need, Decimal(999)):.0f}%, which is {reach}."
    return s


def _spend_text(user, on):
    n = _money(user, on)
    s = wisdom.pick(wisdom.SPEND_PAUSE, on)
    if n is not None:
        s += f"\n\nToday you have {fmt_inr(n.safe_left_today)} left of a {fmt_inr(n.safe_per_day)} daily allowance."
    return s + "\n\nIf you still want it after ten minutes and it fits, buy it without guilt. If not, log the urge: the pattern is worth more than the item."


def _distracted_text(user, on):
    pat = urge_patterns(user, on - dt.timedelta(days=30))
    s = wisdom.pick(wisdom.DRIFT, on) + "\n\nTry this: close the tab you are in. Write the one task on paper. Set a ten-minute timer and work only on that. When it ends, decide whether to continue."
    if pat.top_trigger_label:
        s += f"\n\nYour logged pattern points to {pat.top_trigger_label.lower()} as the usual trigger. Plan your response before it arrives."
    return s


def _exam_text(user, on):
    ups = upcoming_assessments(user, on, 30)
    if not ups:
        return "No dated assessment is on record. Add the next CAT or FAT under Vidya and I will build a recall schedule backwards from it."
    a = ups[0]
    left = (a.due_on - on).days
    due = sm.Topic.objects.filter(user=user, course=a.course, next_review_on__lte=on).count()
    total = sm.Topic.objects.filter(user=user, course=a.course).count()
    s = f"Next: {a.course.name} {a.title} on {a.due_on:%d %b}, {left} day{'s' if left != 1 else ''} away. "
    if total:
        s += f"You have {total} topics listed and {due} due for recall today. "
        per = max(1, -(-total // max(left, 1)))
        s += f"Cover about {per} topic{'s' if per != 1 else ''} a day to finish with a buffer."
    else:
        s += "List its topics so I can pace them across the days left."
    return s


def _calm_text(user, on):
    return ("Samatvam begins with the body. Breathe in for four, hold for four, out for six, six times.\n\n"
            "Then write everything on your mind, sort it into 'can act today' and 'cannot control', and act only on the first list. "
            "You do not need to solve the semester tonight, only to choose the next action.")


def _attendance_text(user, on):
    from .vtop import sync as vsync
    rows, threshold, confirmed = vsync.attendance_rows(user)
    if not rows:
        return "I have no attendance from VTOP yet. Sync the attendance page under VTOP and I can tell you exactly where you stand."
    lines = []
    for r in sorted(rows, key=lambda r: r["computed"] or 0)[:4]:
        s = f"• {r['a'].course.name} {r['a'].component}: {r['a'].attended}/{r['a'].total}"
        if confirmed:
            s += f", attend the next {r['must_attend']}" if r["state"] == "below" else f", room to miss {r['can_miss']}"
        lines.append(s)
    head = "From your last VTOP capture (lowest first):"
    tail = ("\n\nRoom to miss is not a target. Attendance is cheap preparation; spend absences only on what truly matters."
            if confirmed else "\n\nConfirm the attendance rule in VTOP permissions and I will add how many classes you can miss or must attend.")
    return head + "\n" + "\n".join(lines) + tail


def _wisdom_text(user, on):
    p = wisdom.PRINCIPLES[on.toordinal() % len(wisdom.PRINCIPLES)]
    return f"{p['sa']} · {p['name']}\n{p['idea']}\n\nIn practice: {p['practice']}"


INTENTS = [
    (("attendance", "bunk", "skip class", "miss class", "debar", "75%"), _attendance_text),
    (("plan", "today", "what should i", "prioriti", "organi"), _plan_text),
    (("fail", "failed", "bad mark", "low mark", "poor result", "did badly", "disappoint", "arrear", "backlog"), _failure_text),
    (("spend", "buy", "bought", "purchase", "impulse", "swiggy", "zomato", "order", "money", "afford"), _spend_text),
    (("distract", "procrastin", "scroll", "can't focus", "cant focus", "focus", "lazy", "phone", "reel"), _distracted_text),
    (("exam", "cat", "fat", "revise", "revision", "study", "quiz"), _exam_text),
    (("anxious", "anxiety", "stress", "overwhelm", "panic", "worried", "afraid", "scared", "burnout"), _calm_text),
    (("gita", "krishna", "karma", "dharma", "viveka", "philosoph", "wisdom"), _wisdom_text),
]


def mentor_reply(user, text: str, on=None) -> str:
    on = on or today()
    low = text.lower()
    for keys, fn in INTENTS:
        if any(k in low for k in keys):
            return fn(user, on)
    top = insights(user, on)[0]
    return (f"I do not have a rule for that, so here is what your records say matters most right now.\n\n{top.title}. {top.body}\n\n"
            "Ask me to plan today, help with a bad result, check a purchase, pace an exam, or steady you when things feel heavy.")
