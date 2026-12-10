"""Phone-first screens. Every write goes through core.ledger."""
from __future__ import annotations

import datetime as dt
import functools
from decimal import Decimal

from django import forms as djforms
from django.conf import settings
from django.contrib import messages
from django.contrib.auth import login
from django.contrib.auth.views import LoginView
from django.contrib.auth.decorators import login_required
from django.contrib.auth.forms import UserCreationForm
from django.core.paginator import Paginator
from django.db import connection
from django.db import transaction as db_transaction
from django.db.models import Prefetch
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from . import dashboard, forms, ledger
from . import models as m
from .finance import monthly_rate
from .money import ZERO, fmt_inr, round_money, round_to
from .provision import is_provisioned, provision_user

HUNDRED = Decimal(100)


def app_view(view):
    """Login required, and make sure the user has accounts and categories."""

    @login_required
    @functools.wraps(view)
    def wrapper(request, *args, **kwargs):
        if not is_provisioned(request.user):
            provision_user(request.user)
        return view(request, *args, **kwargs)

    return wrapper


def _default_paid_from(request):
    accounts = list(forms.spendable_accounts(request.user))
    remembered = request.session.get("paid_from")
    for a in accounts:
        if a.id == remembered:
            return a
    for role in (m.AccountRole.UPI, m.AccountRole.CASH):
        for a in accounts:
            if a.role == role:
                return a
    return accounts[0] if accounts else None


def _purchase_warning(request, amount):
    s = request.user.pfms_settings
    if amount >= s.purchase_alert_threshold:
        rows = dashboard.growth_table(lump_sum=amount, annual_return=s.expected_return, inflation=s.inflation)
        parts = ", ".join(f"{fmt_inr(nominal)} in {years} years" for years, nominal, _ in rows)
        messages.info(request, f"Invested instead at {s.expected_return * 100:.1f}%, {fmt_inr(amount)} would grow to {parts}.")


# --------------------------------------------------------------------------- home
@app_view
def home(request):
    numbers = dashboard.home_numbers(request.user, timezone.localdate())
    recent = (
        m.Transaction.objects.filter(user=request.user, status=m.TransactionStatus.POSTED)
        .exclude(kind=m.TransactionKind.OPENING)
        .select_related("category")
        .prefetch_related(Prefetch("lines", queryset=m.TransactionLine.objects.select_related("account")))[:5]
    )
    undo_id = request.session.get("undo_txn") if request.session.pop("show_undo", False) else None
    return render(request, "core/home.html", {
        "n": numbers, "recent": [{"txn": t, **_describe(t)} for t in recent], "undo_id": undo_id,
    })


# --------------------------------------------------------------------------- quick add
@app_view
def quick_add(request):
    user = request.user
    if request.method == "POST":
        form = forms.QuickAddForm(request.POST, user=user)
        if form.is_valid():
            d = form.cleaned_data
            try:
                txn = ledger.record_expense(
                    user, amount=d["amount"], category=d["category"], paid_from=d["paid_from"],
                    occurred_on=d["occurred_on"] or timezone.localdate(), note=d["note"],
                )
            except ledger.LedgerError as exc:
                form.add_error(None, str(exc))
            else:
                request.session["paid_from"] = d["paid_from"].id
                request.session["undo_txn"] = txn.id
                request.session["show_undo"] = True
                messages.success(request, f"{fmt_inr(d['amount'])} {d['category'].name} from {d['paid_from'].name}.")
                _purchase_warning(request, d["amount"])
                return redirect("home")
    else:
        form = forms.QuickAddForm(user=user, initial={"paid_from": _default_paid_from(request)})
    return render(request, "core/quick_add.html", {
        "form": form,
        "categories": forms.expense_categories(user).filter(is_quick_add=True),
        "more_categories": forms.expense_categories(user).filter(is_quick_add=False),
        "frequent": ledger.frequent_spends(user),
        "paid_from": _default_paid_from(request),
    })


