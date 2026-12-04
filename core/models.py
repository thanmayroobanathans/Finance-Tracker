"""PFMS schema (Stage 1).

Money: ``MoneyField`` (BIGINT paise, column ``<name>_paise``). Rates: ``RateField``
(NUMERIC(14,10) fraction). Double-entry: a ``Transaction`` has two or more
``TransactionLine`` rows whose signed amounts (debit +, credit -) sum to zero.
That rule is enforced in PostgreSQL by a deferred constraint trigger
(migration 0002), so no code path can commit an unbalanced transaction.
"""
from __future__ import annotations

from decimal import Decimal

from django.conf import settings
from django.contrib.auth.models import AbstractUser
from django.db import models
from django.db.models import F, Q

from .fields import MoneyField, RateField

ZERO = Decimal("0.00")


def _in(field: str, choices) -> Q:
    return Q(**{f"{field}__in": [value for value, _ in choices.choices]})


class User(AbstractUser):
    """Login account. Passwords are hashed with Argon2 (see PASSWORD_HASHERS)."""

    class Meta:
        db_table = "users"


class Owned(models.Model):
    """Abstract base: every row belongs to one user and records when it changed."""

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="%(class)s_set"
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        abstract = True


# --------------------------------------------------------------------------- settings
class UserSettingsTheme(models.TextChoices):
    SYSTEM = "system", "Follow phone"
    DARK = "dark", "Dark"
    LIGHT = "light", "Light"


class UserSettings(models.Model):
    """Per-user knobs. Everything the spec calls configurable lives here."""

    Theme = UserSettingsTheme

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="pfms_settings"
    )
    base_currency = models.CharField(max_length=3, default="INR", editable=False)
    savings_share = RateField(default=Decimal("0.10"), help_text="Share of each inflow saved first")
    expected_return = RateField(default=Decimal("0.10"), help_text="Effective annual return")
    inflation = RateField(default=Decimal("0.06"), help_text="Annual inflation")
    horizon_years = models.PositiveSmallIntegerField(default=10)
    reserve_months = models.PositiveSmallIntegerField(default=3, help_text="Emergency reserve target in months")
    reserve_lookback_months = models.PositiveSmallIntegerField(default=3, help_text="Months averaged for spending")
    purchase_alert_threshold = MoneyField(default=Decimal("500.00"), help_text="Show opportunity cost above this")
    min_sip_amount = MoneyField(default=Decimal("100.00"), help_text="Smallest SIP you can make")
    theme = models.CharField(max_length=6, choices=Theme.choices, default=Theme.SYSTEM)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "user_settings"
        verbose_name_plural = "user settings"
        constraints = [
            models.CheckConstraint(
                condition=Q(savings_share__gte=0, savings_share__lte=1), name="settings_savings_share_0_1"
            ),
            models.CheckConstraint(condition=Q(expected_return__gt=-1), name="settings_return_gt_minus_1"),
            models.CheckConstraint(condition=Q(inflation__gt=-1), name="settings_inflation_gt_minus_1"),
            models.CheckConstraint(condition=Q(purchase_alert_threshold__gte=0), name="settings_threshold_nonneg"),
            models.CheckConstraint(condition=Q(min_sip_amount__gte=0), name="settings_min_sip_nonneg"),
            models.CheckConstraint(condition=Q(reserve_months__gte=1), name="settings_reserve_months_gte_1"),
            models.CheckConstraint(condition=Q(reserve_lookback_months__gte=1), name="settings_lookback_gte_1"),
        ]

    def __str__(self):
        return f"Settings for {self.user}"


# --------------------------------------------------------------------------- ledger
class AccountKind(models.TextChoices):
    ASSET = "asset", "Asset"
    LIABILITY = "liability", "Liability"
    INCOME = "income", "Income"
    EXPENSE = "expense", "Expense"
    EQUITY = "equity", "Equity"


