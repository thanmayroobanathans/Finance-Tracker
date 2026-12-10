"""Sanctum: everything that is not money. Each row belongs to one user and nothing is shared.

Finance stays in ``core`` (double-entry ledger). This app holds the academic, productivity,
self-governance, goal and reflection data, plus the mentor's private conversation.
"""
from __future__ import annotations

import datetime as dt
from decimal import Decimal

from django.conf import settings
from django.db import models
from django.db.models import Q
from django.utils import timezone

from core.fields import MoneyField


def _in(field: str, choices) -> Q:
    return Q(**{f"{field}__in": [v for v, _ in choices.choices]})


class Source(models.TextChoices):
    USER = "user", "You"
    VTOP = "vtop", "VTOP"


class Owned(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="%(class)s_set")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        abstract = True


# --------------------------------------------------------------------------- profile
class Profile(models.Model):
    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="profile")
    display_name = models.CharField(max_length=40, blank=True)
    programme = models.CharField(max_length=80, default="B.Tech Mechanical Engineering")
    campus = models.CharField(max_length=60, default="VIT Vellore")
    semester = models.PositiveSmallIntegerField(default=1)
    intention = models.CharField(max_length=200, blank=True, help_text="Why you are here, in your own words")
    daily_focus_target_min = models.PositiveSmallIntegerField(default=120)
    reduce_motion = models.BooleanField(default=False)
    quiet_mentor = models.BooleanField(default=False, help_text="Show fewer reflections and prompts")
    onboarded = models.BooleanField(default=False)
    week_start = models.PositiveSmallIntegerField(default=0, help_text="0 = Monday")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "sanctum_profile"
        constraints = [models.CheckConstraint(condition=Q(semester__gte=1, semester__lte=12), name="profile_semester_1_12")]

    def __str__(self):
        return self.display_name or self.user.get_username()

    @property
    def greeting_name(self):
        return self.display_name or self.user.get_username()


# --------------------------------------------------------------------------- academics (Vidya)
class CourseKind(models.TextChoices):
    THEORY = "theory", "Theory"
    LAB = "lab", "Lab"
    EMBEDDED = "embedded", "Theory + lab"
    PROJECT = "project", "Project"


class Course(Owned):
    Kind = CourseKind
    code = models.CharField(max_length=16, blank=True)
    name = models.CharField(max_length=100)
    credits = models.PositiveSmallIntegerField(default=3)
    kind = models.CharField(max_length=10, choices=Kind.choices, default=Kind.THEORY)
    faculty = models.CharField(max_length=80, blank=True)
    slot = models.CharField(max_length=20, blank=True, help_text="For example A1+TA1")
    target_percent = models.PositiveSmallIntegerField(default=80, help_text="Overall mark you are aiming for")
    is_archived = models.BooleanField(default=False)
    venue = models.CharField(max_length=40, blank=True)
    source = models.CharField(max_length=4, choices=Source.choices, default=Source.USER, editable=False)
    synced_at = models.DateTimeField(null=True, blank=True, editable=False)

    class Meta:
        db_table = "sanctum_courses"
        ordering = ["name"]
        constraints = [
            models.CheckConstraint(condition=Q(credits__gte=0, credits__lte=12), name="course_credits_sane"),
            models.CheckConstraint(condition=Q(target_percent__gte=0, target_percent__lte=100), name="course_target_0_100"),
            models.CheckConstraint(condition=_in("kind", CourseKind), name="course_kind_valid"),
        ]

    def __str__(self):
        return f"{self.code} {self.name}".strip()


class AssessmentKind(models.TextChoices):
    CAT = "cat", "CAT"
    FAT = "fat", "FAT"
    DA = "da", "Digital assignment"
    QUIZ = "quiz", "Quiz"
    LAB = "lab", "Lab record / viva"
    PROJECT = "project", "Project"
    OTHER = "other", "Other"