@app_view
@require_POST
def undo_last(request):
    txn_id = request.session.pop("undo_txn", None)
    txn = m.Transaction.objects.filter(user=request.user, pk=txn_id, status=m.TransactionStatus.POSTED).first()
    if txn:
        ledger.void(request.user, txn, reason="Undo right after adding")
        messages.success(request, f"Undone: {txn.description}.")
    return redirect("home")


# --------------------------------------------------------------------------- money in
@app_view
def money_in(request):
    user = request.user
    settings = user.pfms_settings
    if request.method == "POST":
        form = forms.MoneyInForm(request.POST, user=user)
        if form.is_valid():
            d = form.cleaned_data
            try:
                result = ledger.record_inflow(
                    user, amount=d["amount"], source=d["source"], into=d["into"], received_on=d["received_on"],
                    next_expected_on=d["next_expected_on"], savings_share=d["savings_pct"] / HUNDRED,
                    note=d["note"],
                )
            except ledger.LedgerError as exc:
                form.add_error(None, str(exc))
            else:
                saved = f" Saved {fmt_inr(result.saved)} first." if result.saved else ""
                messages.success(request, f"{fmt_inr(d['amount'])} received.{saved}")
                return redirect("home")
    else:
        today = timezone.localdate()
        form = forms.MoneyInForm(user=user, initial={
            "savings_pct": round_money(settings.savings_share * HUNDRED),
            "next_expected_on": dashboard.add_months(today, 1),
            "into": forms.spendable_accounts(user).filter(role=m.AccountRole.UPI).first(),
        })
    return render(request, "core/form_page.html", {
        "form": form, "title": "Money in", "submit": "Add money in",
        "intro": "The savings share moves to Savings the moment money arrives. Pay yourself first.",
    })


@app_view
def transfer(request):
    user = request.user
    if request.method == "POST":
        form = forms.TransferForm(request.POST, user=user)
        if form.is_valid():
            d = form.cleaned_data
            try:
                ledger.transfer(user, amount=d["amount"], from_account=d["from_account"],
                                to_account=d["to_account"], occurred_on=d["occurred_on"], note=d["note"])
            except ledger.LedgerError as exc:
                form.add_error(None, str(exc))
            else:
                messages.success(request, f"Moved {fmt_inr(d['amount'])} from {d['from_account']} to {d['to_account']}.")
                return redirect("accounts")
    else:
        form = forms.TransferForm(user=user)
    return render(request, "core/form_page.html", {
        "form": form, "title": "Move money", "submit": "Move",
        "intro": "For ATM withdrawals, UPI top-ups, or adding to Savings.",
    })


# --------------------------------------------------------------------------- transactions
@app_view
def transactions(request):
    qs = (
        m.Transaction.objects.filter(user=request.user)
        .select_related("category")
        .prefetch_related(Prefetch("lines", queryset=m.TransactionLine.objects.select_related("account")))
    )
    show_void = request.GET.get("void") == "1"
    if not show_void:
        qs = qs.filter(status=m.TransactionStatus.POSTED)
    page = Paginator(qs, 40).get_page(request.GET.get("page"))
    rows = [{"txn": t, **_describe(t)} for t in page]
    return render(request, "core/transactions.html", {"page": page, "rows": rows, "show_void": show_void})


def _describe(txn):
    """Plain-language amount and direction, hiding debits and credits."""
    lines = list(txn.lines.all())
    kinds = {line.account.kind for line in lines}
    if m.AccountKind.EXPENSE in kinds and txn.kind != m.TransactionKind.SPLIT:
        amount = sum((l.amount for l in lines if l.account.kind == m.AccountKind.EXPENSE), ZERO)
        source = ", ".join(l.account.name for l in lines if l.amount < 0)
        return {"sign": "-", "amount": amount, "detail": source}
    if txn.kind == m.TransactionKind.SPLIT:
        total = -sum((l.amount for l in lines if l.amount < 0), ZERO)
        return {"sign": "-", "amount": total, "detail": "shared bill"}
    if m.AccountKind.INCOME in kinds:
        amount = -sum((l.amount for l in lines if l.account.kind == m.AccountKind.INCOME), ZERO)
        into = ", ".join(l.account.name for l in lines if l.amount > 0)
        return {"sign": "+", "amount": amount, "detail": f"into {into}"}
    moved = sum((l.amount for l in lines if l.amount > 0), ZERO)
    src = ", ".join(l.account.name for l in lines if l.amount < 0)
    dst = ", ".join(l.account.name for l in lines if l.amount > 0)
    return {"sign": "", "amount": moved, "detail": f"{src} → {dst}"}