class AccountRole(models.TextChoices):
    CASH = "cash", "Cash"
    BANK = "bank", "Bank"
    UPI = "upi", "UPI wallet"
    FRIENDS = "friends", "Owed by/to friends"
    SAVINGS = "savings", "Savings / emergency reserve"
    INVESTMENT = "investment", "Investments"
    BORROWING = "borrowing", "Borrowed money"
    INCOME = "income", "Income"
    EXPENSE = "expense", "Spending"
    OPENING = "opening", "Opening balances"
    OTHER = "other", "Other"


class Account(Owned):
    Kind = AccountKind
    Role = AccountRole

    name = models.CharField(max_length=80)
    kind = models.CharField(max_length=10, choices=Kind.choices)
    role = models.CharField(max_length=12, choices=Role.choices, default=Role.OTHER)
    is_system = models.BooleanField(default=False, help_text="Created by the app; not shown in pickers")
    is_archived = models.BooleanField(default=False)
    sort_order = models.PositiveSmallIntegerField(default=0)

    class Meta:
        db_table = "accounts"
        ordering = ["kind", "sort_order", "name"]
        constraints = [
            models.UniqueConstraint(fields=["user", "name"], name="accounts_unique_name_per_user"),
            models.CheckConstraint(condition=_in("kind", AccountKind), name="accounts_kind_valid"),
            models.CheckConstraint(condition=_in("role", AccountRole), name="accounts_role_valid"),
        ]

    def __str__(self):
        return self.name


class CategoryKind(models.TextChoices):
    EXPENSE = "expense", "Spending"
    INCOME = "income", "Income"


class Category(Owned):
    Kind = CategoryKind

    name = models.CharField(max_length=60)
    kind = models.CharField(max_length=7, choices=Kind.choices, default=Kind.EXPENSE)
    account = models.ForeignKey(Account, on_delete=models.RESTRICT, related_name="categories")
    is_quick_add = models.BooleanField(default=True, help_text="Shown as a one-tap button")
    is_essential = models.BooleanField(default=False, help_text="Need rather than want")
    is_semester_one_off = models.BooleanField(default=False)
    sort_order = models.PositiveSmallIntegerField(default=0)
    is_archived = models.BooleanField(default=False)

    class Meta:
        db_table = "categories"
        ordering = ["kind", "sort_order", "name"]
        verbose_name_plural = "categories"
        constraints = [
            models.UniqueConstraint(fields=["user", "kind", "name"], name="categories_unique_name_per_user"),
            models.CheckConstraint(condition=_in("kind", CategoryKind), name="categories_kind_valid"),
        ]

    def __str__(self):
        return self.name


class TransactionKind(models.TextChoices):
    EXPENSE = "expense", "Spending"
    INCOME = "income", "Money in"
    TRANSFER = "transfer", "Transfer"
    SAVING = "saving", "Pay yourself first"
    SPLIT = "split", "Split bill"
    SETTLEMENT = "settlement", "IOU settlement"
    BORROW = "borrow", "Borrowing"
    REPAY = "repay", "Debt repayment"
    INVEST = "invest", "Investment"
    OPENING = "opening", "Opening balance"
    ADJUSTMENT = "adjustment", "Adjustment"


class TransactionStatus(models.TextChoices):
    POSTED = "posted", "Posted"
    VOID = "void", "Void"


class TransactionSource(models.TextChoices):
    MANUAL = "manual", "Typed in"
    QUICK_ADD = "quick_add", "Quick add"
    IMPORT = "import", "Bank CSV import"
    SEED = "seed", "Seed data"