class Assessment(Owned):
    """Anything that counts towards the grade. ``weight`` is a share of the course's total (0-100)."""

    Kind = AssessmentKind
    course = models.ForeignKey(Course, on_delete=models.CASCADE, related_name="assessments")
    title = models.CharField(max_length=80)
    kind = models.CharField(max_length=8, choices=Kind.choices, default=Kind.CAT)
    due_on = models.DateField(null=True, blank=True)
    weight = models.DecimalField(max_digits=5, decimal_places=2, default=Decimal("10"))
    max_marks = models.DecimalField(max_digits=6, decimal_places=2, default=Decimal("50"))
    scored = models.DecimalField(max_digits=6, decimal_places=2, null=True, blank=True)
    session = models.CharField(max_length=40, blank=True, help_text="Exam time or session, e.g. FN or 09:30")
    venue = models.CharField(max_length=40, blank=True)
    source = models.CharField(max_length=4, choices=Source.choices, default=Source.USER, editable=False)
    synced_at = models.DateTimeField(null=True, blank=True, editable=False)

    class Meta:
        db_table = "sanctum_assessments"
        ordering = ["due_on", "id"]
        constraints = [
            models.CheckConstraint(condition=Q(weight__gte=0, weight__lte=100), name="assessment_weight_0_100"),
            models.CheckConstraint(condition=Q(max_marks__gt=0), name="assessment_max_pos"),
            models.CheckConstraint(condition=Q(scored__isnull=True) | Q(scored__gte=0), name="assessment_scored_nonneg"),
            models.CheckConstraint(condition=_in("kind", AssessmentKind), name="assessment_kind_valid"),
        ]

    def __str__(self):
        return f"{self.course.name}: {self.title}"

    @property
    def is_graded(self):
        return self.scored is not None


class Topic(Owned):
    """A unit to revise. Spaced revision: each recall moves the next review further out."""

    course = models.ForeignKey(Course, on_delete=models.CASCADE, related_name="topics")
    title = models.CharField(max_length=100)
    confidence = models.PositiveSmallIntegerField(default=1, help_text="1 shaky, 5 solid")
    interval_days = models.PositiveSmallIntegerField(default=0)
    last_revised_on = models.DateField(null=True, blank=True)
    next_review_on = models.DateField(default=dt.date.today)

    class Meta:
        db_table = "sanctum_topics"
        ordering = ["next_review_on", "id"]
        constraints = [models.CheckConstraint(condition=Q(confidence__gte=1, confidence__lte=5), name="topic_confidence_1_5")]

    def __str__(self):
        return self.title


# --------------------------------------------------------------------------- goals (Sankalpa)
class Area(models.TextChoices):
    ACADEMIC = "academic", "Academic"
    WEALTH = "wealth", "Wealth"
    BODY = "body", "Body and health"
    SKILL = "skill", "Craft and skill"
    CAREER = "career", "Career"
    CHARACTER = "character", "Character"


class AmbitionStatus(models.TextChoices):
    ACTIVE = "active", "Active"
    ACHIEVED = "achieved", "Achieved"
    PAUSED = "paused", "Paused"
    RELEASED = "released", "Released"


class Ambition(Owned):
    Area = Area
    Status = AmbitionStatus
    title = models.CharField(max_length=100)
    why = models.CharField(max_length=240, blank=True, help_text="The reason beneath the goal")
    area = models.CharField(max_length=10, choices=Area.choices, default=Area.ACADEMIC)
    target_date = models.DateField(null=True, blank=True)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.ACTIVE)
    metric_unit = models.CharField(max_length=20, blank=True, help_text="Optional, e.g. CGPA, km, ₹")
    metric_start = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    metric_current = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    metric_target = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    achieved_on = models.DateField(null=True, blank=True)

    class Meta:
        db_table = "sanctum_ambitions"
        ordering = ["status", "target_date", "id"]
        constraints = [
            models.CheckConstraint(condition=_in("status", AmbitionStatus), name="ambition_status_valid"),
            models.CheckConstraint(condition=_in("area", Area), name="ambition_area_valid"),
        ]

    def __str__(self):
        return self.title