@app_view
def transaction_edit(request, pk):
    user = request.user
    txn = get_object_or_404(m.Transaction, pk=pk, user=user)
    editable = ledger.is_simple_expense(txn)
    history = m.AuditLog.objects.filter(transaction_ref=txn.pk, user=user)
    form = None
    if editable:
        lines = list(txn.lines.select_related("account"))
        debit = next(l for l in lines if l.amount > 0)
        credit = next(l for l in lines if l.amount < 0)
        if request.method == "POST":
            form = forms.ExpenseEditForm(request.POST, user=user)
            if form.is_valid():
                d = form.cleaned_data
                try:
                    ledger.edit_expense(user, txn, amount=d["amount"], category=d["category"],
                                        paid_from=d["paid_from"], occurred_on=d["occurred_on"],
                                        description=d["description"])
                except ledger.LedgerError as exc:
                    form.add_error(None, str(exc))
                else:
                    messages.success(request, "Saved. The change is in the edit history.")
                    return redirect("transactions")
        else:
            form = forms.ExpenseEditForm(user=user, initial={
                "amount": debit.amount, "category": txn.category, "paid_from": credit.account,
                "occurred_on": txn.occurred_on, "description": txn.description,
            })
    return render(request, "core/transaction_edit.html", {
        "txn": txn, "form": form, "editable": editable, "history": history, **_describe(txn),
    })


@app_view
@require_POST
def transaction_void(request, pk):
    txn = get_object_or_404(m.Transaction, pk=pk, user=request.user)
    try:
        ledger.void(request.user, txn, reason=request.POST.get("reason", ""))
    except ledger.LedgerError as exc:
        messages.error(request, str(exc))
    else:
        messages.success(request, "Voided. It no longer counts, and the history keeps a record.")
    return redirect("transactions")


# --------------------------------------------------------------------------- accounts
@app_view
def accounts(request):
    user = request.user
    if request.method == "POST":
        form = forms.AccountForm(request.POST, user=user)
        if form.is_valid():
            m.Account.objects.create(user=user, name=form.cleaned_data["name"], kind=m.AccountKind.ASSET,
                                     role=form.cleaned_data["role"])
            messages.success(request, "Account added.")
            return redirect("accounts")
    else:
        form = forms.AccountForm(user=user)
    bal = ledger.balances(user)
    groups = []
    for title, kinds in (("What you have", [m.AccountKind.ASSET]), ("What you owe", [m.AccountKind.LIABILITY])):
        rows = [(a, bal.get(a.id, ZERO)) for a in m.Account.objects.filter(user=user, kind__in=kinds, is_archived=False)]
        if rows:
            groups.append((title, rows, sum((v for _, v in rows), ZERO)))
    return render(request, "core/accounts.html", {
        "groups": groups, "form": form, "trial_balance": ledger.trial_balance(user),
        "net_worth": sum((g[2] for g in groups), ZERO),
    })