class Transaction(Owned):
    Kind = TransactionKind
    Status = TransactionStatus

    Source = TransactionSource

    occurred_on = models.DateField(db_index=True)
    description = models.CharField(max_length=200, blank=True)
    kind = models.CharField(max_length=10, choices=Kind.choices)
    status = models.CharField(max_length=6, choices=Status.choices, default=Status.POSTED)
    source = models.CharField(max_length=9, choices=Source.choices, default=Source.MANUAL)
    category = models.ForeignKey(
        Category, null=True, blank=True, on_delete=models.RESTRICT, related_name="transactions"
    )
    import_fingerprint = models.CharField(
        max_length=64, null=True, blank=True, help_text="SHA-256 of the normalised CSV row, for duplicate detection"
    )
    voided_at = models.DateTimeField(null=True, blank=True)
    void_reason = models.CharField(max_length=200, blank=True)

    class Meta:
        db_table = "transactions"
        ordering = ["-occurred_on", "-id"]
        indexes = [models.Index(fields=["user", "occurred_on"], name="transactions_user_date")]
        constraints = [
            models.UniqueConstraint(
                fields=["user", "import_fingerprint"],
                condition=Q(import_fingerprint__isnull=False),
                name="transactions_unique_import_fingerprint",
            ),
            models.CheckConstraint(condition=_in("kind", TransactionKind), name="transactions_kind_valid"),
            models.CheckConstraint(condition=_in("status", TransactionStatus), name="transactions_status_valid"),
            models.CheckConstraint(condition=_in("source", TransactionSource), name="transactions_source_valid"),
            models.CheckConstraint(
                condition=Q(status="void", voided_at__isnull=False) | Q(status="posted", voided_at__isnull=True),
                name="transactions_void_has_time",
            ),
        ]

    def __str__(self):
        return f"{self.occurred_on} {self.description or self.get_kind_display()}"


class TransactionLine(models.Model):
    """One leg of a transaction. amount > 0 is a debit, amount < 0 is a credit."""

    transaction = models.ForeignKey(Transaction, on_delete=models.CASCADE, related_name="lines")
    account = models.ForeignKey(Account, on_delete=models.RESTRICT, related_name="lines")
    amount = MoneyField(help_text="Signed: debit positive, credit negative")
    memo = models.CharField(max_length=120, blank=True)

    class Meta:
        db_table = "transaction_lines"
        indexes = [models.Index(fields=["account", "transaction"], name="lines_account_txn")]
        constraints = [models.CheckConstraint(condition=~Q(amount=0), name="lines_amount_nonzero")]

    def __str__(self):
        side = "Dr" if self.amount > 0 else "Cr"
        return f"{side} {self.account} {abs(self.amount)}"


class AuditLogAction(models.TextChoices):
    CREATE = "create", "Created"
    EDIT = "edit", "Edited"
    VOID = "void", "Voided"


class AuditLog(models.Model):
    """Who changed a posted transaction, when, and what it looked like before and after."""

    Action = AuditLogAction

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="audit_entries")
    transaction = models.ForeignKey(
        Transaction, null=True, blank=True, on_delete=models.SET_NULL, related_name="audit_entries"
    )
    transaction_ref = models.BigIntegerField(help_text="Transaction id, kept even if the row is gone")
    action = models.CharField(max_length=6, choices=Action.choices)
    before = models.JSONField(null=True, blank=True)
    after = models.JSONField(null=True, blank=True)
    note = models.CharField(max_length=200, blank=True)
    at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        db_table = "audit_log"
        ordering = ["-at"]
        constraints = [models.CheckConstraint(condition=_in("action", AuditLogAction), name="audit_action_valid")]


# --------------------------------------------------------------------------- income
class InflowSource(models.TextChoices):
    POCKET_MONEY = "pocket_money", "Pocket money"
    STIPEND = "stipend", "Stipend"
    PART_TIME = "part_time", "Part-time work"
    FREELANCE = "freelance", "Freelance"
    GIFT = "gift", "Gift"
    REFUND = "refund", "Refund"
    OTHER = "other", "Other"