class Milestone(Owned):
    ambition = models.ForeignKey(Ambition, on_delete=models.CASCADE, related_name="milestones")
    title = models.CharField(max_length=100)
    due_on = models.DateField(null=True, blank=True)
    done_on = models.DateField(null=True, blank=True)

    class Meta:
        db_table = "sanctum_milestones"
        ordering = ["done_on", "due_on", "id"]

    def __str__(self):
        return self.title


# --------------------------------------------------------------------------- tasks and time (Karma)
class TaskStatus(models.TextChoices):
    OPEN = "open", "Open"
    DONE = "done", "Done"
    DROPPED = "dropped", "Let go"


class TaskWeight(models.IntegerChoices):
    ESSENTIAL = 1, "Essential"
    IMPORTANT = 2, "Important"
    OPTIONAL = 3, "Optional"


class Task(Owned):
    Status = TaskStatus
    Weight = TaskWeight
    title = models.CharField(max_length=140)
    notes = models.CharField(max_length=400, blank=True)
    due_on = models.DateField(null=True, blank=True)
    weight = models.PositiveSmallIntegerField(choices=Weight.choices, default=Weight.IMPORTANT)
    est_minutes = models.PositiveSmallIntegerField(default=30)
    status = models.CharField(max_length=8, choices=Status.choices, default=Status.OPEN)
    done_at = models.DateTimeField(null=True, blank=True)
    course = models.ForeignKey(Course, null=True, blank=True, on_delete=models.SET_NULL, related_name="tasks")
    ambition = models.ForeignKey(Ambition, null=True, blank=True, on_delete=models.SET_NULL, related_name="tasks")
    project = models.CharField(max_length=60, blank=True)
    planned_for = models.DateField(null=True, blank=True, help_text="The day you chose to do it")
    postponed = models.PositiveSmallIntegerField(default=0)
    source = models.CharField(max_length=4, choices=Source.choices, default=Source.USER, editable=False)
    vtop_key = models.CharField(max_length=120, blank=True, editable=False)

    class Meta:
        db_table = "sanctum_tasks"
        ordering = ["status", "weight", "due_on", "id"]
        constraints = [
            models.CheckConstraint(condition=_in("status", TaskStatus), name="task_status_valid"),
            models.CheckConstraint(condition=Q(weight__in=[1, 2, 3]), name="task_weight_valid"),
            models.CheckConstraint(condition=Q(est_minutes__gte=1, est_minutes__lte=1440), name="task_minutes_sane"),
        ]
        indexes = [models.Index(fields=["user", "status", "due_on"])]

    def __str__(self):
        return self.title

    def is_overdue(self, today=None):
        today = today or timezone.localdate()
        return self.status == TaskStatus.OPEN and self.due_on is not None and self.due_on < today


class FocusSession(Owned):
    started_at = models.DateTimeField(default=timezone.now)
    planned_min = models.PositiveSmallIntegerField(default=25)
    actual_min = models.PositiveSmallIntegerField(default=0)
    intention = models.CharField(max_length=140, blank=True)
    task = models.ForeignKey(Task, null=True, blank=True, on_delete=models.SET_NULL, related_name="sessions")
    course = models.ForeignKey(Course, null=True, blank=True, on_delete=models.SET_NULL, related_name="sessions")
    drifts = models.PositiveSmallIntegerField(default=0, help_text="Times attention wandered and you came back")
    completed = models.BooleanField(default=False)
    depth = models.PositiveSmallIntegerField(null=True, blank=True, help_text="How deep did it feel? 1-5")

    class Meta:
        db_table = "sanctum_focus_sessions"
        ordering = ["-started_at"]
        constraints = [
            models.CheckConstraint(condition=Q(planned_min__gte=1, planned_min__lte=240), name="focus_planned_sane"),
            models.CheckConstraint(condition=Q(depth__isnull=True) | Q(depth__gte=1, depth__lte=5), name="focus_depth_1_5"),
        ]

    @property
    def day(self):
        return timezone.localtime(self.started_at).date()


class EventKind(models.TextChoices):
    CLASS = "class", "Class"
    EXAM = "exam", "Exam"
    EVENT = "event", "Event"
    PERSONAL = "personal", "Personal"