# --------------------------------------------------------------------------- friends
@app_view
def friends(request):
    user = request.user
    if request.method == "POST":
        form = forms.SplitForm(request.POST, user=user)
        if form.is_valid():
            d = form.cleaned_data
            people = [m.Friend.objects.get_or_create(user=user, name=n)[0] for n in d["friends"]]
            heads = len(people) + (1 if d["include_me"] else 0)
            total_paise = int(d["total"] * 100)
            base, extra = divmod(total_paise, heads)
            amounts = [Decimal(base + (1 if i < extra else 0)) / 100 for i in range(heads)]
            # Leftover paise go to friends first; I paid, so I never charge myself less than them.
            friend_amounts = amounts[: len(people)]
            my_share = amounts[len(people)] if d["include_me"] else ZERO
            try:
                with db_transaction.atomic():
                    ledger.record_split(
                        user, description=d["description"], total=d["total"], my_share=my_share,
                        friends_shares=dict(zip(people, friend_amounts)), paid_from=d["paid_from"],
                        category=d["category"], occurred_on=d["occurred_on"],
                    )
            except ledger.LedgerError as exc:
                form.add_error(None, str(exc))
            else:
                messages.success(request, f"Split {fmt_inr(d['total'])} with {', '.join(p.name for p in people)}.")
                return redirect("friends")
    else:
        form = forms.SplitForm(user=user, initial={"category": forms.expense_categories(user).filter(name="Outings").first()})
    rows = []
    for friend, net in dashboard.friend_balances(user):
        reminder = ""
        if net > 0:
            last = (
                m.Split.objects.filter(user=user, shares__friend=friend, paid_by__isnull=True,
                                       transaction__status=m.TransactionStatus.POSTED)
                .order_by("-occurred_on").first()
            )
            what = f" (last: {last.description}, {last.occurred_on:%d %b})" if last else ""
            reminder = f"Hi {friend.name}, a quick reminder: you owe me {fmt_inr(net)}{what}. UPI is fine. Thanks!"
        rows.append({"friend": friend, "net": net, "reminder": reminder,
                     "settle": forms.SettleForm(user=user, initial={"friend": friend, "amount": abs(net) or None})})
    return render(request, "core/friends.html", {"form": form, "rows": rows})


@app_view
@require_POST
def settle(request):
    user = request.user
    form = forms.SettleForm(request.POST, user=user)
    if not form.is_valid():
        messages.error(request, "Could not record that: check the amount.")
        return redirect("friends")
    d = form.cleaned_data
    friends_acct = m.Account.objects.get(user=user, role=m.AccountRole.FRIENDS)
    amount = round_money(d["amount"])
    signed = amount if d["direction"] == "in" else -amount
    with db_transaction.atomic():
        if signed > 0:
            txn = ledger.transfer(user, amount=amount, from_account=friends_acct, to_account=d["account"],
                                  note=f"{d['friend'].name} paid me back", kind=m.TransactionKind.SETTLEMENT)
        else:
            txn = ledger.transfer(user, amount=amount, from_account=d["account"], to_account=friends_acct,
                                  note=f"I paid {d['friend'].name}", kind=m.TransactionKind.SETTLEMENT)
        m.Settlement.objects.create(user=user, friend=d["friend"], occurred_on=txn.occurred_on,
                                    amount=signed, transaction=txn)
    messages.success(request, f"Recorded {fmt_inr(amount)} with {d['friend'].name}.")
    return redirect("friends")


# --------------------------------------------------------------------------- habits
@app_view
def habits(request):
    user = request.user
    s = user.pfms_settings
    habit_form = forms.HabitForm(prefix="h")
    check_form = forms.PurchaseCheckForm(prefix="p")
    check_rows = None
    if request.method == "POST" and "h-name" in request.POST:
        habit_form = forms.HabitForm(request.POST, prefix="h")
        if habit_form.is_valid():
            habit = habit_form.save(commit=False)
            habit.user = user
            habit.amount = round_money(habit.amount)
            habit.save()
            messages.success(request, f"Added {habit.name}.")
            return redirect("habits")
    elif request.GET.get("p-amount"):
        check_form = forms.PurchaseCheckForm(request.GET, prefix="p")
        if check_form.is_valid():
            check_rows = dashboard.growth_table(
                lump_sum=check_form.cleaned_data["amount"], annual_return=s.expected_return, inflation=s.inflation
            )
    return render(request, "core/habits.html", {
        "rows": dashboard.habit_rows(user), "habit_form": habit_form, "check_form": check_form,
        "check_rows": check_rows, "settings": s, "horizons": dashboard.HORIZONS,
        "monthly_rate": monthly_rate(s.expected_return),
    })


@app_view
@require_POST
def habit_stop(request, pk):
    habit = get_object_or_404(m.Habit, pk=pk, user=request.user)
    habit.is_active = False
    habit.save(update_fields=["is_active", "updated_at"])
    messages.success(request, f"Stopped tracking {habit.name}.")
    return redirect("habits")


