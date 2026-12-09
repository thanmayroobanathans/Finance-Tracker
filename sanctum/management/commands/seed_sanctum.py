"""Fill the demo user's study, task, practice and goal data so every screen has something to show."""
import datetime as dt
from decimal import Decimal

from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

from core import models as cm
from sanctum import models as sm


class Command(BaseCommand):
    help = "Add demo academic, task, practice, goal and reflection data for an existing user (default: demo)."

    def add_arguments(self, parser):
        parser.add_argument("--user", default="demo")

    def handle(self, *args, user, **opts):
        try:
            u = cm.User.objects.get(username=user)
        except cm.User.DoesNotExist as exc:
            raise CommandError(f"No user '{user}'. Run seed_demo first.") from exc
        today = timezone.localdate()
        d = lambda n: today + dt.timedelta(days=n)
        sm.Profile.objects.update_or_create(user=u, defaults=dict(
            display_name="Arjun", semester=1, onboarded=True, daily_focus_target_min=120,
            intention="Build a strong foundation, stay financially independent, and become someone my future self respects."))
        if sm.Course.objects.filter(user=u).exists():
            self.stdout.write("Already seeded.")
            return
        courses = {}
        for code, name, cr, kind, tgt in [
            ("MAT1001", "Calculus and Linear Algebra", 4, "theory", 85), ("PHY1001", "Engineering Physics", 4, "embedded", 80),
            ("MEE1001", "Engineering Thermodynamics", 3, "theory", 85), ("MEE1003", "Engineering Graphics", 3, "embedded", 80),
        ]:
            courses[code] = sm.Course.objects.create(user=u, code=code, name=name, credits=cr, kind=kind, target_percent=tgt)
        mat, phy, thermo, graphics = courses.values()
        for c, title, kind, w, mx, sc, due in [
            (mat, "CAT 1", "cat", 15, 50, 41, d(-20)), (mat, "CAT 2", "cat", 15, 50, None, d(4)), (mat, "FAT", "fat", 40, 100, None, d(45)),
            (phy, "CAT 1", "cat", 15, 50, 33, d(-18)), (phy, "Lab record", "lab", 20, 20, 17, d(-5)), (phy, "CAT 2", "cat", 15, 50, None, d(6)),
            (thermo, "CAT 1", "cat", 15, 50, 28, d(-19)), (thermo, "Quiz 1", "quiz", 5, 10, 8, d(-9)), (thermo, "CAT 2", "cat", 15, 50, None, d(2)),
            (graphics, "Sheet 1", "da", 10, 20, 18, d(-12)), (graphics, "CAT 1", "cat", 15, 50, 40, d(-17)),
        ]:
            sm.Assessment.objects.create(user=u, course=c, title=title, kind=kind, weight=w, max_marks=mx, scored=sc, due_on=due)
        for c, titles in [(thermo, ["Zeroth and first law", "Entropy", "Carnot cycle", "Availability"]), (mat, ["Eigenvalues", "Taylor series", "Partial derivatives"])]:
            for i, t in enumerate(titles):
                sm.Topic.objects.create(user=u, course=c, title=t, next_review_on=d(-1 if i < 2 else i), interval_days=3 if i else 0)
        amb = sm.Ambition.objects.create(user=u, title="End the year with a 9.0 CGPA", area="academic", target_date=d(240),
                                         why="Keep every door open for core-sector placements.", metric_unit="CGPA",
                                         metric_start=Decimal("7.5"), metric_current=Decimal("8.2"), metric_target=Decimal("9.0"))
        for t, due, done in [("Top 3 in every CAT 1", d(-15), d(-15)), ("Clear Thermodynamics revision cycle", d(30), None), ("Finish lab records on time", d(60), None)]:
            sm.Milestone.objects.create(user=u, ambition=amb, title=t, due_on=due, done_on=done)
        sm.Ambition.objects.create(user=u, title="Save ₹25,000 by December", area="wealth", target_date=d(280), why="A cushion that lets me say no.")
        sm.Ambition.objects.create(user=u, title="Learn CAD to a professional level", area="skill", target_date=d(180), why="It is the language of my field.")
        for title, w, due, planned in [("Thermodynamics problem set 3", 1, d(1), d(0)), ("Revise Taylor series", 1, d(2), d(0)), ("Engineering Graphics sheet 2", 2, d(3), None),
                                       ("Email faculty about lab slot", 3, d(-1), None), ("Plan semester budget", 2, None, d(1)), ("Watch SolidWorks tutorial", 3, None, None)]:
            sm.Task.objects.create(user=u, title=title, weight=w, due_on=due, planned_for=planned, ambition=amb if "Tutorial" in title.title() else None,
                                   course=thermo if "Thermo" in title else None, est_minutes=45)
        for i, (name, kind, per, why, cue, small) in enumerate([
            ("Morning walk or run", "build", 5, "Energy for the whole day", "After waking, before the phone", "Walk to the end of the lane"),
            ("Two hours of deep study", "build", 6, "Real understanding, not cramming", "After lunch, library", "One 25-minute session"),
            ("No reels before noon", "release", 7, "Protect the morning", "When I reach for the phone", "Put it in another room"),
        ]):
            p = sm.Practice.objects.create(user=u, name=name, kind=kind, per_week=per, why=why, cue=cue, smallest_version=small, started_on=d(-35), ambition=amb if i == 1 else None)
            for k in range(0, 28):
                if (k * 7 + i * 3) % 10 < 7 and not (i == 2 and k < 2):
                    sm.PracticeLog.objects.create(practice=p, day=d(-k))
        now = timezone.now()
        for k, mins in enumerate([50, 25, 75, 0, 100, 60, 45, 30, 85, 20, 55, 0, 70, 40]):
            if mins:
                sm.FocusSession.objects.create(user=u, started_at=now - dt.timedelta(days=k, hours=2), planned_min=25, actual_min=mins, completed=True, depth=3 + k % 3, drifts=k % 4, course=thermo)
        for k, (trig, out, amt) in enumerate([("boredom", "paused", "180"), ("fomo", "yielded", "350"), ("boredom", "redirected", "120"), ("stress", "paused", "90"), ("boredom", "yielded", "150")]):
            sm.Urge.objects.create(user=u, trigger=trig, outcome=out, amount=Decimal(amt), occurred_at=now - dt.timedelta(days=k * 4, hours=k), intensity=2 + k % 3)
        for k in range(1, 10):
            sm.Reflection.objects.create(user=u, day=d(-k), mood=2 + (k * 3) % 4, energy=2 + (k * 5) % 4, action="Worked through two units with full attention." if k % 2 else "A steady day.",
                                         attachment="Drifted to my phone after dinner." if k % 3 == 0 else "", learning="Starting before I feel ready works.", tomorrow="Begin with the hardest problem.")
        for title, kind, wd, st, en, loc in [("Engineering Thermodynamics", "class", 0, "09:00", "09:50", "SJT 402"), ("Calculus", "class", 1, "10:00", "10:50", "TT 301"),
                                             ("Physics Lab", "class", 2, "14:00", "16:00", "Lab block"), ("Engineering Graphics", "class", 3, "11:00", "12:50", "CDMM")]:
            sm.CalendarEvent.objects.create(user=u, title=title, kind=kind, weekday=wd, starts_at=st, ends_at=en, location=loc)
        self.stdout.write(self.style.SUCCESS("Sanctum demo data added."))