class CalendarEvent(Owned):
    """One-off, or repeating weekly (a timetable slot)."""

    Kind = EventKind
    title = models.CharField(max_length=100)
    kind = models.CharField(max_length=8, choices=Kind.choices, default=Kind.EVENT)
    on_date = models.DateField(null=True, blank=True, help_text="For a one-off event")
    weekday = models.PositiveSmallIntegerField(null=True, blank=True, help_text="0 Mon .. 6 Sun, for repeating")
    starts_at = models.TimeField(null=True, blank=True)
    ends_at = models.TimeField(null=True, blank=True)
    location = models.CharField(max_length=60, blank=True)
    course = models.ForeignKey(Course, null=True, blank=True, on_delete=models.SET_NULL, related_name="events")
    source = models.CharField(max_length=4, choices=Source.choices, default=Source.USER, editable=False)
    vtop_key = models.CharField(max_length=120, blank=True, editable=False)

    class Meta:
        db_table = "sanctum_events"
        ordering = ["on_date", "starts_at"]
        constraints = [
            models.CheckConstraint(condition=Q(on_date__isnull=False) | Q(weekday__isnull=False), name="event_has_when"),
            models.CheckConstraint(condition=Q(weekday__isnull=True) | Q(weekday__gte=0, weekday__lte=6), name="event_weekday_0_6"),
            models.CheckConstraint(condition=_in("kind", EventKind), name="event_kind_valid"),
        ]


# --------------------------------------------------------------------------- self-governance (Abhyasa, Indriya Nigraha)
class PracticeKind(models.TextChoices):
    BUILD = "build", "Build"
    RELEASE = "release", "Release"


class Practice(Owned):
    """A habit. 'Build' adds a behaviour; 'Release' lets one go (Indriya Nigraha: governing the senses)."""

    Kind = PracticeKind
    name = models.CharField(max_length=80)
    kind = models.CharField(max_length=8, choices=Kind.choices, default=Kind.BUILD)
    why = models.CharField(max_length=200, blank=True)
    cue = models.CharField(max_length=120, blank=True, help_text="When or where it happens: after chai, before bed")
    smallest_version = models.CharField(max_length=120, blank=True, help_text="The version for your worst day")
    per_week = models.PositiveSmallIntegerField(default=7, help_text="Days a week you intend to do it")
    started_on = models.DateField(default=dt.date.today)
    is_archived = models.BooleanField(default=False)
    ambition = models.ForeignKey(Ambition, null=True, blank=True, on_delete=models.SET_NULL, related_name="practices")

    class Meta:
        db_table = "sanctum_practices"
        ordering = ["is_archived", "name"]
        constraints = [
            models.CheckConstraint(condition=Q(per_week__gte=1, per_week__lte=7), name="practice_per_week_1_7"),
            models.CheckConstraint(condition=_in("kind", PracticeKind), name="practice_kind_valid"),
        ]

    def __str__(self):
        return self.name


class PracticeLog(models.Model):
    practice = models.ForeignKey(Practice, on_delete=models.CASCADE, related_name="logs")
    day = models.DateField()
    note = models.CharField(max_length=160, blank=True)

    class Meta:
        db_table = "sanctum_practice_logs"
        ordering = ["-day"]
        constraints = [models.UniqueConstraint(fields=["practice", "day"], name="one_log_per_practice_day")]


class Trigger(models.TextChoices):
    BOREDOM = "boredom", "Boredom"
    STRESS = "stress", "Stress or worry"
    SOCIAL = "social", "Friends or social pressure"
    FOMO = "fomo", "Fear of missing out"
    TIRED = "tired", "Tired or hungry"
    REWARD = "reward", "Rewarding myself"
    OTHER = "other", "Something else"


class UrgeOutcome(models.TextChoices):
    PAUSED = "paused", "Paused, then chose again"
    REDIRECTED = "redirected", "Redirected to something better"
    YIELDED = "yielded", "Followed the urge"