# --------------------------------------------------------------------------- settings
@app_view
def settings_view(request):
    s = request.user.pfms_settings
    if request.method == "POST":
        form = forms.SettingsForm(request.POST)
        if form.is_valid():
            d = form.cleaned_data
            s.savings_share = d["savings_pct"] / HUNDRED
            s.expected_return = d["return_pct"] / HUNDRED
            s.inflation = d["inflation_pct"] / HUNDRED
            for key in ("horizon_years", "reserve_months", "reserve_lookback_months", "theme"):
                setattr(s, key, d[key])
            s.purchase_alert_threshold = round_money(d["purchase_alert_threshold"])
            s.min_sip_amount = round_money(d["min_sip_amount"])
            s.save()
            messages.success(request, "Settings saved.")
            return redirect("settings")
    else:
        form = forms.SettingsForm(initial={
            "savings_pct": round_to(s.savings_share * HUNDRED, 4),
            "return_pct": round_to(s.expected_return * HUNDRED, 4),
            "inflation_pct": round_to(s.inflation * HUNDRED, 4), "horizon_years": s.horizon_years,
            "reserve_months": s.reserve_months, "reserve_lookback_months": s.reserve_lookback_months,
            "purchase_alert_threshold": s.purchase_alert_threshold, "min_sip_amount": s.min_sip_amount,
            "theme": s.theme,
        })
    from sanctum import wisdom
    return render(request, "sanctum/settings.html", {"form": form, "principles": wisdom.PRINCIPLES})


# --------------------------------------------------------------------------- sign-up
class SignupForm(UserCreationForm):
    code = djforms.CharField(label="Invite code", required=False, strip=True,
                           widget=djforms.TextInput(attrs={"autocomplete": "off", "autocapitalize": "none"}))

    class Meta(UserCreationForm.Meta):
        model = m.User
        fields = ("username",)

    def __init__(self, *args, need_code=False, **kwargs):
        super().__init__(*args, **kwargs)
        self.need_code = need_code
        if not need_code:
            del self.fields["code"]
        else:
            self.fields["code"].required = True
        self.fields["username"].help_text = "Letters, digits and @ . + - _ only. You sign in with this."
        self.fields["username"].widget.attrs.update({"autocomplete": "username", "autocapitalize": "none", "autofocus": True})
        for name in ("password1", "password2"):
            self.fields[name].widget.attrs["autocomplete"] = "new-password"
        self.fields["password1"].help_text = "At least 10 characters, not a common password."

    def clean_code(self):
        import hmac
        code = self.cleaned_data.get("code", "")
        if self.need_code and not hmac.compare_digest(code.encode(), settings.SIGNUP_CODE.encode()):
            raise djforms.ValidationError("That invite code is not right.")
        return code


def signup_state():
    """'owner' on a fresh install, otherwise 'open' or 'closed'."""
    if not m.User.objects.exists():
        return "owner"
    return "open" if settings.SIGNUP_MODE != "closed" else "closed"


def signup(request):
    if request.user.is_authenticated:
        return redirect("sanctuary")
    state = signup_state()
    need_code = bool(settings.SIGNUP_CODE) and state == "open"
    form = None
    if state != "closed":
        form = SignupForm(request.POST or None, need_code=need_code)
        if request.method == "POST" and form.is_valid():
            since = timezone.now() - dt.timedelta(hours=1)
            with db_transaction.atomic():
                with connection.cursor() as cur:
                    cur.execute("SELECT pg_advisory_xact_lock(7231)")  # serialise sign-ups: one owner, a fair cap
                first = not m.User.objects.exists()
                if not first and settings.SIGNUP_MODE == "closed":
                    return redirect("signup")
                if not first and m.User.objects.filter(date_joined__gte=since).count() >= settings.SIGNUP_PER_HOUR:
                    form.add_error(None, "Many accounts were created in the last hour. Please try again a little later.")
                else:
                    user = form.save(commit=False)
                    user.is_staff = user.is_superuser = first   # only the first account on an install administers it
                    user.save()
                    provision_user(user)
            if form.errors:
                return render(request, "registration/signup.html", {"form": form, "state": state}, status=429)
            login(request, user, backend="django.contrib.auth.backends.ModelBackend")
            messages.success(request, "Your account is ready." + (" As the first account, you also administer this install." if first else ""))
            return redirect("begin")
    return render(request, "registration/signup.html", {"form": form, "state": state}, status=403 if state == "closed" else 200)