class Inflow(Owned):
    Source = InflowSource

    transaction = models.OneToOneField(Transaction, on_delete=models.RESTRICT, related_name="inflow")
    savings_transaction = models.OneToOneField(
        Transaction, null=True, blank=True, on_delete=models.RESTRICT, related_name="inflow_saving"
    )
    source = models.CharField(max_length=12, choices=Source.choices)
    source_note = models.CharField(max_length=120, blank=True)
    received_on = models.DateField()
    amount = MoneyField()
    savings_share = RateField(help_text="Share saved first, copied from settings at the time")
    savings_amount = MoneyField(default=ZERO)
    next_expected_on = models.DateField(null=True, blank=True)
    next_expected_amount = MoneyField(null=True, blank=True)

    class Meta:
        db_table = "inflows"
        ordering = ["-received_on"]
        constraints = [
            models.CheckConstraint(condition=Q(amount__gt=0), name="inflows_amount_pos"),
            models.CheckConstraint(
                condition=Q(savings_amount__gte=0, savings_amount__lte=F("amount")), name="inflows_savings_within_amount"
            ),
            models.CheckConstraint(
                condition=Q(savings_share__gte=0, savings_share__lte=1), name="inflows_share_0_1"
            ),
            models.CheckConstraint(condition=_in("source", InflowSource), name="inflows_source_valid"),
        ]


# --------------------------------------------------------------------------- budgets
class BudgetPeriod(models.TextChoices):
    MONTH = "month", "Month"
    SEMESTER = "semester", "Semester"


class Budget(Owned):
    Period = BudgetPeriod

    name = models.CharField(max_length=80, blank=True, help_text="For one-offs: 'Books', 'Fest' ...")
    category = models.ForeignKey(
        Category, null=True, blank=True, on_delete=models.CASCADE, related_name="budgets"
    )
    period = models.CharField(max_length=8, choices=Period.choices, default=Period.MONTH)
    starts_on = models.DateField()
    ends_on = models.DateField()
    amount = MoneyField()
    rollover = models.BooleanField(default=True, help_text="Carry unspent money to the next period")
    is_one_off = models.BooleanField(default=False)

    class Meta:
        db_table = "budgets"
        ordering = ["-starts_on"]
        constraints = [
            models.CheckConstraint(condition=Q(amount__gte=0), name="budgets_amount_nonneg"),
            models.CheckConstraint(condition=Q(ends_on__gte=F("starts_on")), name="budgets_dates_ordered"),
            models.CheckConstraint(
                condition=Q(category__isnull=False) | ~Q(name=""), name="budgets_has_category_or_name"
            ),
            models.CheckConstraint(condition=_in("period", BudgetPeriod), name="budgets_period_valid"),
            models.UniqueConstraint(
                fields=["user", "category", "period", "starts_on"],
                condition=Q(category__isnull=False, is_one_off=False),
                name="budgets_one_envelope_per_period",
            ),
        ]


# --------------------------------------------------------------------------- friends and splits
class Friend(Owned):
    name = models.CharField(max_length=80)
    note = models.CharField(max_length=200, blank=True)
    is_archived = models.BooleanField(default=False)

    class Meta:
        db_table = "friends"
        ordering = ["name"]
        constraints = [models.UniqueConstraint(fields=["user", "name"], name="friends_unique_name_per_user")]

    def __str__(self):
        return self.name


class FriendGroup(Owned):
    name = models.CharField(max_length=80)
    members = models.ManyToManyField(Friend, related_name="groups", db_table="friend_group_members")

    class Meta:
        db_table = "friend_groups"
        constraints = [models.UniqueConstraint(fields=["user", "name"], name="friend_groups_unique_name")]

    def __str__(self):
        return self.name


class SplitMethod(models.TextChoices):
    EQUAL = "equal", "Equally"
    UNEQUAL = "unequal", "By amounts"


class Split(Owned):
    """A shared bill. paid_by is null when I paid."""

    Method = SplitMethod

    description = models.CharField(max_length=120)
    occurred_on = models.DateField()
    total = MoneyField()
    paid_by = models.ForeignKey(
        Friend, null=True, blank=True, on_delete=models.RESTRICT, related_name="splits_paid"
    )
    method = models.CharField(max_length=7, choices=Method.choices, default=Method.EQUAL)
    group = models.ForeignKey(FriendGroup, null=True, blank=True, on_delete=models.SET_NULL, related_name="splits")
    transaction = models.OneToOneField(
        Transaction, null=True, blank=True, on_delete=models.RESTRICT, related_name="split"
    )

    class Meta:
        db_table = "splits"
        ordering = ["-occurred_on", "-id"]
        constraints = [
            models.CheckConstraint(condition=Q(total__gt=0), name="splits_total_pos"),
            models.CheckConstraint(condition=_in("method", SplitMethod), name="splits_method_valid"),
        ]