class UrgeKind(models.TextChoices):
    SPEND = "spend", "Spending"
    SCROLL = "scroll", "Scrolling or games"
    SNACK = "snack", "Snacking"
    AVOID = "avoid", "Avoiding work"
    OTHER = "other", "Other"


class Urge(Owned):
    """Impulse awareness: notice the urge, name the trigger, see what happens when you pause."""

    Trigger = Trigger
    Outcome = UrgeOutcome
    Kind = UrgeKind
    occurred_at = models.DateTimeField(default=timezone.now)
    kind = models.CharField(max_length=8, choices=Kind.choices, default=Kind.SPEND)
    trigger = models.CharField(max_length=8, choices=Trigger.choices, default=Trigger.BOREDOM)
    intensity = models.PositiveSmallIntegerField(default=3)
    outcome = models.CharField(max_length=10, choices=Outcome.choices, default=Outcome.PAUSED)
    amount = MoneyField(null=True, blank=True)
    note = models.CharField(max_length=200, blank=True)

    class Meta:
        db_table = "sanctum_urges"
        ordering = ["-occurred_at"]
        constraints = [
            models.CheckConstraint(condition=Q(intensity__gte=1, intensity__lte=5), name="urge_intensity_1_5"),
            models.CheckConstraint(condition=_in("outcome", UrgeOutcome), name="urge_outcome_valid"),
            models.CheckConstraint(condition=_in("trigger", Trigger), name="urge_trigger_valid"),
            models.CheckConstraint(condition=_in("kind", UrgeKind), name="urge_kind_valid"),
            models.CheckConstraint(condition=Q(amount__isnull=True) | Q(amount__gte=0), name="urge_amount_nonneg"),
        ]


class Reflection(Owned):
    """Evening review (Smriti). One per day."""

    day = models.DateField()
    action = models.TextField(blank=True, help_text="What did I do today with full attention?")
    attachment = models.TextField(blank=True, help_text="Where did I cling to a result or get pulled away?")
    learning = models.TextField(blank=True, help_text="What did today teach me?")
    tomorrow = models.CharField(max_length=200, blank=True, help_text="One act I will do tomorrow regardless of mood")
    mood = models.PositiveSmallIntegerField(default=3)
    energy = models.PositiveSmallIntegerField(default=3)

    class Meta:
        db_table = "sanctum_reflections"
        ordering = ["-day"]
        constraints = [
            models.UniqueConstraint(fields=["user", "day"], name="one_reflection_per_day"),
            models.CheckConstraint(condition=Q(mood__gte=1, mood__lte=5, energy__gte=1, energy__lte=5), name="reflection_scales_1_5"),
        ]


# --------------------------------------------------------------------------- notifications and mentor
class Notification(Owned):
    kind = models.CharField(max_length=20, default="note")
    title = models.CharField(max_length=120)
    body = models.CharField(max_length=300, blank=True)
    link = models.CharField(max_length=120, blank=True)
    dedupe_key = models.CharField(max_length=80)
    read = models.BooleanField(default=False)

    class Meta:
        db_table = "sanctum_notifications"
        ordering = ["read", "-created_at"]
        constraints = [models.UniqueConstraint(fields=["user", "dedupe_key"], name="one_notification_per_key")]


class MentorMessage(Owned):
    role = models.CharField(max_length=6, choices=[("user", "You"), ("mentor", "Mentor")])
    text = models.TextField()

    class Meta:
        db_table = "sanctum_mentor_messages"
        ordering = ["id"]


# --------------------------------------------------------------------------- VTOP (user-controlled import)
VTOP_CATEGORIES = [
    ("courses", "Course registrations"),
    ("timetable", "Timetable"),
    ("attendance", "Attendance"),
    ("marks", "Internal marks"),
    ("exams", "Exam schedule"),
    ("assignments", "Assignment deadlines"),
    ("calendar", "Academic calendar"),
    ("grades", "Results and grades"),
    ("announcements", "Announcements"),
]


def _all_categories():
    return [c for c, _ in VTOP_CATEGORIES]