def setup_owner(request):
    """Old first-run address; sign-up now covers it."""
    return redirect("signup")


# --------------------------------------------------------------------------- recovery (no email)
RECOVERY_WINDOW = dt.timedelta(minutes=15)


def recovery_enabled():
    return len(settings.RECOVERY_CODE) >= settings.RECOVERY_MIN_LENGTH


class RecoveryCodeForm(djforms.Form):
    code = djforms.CharField(label="Recovery code", strip=True,
                             widget=djforms.PasswordInput(attrs={"autocomplete": "off", "autofocus": True}))

    def clean_code(self):
        import hmac
        code = self.cleaned_data["code"]
        if not hmac.compare_digest(code.encode(), settings.RECOVERY_CODE.encode()):
            raise djforms.ValidationError("That code does not match PFMS_RECOVERY_CODE.")
        return code


class RecoveryResetForm(djforms.Form):
    user = djforms.ModelChoiceField(label="Your username", queryset=m.User.objects.none(), empty_label=None)
    password1 = djforms.CharField(label="New password", strip=False,
                                  widget=djforms.PasswordInput(attrs={"autocomplete": "new-password"}),
                                  help_text="At least 10 characters, not a common password.")
    password2 = djforms.CharField(label="New password again", strip=False,
                                  widget=djforms.PasswordInput(attrs={"autocomplete": "new-password"}))

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["user"].queryset = m.User.objects.order_by("date_joined")
        self.fields["user"].label_from_instance = lambda u: f"{u.username} (created {timezone.localtime(u.date_joined):%d %b %Y})"

    def clean(self):
        from django.contrib.auth.password_validation import validate_password
        data = super().clean()
        p1, p2 = data.get("password1"), data.get("password2")
        if p1 and p2 and p1 != p2:
            self.add_error("password2", "The two passwords differ.")
        elif p1 and data.get("user"):
            try:
                validate_password(p1, data["user"])
            except djforms.ValidationError as exc:
                self.add_error("password1", exc)
        return data


def recover(request):
    """Forgotten username or password. Locked unless the host sets PFMS_RECOVERY_CODE."""
    ctx = {"enabled": recovery_enabled(), "too_short": 0 < len(settings.RECOVERY_CODE) < settings.RECOVERY_MIN_LENGTH}
    if not ctx["enabled"]:
        return render(request, "registration/recover.html", ctx)
    ok_at = request.session.get("recovery_ok_at")
    unlocked = ok_at is not None and timezone.now().timestamp() - ok_at < RECOVERY_WINDOW.total_seconds()
    if not unlocked:
        form = RecoveryCodeForm(request.POST or None)
        if request.method == "POST":
            if form.is_valid():
                request.session.cycle_key()
                request.session["recovery_ok_at"] = timezone.now().timestamp()
                return redirect("recover")
            import time
            time.sleep(1)   # slows guessing; the code itself should be long and random
        return render(request, "registration/recover.html", {**ctx, "form": form, "step": "code"})
    form = RecoveryResetForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        user = form.cleaned_data["user"]
        user.set_password(form.cleaned_data["password1"])   # signs out every other session of this account
        user.save(update_fields=["password"])
        request.session.pop("recovery_ok_at", None)
        login(request, user, backend="django.contrib.auth.backends.ModelBackend")
        messages.success(request, f"Signed in as {user.username}. Now remove PFMS_RECOVERY_CODE in Vercel and redeploy, "
                                  "so this page locks again.")
        return redirect("sanctuary")
    return render(request, "registration/recover.html", {**ctx, "form": form, "step": "reset"})


class PFMSLoginView(LoginView):
    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["needs_setup"] = not m.User.objects.exists()
        context["signup_state"] = signup_state()
        return context