class SplitShare(models.Model):
    """One person's share of a split. friend is null for my own share."""

    split = models.ForeignKey(Split, on_delete=models.CASCADE, related_name="shares")
    friend = models.ForeignKey(Friend, null=True, blank=True, on_delete=models.RESTRICT, related_name="shares")
    amount = MoneyField()
    settled_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "split_shares"
        constraints = [
            models.CheckConstraint(condition=Q(amount__gt=0), name="split_shares_amount_pos"),
            models.UniqueConstraint(
                fields=["split", "friend"], nulls_distinct=False, name="split_shares_one_per_person"
            ),
        ]


class Settlement(Owned):
    """Money that changed hands to clear IOUs. amount > 0: the friend paid me."""

    friend = models.ForeignKey(Friend, on_delete=models.RESTRICT, related_name="settlements")
    occurred_on = models.DateField()
    amount = MoneyField()
    transaction = models.OneToOneField(
        Transaction, null=True, blank=True, on_delete=models.RESTRICT, related_name="settlement"
    )
    note = models.CharField(max_length=120, blank=True)

    class Meta:
        db_table = "settlements"
        ordering = ["-occurred_on"]
        constraints = [models.CheckConstraint(condition=~Q(amount=0), name="settlements_amount_nonzero")]


# --------------------------------------------------------------------------- borrowing
class DebtLender(models.TextChoices):
    FRIEND = "friend", "Friend"
    FAMILY = "family", "Family"
    BNPL = "bnpl", "Buy now, pay later"
    CARD = "card", "Credit card"
    EDUCATION = "education", "Education loan"
    OTHER = "other", "Other"


class DebtPurpose(models.TextChoices):
    NEED = "need", "Need"
    WANT = "want", "Want"


class Debt(Owned):
    Lender = DebtLender
    Purpose = DebtPurpose

    lender_kind = models.CharField(max_length=9, choices=Lender.choices)
    lender_name = models.CharField(max_length=80)
    friend = models.ForeignKey(Friend, null=True, blank=True, on_delete=models.SET_NULL, related_name="loans_to_me")
    account = models.ForeignKey(Account, on_delete=models.RESTRICT, related_name="debts")
    purpose = models.CharField(max_length=4, choices=Purpose.choices)
    principal = MoneyField()
    annual_rate = RateField(default=Decimal("0"), help_text="Effective annual interest; 0 if interest-free")
    opened_on = models.DateField()
    due_on = models.DateField(null=True, blank=True)
    minimum_payment = MoneyField(null=True, blank=True)
    closed_on = models.DateField(null=True, blank=True)
    note = models.CharField(max_length=200, blank=True)

    class Meta:
        db_table = "debts"
        ordering = ["-annual_rate", "opened_on"]  # highest rate first: the payoff order
        constraints = [
            models.CheckConstraint(condition=Q(principal__gt=0), name="debts_principal_pos"),
            models.CheckConstraint(condition=Q(annual_rate__gte=0), name="debts_rate_nonneg"),
            models.CheckConstraint(condition=_in("lender_kind", DebtLender), name="debts_lender_valid"),
            models.CheckConstraint(condition=_in("purpose", DebtPurpose), name="debts_purpose_valid"),
        ]

    @property
    def is_interest_bearing(self) -> bool:
        return self.annual_rate > 0


# --------------------------------------------------------------------------- habits
class HabitKind(models.TextChoices):
    HABIT = "habit", "Habit"
    SUBSCRIPTION = "subscription", "Subscription"


