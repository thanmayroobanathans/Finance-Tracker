from decimal import Decimal

from django import forms
from django.utils import timezone

from . import models as m
from .ledger import SPENDABLE_ROLES

AMOUNT = dict(max_digits=12, decimal_places=2, min_value=Decimal("0.01"))
PCT = dict(max_digits=7, decimal_places=4, min_value=Decimal("0"), max_value=Decimal("100"))


def amount_field(**kw):
    widget = forms.NumberInput(attrs={"inputmode": "decimal", "step": "0.01", "min": "0.01", "class": "amount"})
    return forms.DecimalField(widget=widget, **AMOUNT, **kw)


def date_field(**kw):
    return forms.DateField(widget=forms.DateInput(attrs={"type": "date"}), **kw)


def spendable_accounts(user):
    return m.Account.objects.filter(user=user, role__in=SPENDABLE_ROLES, is_archived=False)


def expense_categories(user):
    return m.Category.objects.filter(user=user, kind=m.CategoryKind.EXPENSE, is_archived=False)


class UserForm(forms.Form):
    def __init__(self, *args, user, **kwargs):
        self.user = user
        super().__init__(*args, **kwargs)


class QuickAddForm(UserForm):
    amount = amount_field()
    paid_from = forms.ModelChoiceField(queryset=m.Account.objects.none(), empty_label=None, widget=forms.RadioSelect)
    category = forms.ModelChoiceField(queryset=m.Category.objects.none())
    note = forms.CharField(max_length=120, required=False)
    occurred_on = date_field(required=False)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["paid_from"].queryset = spendable_accounts(self.user)
        self.fields["category"].queryset = expense_categories(self.user)


class MoneyInForm(UserForm):
    amount = amount_field()
    source = forms.ChoiceField(choices=m.InflowSource.choices)
    into = forms.ModelChoiceField(queryset=m.Account.objects.none(), empty_label=None, label="Into")
    received_on = date_field(initial=timezone.localdate)
    next_expected_on = date_field(required=False, label="Next money expected on")
    savings_pct = forms.DecimalField(label="Save first (%)", **PCT)
    note = forms.CharField(max_length=120, required=False)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["into"].queryset = spendable_accounts(self.user)


class TransferForm(UserForm):
    amount = amount_field()
    from_account = forms.ModelChoiceField(queryset=m.Account.objects.none(), empty_label=None, label="From")
    to_account = forms.ModelChoiceField(queryset=m.Account.objects.none(), empty_label=None, label="To")
    occurred_on = date_field(initial=timezone.localdate, label="Date")
    note = forms.CharField(max_length=120, required=False)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        qs = m.Account.objects.filter(
            user=self.user, kind=m.AccountKind.ASSET, is_archived=False
        ).exclude(role=m.AccountRole.FRIENDS)
        self.fields["from_account"].queryset = qs
        self.fields["to_account"].queryset = qs

    def clean(self):
        data = super().clean()
        if data.get("from_account") and data.get("from_account") == data.get("to_account"):
            raise forms.ValidationError("Pick two different accounts.")
        return data


class ExpenseEditForm(UserForm):
    amount = amount_field()
    category = forms.ModelChoiceField(queryset=m.Category.objects.none(), empty_label=None)
    paid_from = forms.ModelChoiceField(queryset=m.Account.objects.none(), empty_label=None)
    occurred_on = date_field(label="Date")
    description = forms.CharField(max_length=200, required=False)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["category"].queryset = expense_categories(self.user)
        self.fields["paid_from"].queryset = spendable_accounts(self.user)


class SplitForm(UserForm):
    description = forms.CharField(max_length=120)
    total = amount_field(label="Total bill")
    friends = forms.CharField(
        max_length=300, help_text="Names separated by commas, e.g. Arun, Divya",
        widget=forms.TextInput(attrs={"autocomplete": "off"}),
    )
    include_me = forms.BooleanField(required=False, initial=True, label="Include my share")
    category = forms.ModelChoiceField(queryset=m.Category.objects.none(), empty_label=None, label="My share counts as")
    paid_from = forms.ModelChoiceField(queryset=m.Account.objects.none(), empty_label=None, label="I paid from")
    occurred_on = date_field(initial=timezone.localdate, label="Date")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["category"].queryset = expense_categories(self.user)
        self.fields["paid_from"].queryset = spendable_accounts(self.user)

    def clean_friends(self):
        names = []
        for raw in self.cleaned_data["friends"].split(","):
            name = " ".join(raw.split())
            if name and name.lower() not in {n.lower() for n in names}:
                names.append(name)
        if not names:
            raise forms.ValidationError("Add at least one friend.")
        return names


class SettleForm(UserForm):
    friend = forms.ModelChoiceField(queryset=m.Friend.objects.none(), widget=forms.HiddenInput)
    amount = amount_field()
    direction = forms.ChoiceField(
        choices=[("in", "They paid me"), ("out", "I paid them")], widget=forms.RadioSelect, initial="in"
    )
    account = forms.ModelChoiceField(queryset=m.Account.objects.none(), empty_label=None, label="Using")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["friend"].queryset = m.Friend.objects.filter(user=self.user)
        self.fields["account"].queryset = spendable_accounts(self.user)


class HabitForm(forms.ModelForm):
    class Meta:
        model = m.Habit
        fields = ["name", "kind", "amount", "frequency"]
        widgets = {"amount": forms.NumberInput(attrs={"inputmode": "decimal", "step": "0.01", "min": "0.01"})}


class PurchaseCheckForm(forms.Form):
    amount = amount_field(label="Price")


class AccountForm(UserForm):
    name = forms.CharField(max_length=80)
    role = forms.ChoiceField(
        choices=[(r, m.AccountRole(r).label) for r in SPENDABLE_ROLES], label="Type"
    )

    def clean_name(self):
        name = self.cleaned_data["name"].strip()
        if m.Account.objects.filter(user=self.user, name__iexact=name).exists():
            raise forms.ValidationError("You already have an account with that name.")
        return name


class SettingsForm(forms.Form):
    savings_pct = forms.DecimalField(label="Save first from each inflow (%)", **PCT)
    return_pct = forms.DecimalField(
        label="Expected return (% a year)", max_digits=7, decimal_places=4,
        min_value=Decimal("-99"), max_value=Decimal("100"),
    )
    inflation_pct = forms.DecimalField(
        label="Inflation (% a year)", max_digits=7, decimal_places=4,
        min_value=Decimal("-99"), max_value=Decimal("100"),
    )
    horizon_years = forms.IntegerField(min_value=1, max_value=60)
    reserve_months = forms.IntegerField(min_value=1, max_value=24, label="Emergency reserve (months of spending)")
    reserve_lookback_months = forms.IntegerField(min_value=1, max_value=12, label="Average spending over (months)")
    purchase_alert_threshold = amount_field(label="Show opportunity cost for spends from (₹)")
    min_sip_amount = amount_field(label="Smallest SIP you can make (₹)")
    theme = forms.ChoiceField(choices=m.UserSettingsTheme.choices)