class VtopLink(models.Model):
    """The student's consent and preferences for VTOP data. No credentials are ever stored."""

    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="vtop")
    mode = models.CharField(max_length=10, default="import", editable=False)
    scopes = models.JSONField(default=_all_categories, help_text="Categories you allow Sanctum to keep")
    attendance_threshold = models.PositiveSmallIntegerField(default=75)
    threshold_confirmed = models.BooleanField(default=False, help_text="You checked this against your academic regulations")
    tasks_from_assignments = models.BooleanField(default=True)
    connected_at = models.DateTimeField(auto_now_add=True)
    # Android companion app: a revocable import-only token (only its SHA-256 is stored).
    device_token_hash = models.CharField(max_length=64, blank=True, default="", editable=False)
    device_token_created = models.DateTimeField(null=True, blank=True, editable=False)
    device_token_used = models.DateTimeField(null=True, blank=True, editable=False)

    class Meta:
        db_table = "sanctum_vtop_link"
        constraints = [models.CheckConstraint(condition=Q(attendance_threshold__gte=1, attendance_threshold__lte=100), name="vtop_threshold_1_100")]


class VtopImport(Owned):
    """One import attempt. Parsed rows are kept only until you apply or discard them; raw input is never stored."""

    category = models.CharField(max_length=16)
    status = models.CharField(max_length=10, default="preview")  # preview | applied | discarded | failed
    origin = models.CharField(max_length=10, default="paste")    # paste | file
    rows = models.JSONField(default=list, blank=True)
    course_hint = models.ForeignKey(Course, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    message = models.CharField(max_length=300, blank=True)
    counts = models.JSONField(default=dict, blank=True)
    skipped = models.PositiveIntegerField(default=0)
    applied_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "sanctum_vtop_imports"
        ordering = ["-created_at"]


class Attendance(Owned):
    course = models.ForeignKey(Course, on_delete=models.CASCADE, related_name="attendance")
    component = models.CharField(max_length=12, blank=True, help_text="TH, ETH, ELA, LO ...")
    attended = models.PositiveIntegerField()
    total = models.PositiveIntegerField()
    official_percent = models.DecimalField(max_digits=5, decimal_places=2, null=True, blank=True)
    synced_at = models.DateTimeField(default=timezone.now)

    class Meta:
        db_table = "sanctum_attendance"
        ordering = ["course__name", "component"]
        constraints = [
            models.UniqueConstraint(fields=["user", "course", "component"], name="one_attendance_per_component"),
            models.CheckConstraint(condition=Q(attended__lte=models.F("total")), name="attendance_attended_le_total"),
        ]


class GradeRecord(Owned):
    code = models.CharField(max_length=16)
    title = models.CharField(max_length=120, blank=True)
    credits = models.DecimalField(max_digits=4, decimal_places=1, default=0)
    grade = models.CharField(max_length=3)
    term = models.CharField(max_length=40, blank=True)
    synced_at = models.DateTimeField(default=timezone.now)

    class Meta:
        db_table = "sanctum_grades"
        ordering = ["term", "code"]
        constraints = [models.UniqueConstraint(fields=["user", "code", "term"], name="one_grade_per_course_term")]


class Announcement(Owned):
    title = models.CharField(max_length=200)
    posted_on = models.DateField(null=True, blank=True)
    body = models.TextField(blank=True)
    synced_at = models.DateTimeField(default=timezone.now)

    class Meta:
        db_table = "sanctum_announcements"
        ordering = ["-posted_on", "-id"]
        constraints = [models.UniqueConstraint(fields=["user", "title", "posted_on"], name="one_announcement")]


class AttendanceSnapshot(Owned):
    """Appended whenever imported attendance changes, so trends can be drawn."""

    course = models.ForeignKey(Course, on_delete=models.CASCADE, related_name="attendance_history")
    component = models.CharField(max_length=12, blank=True)
    attended = models.PositiveIntegerField()
    total = models.PositiveIntegerField()
    taken_on = models.DateField()

    class Meta:
        db_table = "sanctum_attendance_history"
        ordering = ["-taken_on", "-id"]