class HabitFrequency(models.TextChoices):
    DAILY = "daily", "Every day"
    WEEKLY = "weekly", "Every week"
    MONTHLY = "monthly", "Every month"
    YEARLY = "yearly", "Every year"


class Habit(Owned):
    """A repeated small spend (chai, snacks) or a subscription, for the opportunity-cost check."""

    Kind = HabitKind
    Frequency = HabitFrequency

    name = models.CharField(max_length=80)
    kind = models.CharField(max_length=12, choices=Kind.choices, default=Kind.HABIT)
    amount = MoneyField(help_text="Cost each time")
    frequency = models.CharField(max_length=7, choices=Frequency.choices, default=Frequency.DAILY)
    category = models.ForeignKey(Category, null=True, blank=True, on_delete=models.SET_NULL, related_name="habits")
    is_active = models.BooleanField(default=True)
    started_on = models.DateField(null=True, blank=True)

    class Meta:
        db_table = "habits"
        ordering = ["name"]
        constraints = [
            models.CheckConstraint(condition=Q(amount__gt=0), name="habits_amount_pos"),
            models.CheckConstraint(condition=_in("kind", HabitKind), name="habits_kind_valid"),
            models.CheckConstraint(condition=_in("frequency", HabitFrequency), name="habits_frequency_valid"),
        ]

    def __str__(self):
        return self.name


# --------------------------------------------------------------------------- investing
class HoldingKind(models.TextChoices):
    INDEX_FUND = "index_fund", "Index fund"
    DEBT_FUND = "debt_fund", "Debt fund"
    RD = "rd", "Recurring deposit"
    FD = "fd", "Fixed deposit"
    PPF = "ppf", "PPF"
    GOLD = "gold", "Gold fund / SGB"
    OTHER = "other", "Other"


class Holding(Owned):
    Kind = HoldingKind

    name = models.CharField(max_length=120)
    kind = models.CharField(max_length=10, choices=Kind.choices, default=Kind.INDEX_FUND)
    account = models.ForeignKey(Account, on_delete=models.RESTRICT, related_name="holdings")
    sip_amount = MoneyField(null=True, blank=True, help_text="Planned monthly SIP")
    sip_day = models.PositiveSmallIntegerField(null=True, blank=True)
    min_sip_amount = MoneyField(null=True, blank=True, help_text="Fund's minimum; blank = use settings")
    units = models.DecimalField(max_digits=20, decimal_places=6, default=Decimal("0"))
    current_value = MoneyField(default=ZERO)
    valued_on = models.DateField(null=True, blank=True)
    is_active = models.BooleanField(default=True)

    class Meta:
        db_table = "holdings"
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint(fields=["user", "name"], name="holdings_unique_name_per_user"),
            models.CheckConstraint(condition=Q(sip_amount__isnull=True) | Q(sip_amount__gt=0), name="holdings_sip_pos"),
            models.CheckConstraint(
                condition=Q(sip_day__isnull=True) | Q(sip_day__gte=1, sip_day__lte=28), name="holdings_sip_day_1_28"
            ),
            models.CheckConstraint(condition=Q(units__gte=0), name="holdings_units_nonneg"),
            models.CheckConstraint(condition=Q(current_value__gte=0), name="holdings_value_nonneg"),
            models.CheckConstraint(condition=_in("kind", HoldingKind), name="holdings_kind_valid"),
        ]

    def __str__(self):
        return self.name


class HoldingFlow(models.Model):
    """Dated cash flow for XIRR. Investor's view: money put in is negative."""

    holding = models.ForeignKey(Holding, on_delete=models.CASCADE, related_name="flows")
    occurred_on = models.DateField()
    amount = MoneyField()
    units = models.DecimalField(max_digits=20, decimal_places=6, null=True, blank=True)
    nav = models.DecimalField(max_digits=16, decimal_places=4, null=True, blank=True)
    transaction = models.OneToOneField(
        Transaction, null=True, blank=True, on_delete=models.RESTRICT, related_name="holding_flow"
    )

    class Meta:
        db_table = "holding_flows"
        ordering = ["occurred_on", "id"]
        constraints = [models.CheckConstraint(condition=~Q(amount=0), name="holding_flows_amount_nonzero")]


