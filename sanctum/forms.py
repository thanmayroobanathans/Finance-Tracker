from __future__ import annotations

from django import forms

from . import models as sm

DATE = forms.DateInput(attrs={"type": "date"})
TIME = forms.TimeInput(attrs={"type": "time"})


class Styled(forms.ModelForm):
    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        for f in self.fields.values():
            if isinstance(f.widget, forms.Textarea):
                f.widget.attrs.setdefault("rows", 3)


class ProfileForm(Styled):
    class Meta:
        model = sm.Profile
        fields = ["display_name", "semester", "intention", "daily_focus_target_min", "reduce_motion", "quiet_mentor"]
        labels = {"daily_focus_target_min": "Daily focus aim (minutes)", "display_name": "What should I call you?",
                  "reduce_motion": "Reduce motion", "quiet_mentor": "Quieter mentor"}
        widgets = {"intention": forms.TextInput(attrs={"placeholder": "e.g. Build a strong foundation and stay financially independent"})}


class CourseForm(Styled):
    class Meta:
        model = sm.Course
        fields = ["code", "name", "credits", "kind", "faculty", "slot", "target_percent"]
        labels = {"target_percent": "Target (%)"}


class AssessmentForm(Styled):
    class Meta:
        model = sm.Assessment
        fields = ["title", "kind", "due_on", "weight", "max_marks", "scored"]
        widgets = {"due_on": DATE}
        labels = {"weight": "Weight (% of course)", "max_marks": "Out of", "scored": "Marks scored (when known)"}


class TopicForm(Styled):
    class Meta:
        model = sm.Topic
        fields = ["title"]


class TaskForm(Styled):
    class Meta:
        model = sm.Task
        fields = ["title", "weight", "due_on", "est_minutes", "course", "ambition", "project", "notes"]
        widgets = {"due_on": DATE}
        labels = {"est_minutes": "Estimated minutes", "weight": "How much does it matter?"}

    def __init__(self, *a, user, **kw):
        super().__init__(*a, **kw)
        self.fields["course"].queryset = sm.Course.objects.filter(user=user, is_archived=False)
        self.fields["ambition"].queryset = sm.Ambition.objects.filter(user=user, status=sm.AmbitionStatus.ACTIVE)
        self.fields["course"].required = self.fields["ambition"].required = False


class EventForm(Styled):
    class Meta:
        model = sm.CalendarEvent
        fields = ["title", "kind", "on_date", "weekday", "starts_at", "ends_at", "location"]
        widgets = {"on_date": DATE, "starts_at": TIME, "ends_at": TIME,
                   "weekday": forms.Select(choices=[("", "One-off (use the date)")] + [(i, n) for i, n in enumerate(
                       ["Every Monday", "Every Tuesday", "Every Wednesday", "Every Thursday", "Every Friday", "Every Saturday", "Every Sunday"])])}
        labels = {"on_date": "Date (one-off)", "weekday": "Repeats"}

    def clean(self):
        d = super().clean()
        if d.get("on_date") is None and d.get("weekday") in (None, ""):
            raise forms.ValidationError("Choose a date, or pick a weekday to repeat on.")
        return d


class PracticeForm(Styled):
    class Meta:
        model = sm.Practice
        fields = ["name", "kind", "why", "cue", "smallest_version", "per_week"]
        labels = {"smallest_version": "Smallest version (for a bad day)", "per_week": "Days a week"}


class UrgeForm(Styled):
    class Meta:
        model = sm.Urge
        fields = ["kind", "trigger", "intensity", "outcome", "amount", "note"]
        widgets = {"intensity": forms.NumberInput(attrs={"type": "range", "min": 1, "max": 5, "step": 1})}
        labels = {"amount": "Amount involved (₹, optional)"}


class AmbitionForm(Styled):
    class Meta:
        model = sm.Ambition
        fields = ["title", "why", "area", "target_date", "metric_unit", "metric_start", "metric_current", "metric_target"]
        widgets = {"target_date": DATE}


class MilestoneForm(Styled):
    class Meta:
        model = sm.Milestone
        fields = ["title", "due_on"]
        widgets = {"due_on": DATE}


class ReflectionForm(Styled):
    class Meta:
        model = sm.Reflection
        fields = ["action", "attachment", "learning", "tomorrow", "mood", "energy"]
        labels = {
            "action": "What did I do today with full attention?",
            "attachment": "Where did I cling to a result, or get pulled away?",
            "learning": "What did today teach me?",
            "tomorrow": "One act I will do tomorrow, whatever my mood",
        }
        widgets = {
            "action": forms.Textarea(attrs={"data-draft": "reflect-action"}),
            "attachment": forms.Textarea(attrs={"data-draft": "reflect-attachment"}),
            "learning": forms.Textarea(attrs={"data-draft": "reflect-learning"}),
            "mood": forms.NumberInput(attrs={"type": "range", "min": 1, "max": 5, "step": 1}),
            "energy": forms.NumberInput(attrs={"type": "range", "min": 1, "max": 5, "step": 1}),
        }


class WealthForm(forms.Form):
    start = forms.DecimalField(label="Starting amount (₹)", min_value=0, max_digits=12, decimal_places=2, initial=0)
    monthly = forms.DecimalField(label="Invest each month (₹)", min_value=0, max_digits=12, decimal_places=2, initial=500)
    annual_return = forms.DecimalField(label="Expected yearly return (%)", min_value=0, max_value=30, max_digits=5, decimal_places=2, initial=10)
    inflation = forms.DecimalField(label="Inflation (%)", min_value=0, max_value=30, max_digits=5, decimal_places=2, initial=6)
    years = forms.IntegerField(label="Years", min_value=1, max_value=60, initial=30)


class EnvelopeForm(forms.Form):
    category = forms.ModelChoiceField(queryset=None)
    amount = forms.DecimalField(label="Monthly limit (₹)", min_value=0, max_digits=12, decimal_places=2)

    def __init__(self, *a, user, **kw):
        super().__init__(*a, **kw)
        from core import models as cm
        self.fields["category"].queryset = cm.Category.objects.filter(user=user, kind=cm.CategoryKind.EXPENSE, is_archived=False)


class PlanForm(forms.Form):
    income = forms.DecimalField(label="Money you expect this month (₹)", min_value=0, max_digits=12, decimal_places=2)
    save_pct = forms.DecimalField(label="Save first (%)", min_value=0, max_value=100, initial=20, max_digits=5, decimal_places=2)


class DOWForm(forms.Form):
    pass