# --------------------------------------------------------------------------- goals
class Goal(Owned):
    name = models.CharField(max_length=80)
    target = MoneyField()
    target_date = models.DateField()
    account = models.ForeignKey(
        Account, null=True, blank=True, on_delete=models.SET_NULL, related_name="goals",
        help_text="Where the goal's money is kept; its balance is the progress",
    )
    annual_return = RateField(default=Decimal("0"), help_text="Expected return on the goal money")
    achieved_on = models.DateField(null=True, blank=True)
    sort_order = models.PositiveSmallIntegerField(default=0)

    class Meta:
        db_table = "goals"
        ordering = ["sort_order", "target_date"]
        constraints = [
            models.CheckConstraint(condition=Q(target__gt=0), name="goals_target_pos"),
            models.CheckConstraint(condition=Q(annual_return__gt=-1), name="goals_return_gt_minus_1"),
        ]

    def __str__(self):
        return self.name


# --------------------------------------------------------------------------- net worth
class NetworthSnapshot(Owned):
    """Month-end picture. net_worth = cash + savings + investments + owed_to_me - i_owe."""

    month = models.DateField(help_text="First day of the month")
    cash = MoneyField(help_text="Cash + bank + UPI")
    savings = MoneyField()
    investments = MoneyField()
    owed_to_me = MoneyField()
    i_owe = MoneyField()
    net_worth = MoneyField()

    class Meta:
        db_table = "networth_snapshots"
        ordering = ["-month"]
        constraints = [
            models.UniqueConstraint(fields=["user", "month"], name="networth_one_per_month"),
            models.CheckConstraint(condition=Q(month__day=1), name="networth_month_is_first_day"),
            models.CheckConstraint(
                condition=Q(owed_to_me__gte=0, i_owe__gte=0), name="networth_iou_parts_nonneg"
            ),
            models.CheckConstraint(
                condition=Q(
                    net_worth=F("cash") + F("savings") + F("investments") + F("owed_to_me") - F("i_owe")
                ),
                name="networth_adds_up",
            ),
        ]


# --------------------------------------------------------------------------- auto-categorisation
class RuleMatchType(models.TextChoices):
    CONTAINS = "contains", "Contains"
    STARTS_WITH = "starts_with", "Starts with"
    EXACT = "exact", "Exactly"
    REGEX = "regex", "Pattern (regex)"


class Rule(Owned):
    MatchType = RuleMatchType

    name = models.CharField(max_length=80, blank=True)
    match_type = models.CharField(max_length=11, choices=MatchType.choices, default=MatchType.CONTAINS)
    pattern = models.CharField(max_length=200)
    case_sensitive = models.BooleanField(default=False)
    amount_min = MoneyField(null=True, blank=True)
    amount_max = MoneyField(null=True, blank=True)
    category = models.ForeignKey(Category, on_delete=models.CASCADE, related_name="rules")
    priority = models.PositiveSmallIntegerField(default=100, help_text="Lower runs first")
    is_active = models.BooleanField(default=True)

    class Meta:
        db_table = "rules"
        ordering = ["priority", "id"]
        constraints = [
            models.CheckConstraint(condition=_in("match_type", RuleMatchType), name="rules_match_type_valid"),
            models.CheckConstraint(
                condition=Q(amount_min__isnull=True) | Q(amount_max__isnull=True) | Q(amount_max__gte=F("amount_min")),
                name="rules_amount_range_ordered",
            ),
        ]

    def clean(self):
        import re

        from django.core.exceptions import ValidationError

        if self.match_type == self.MatchType.REGEX:
            try:
                re.compile(self.pattern)
            except re.error as exc:
                raise ValidationError({"pattern": f"Not a valid pattern: {exc}"}) from exc

    def __str__(self):
        return self.name or f"{self.get_match_type_display()} '{self.pattern}'"
