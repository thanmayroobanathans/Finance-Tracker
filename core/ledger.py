"""Ledger service: the only place that writes transactions.

Every function posts a balanced double-entry transaction (the database trigger
double-checks at commit). The interface never shows debits and credits.
Posted transactions are never deleted: they are voided, and every edit or void
is written to the audit log with a before/after snapshot.
"""
from __future__ import annotations

import datetime as dt
from dataclasses import dataclass
from decimal import Decimal

from django.db import transaction
from django.db.models import Count, Max, Sum
from django.utils import timezone

from . import models as m
from .money import ZERO, D, round_money, with_money_context
from .provision import SOURCE_CATEGORY

SPENDABLE_ROLES = (m.AccountRole.CASH, m.AccountRole.BANK, m.AccountRole.UPI)


class LedgerError(ValueError):
    """A request the ledger refuses, with a message fit to show the user."""


# --------------------------------------------------------------------------- helpers
def _amount(value) -> Decimal:
    amount = round_money(D(value))
    if amount <= 0:
        raise LedgerError("Amount must be more than ₹0.00.")
    return amount


def _own(user, account: m.Account) -> m.Account:
    if account.user_id != user.id:
        raise LedgerError("That account is not yours.")
    if account.is_archived:
        raise LedgerError(f"{account.name} is archived.")
    return account


def snapshot(txn: m.Transaction) -> dict:
    """JSON-safe picture of a transaction, for the audit log."""
    return {
        "occurred_on": txn.occurred_on.isoformat(),
        "description": txn.description,
        "kind": txn.kind,
        "status": txn.status,
        "category": txn.category.name if txn.category_id else None,
        "lines": [
            {"account": line.account.name, "amount": str(line.amount)}
            for line in txn.lines.select_related("account").order_by("id")
        ],
    }


@transaction.atomic
def post(user, *, occurred_on, kind, lines, description="", category=None, source=m.TransactionSource.MANUAL):
    """Post a transaction. ``lines`` is a list of (account, signed amount): debit +, credit -."""
    if len(lines) < 2:
        raise LedgerError("A transaction needs at least two lines.")
    prepared = []
    for account, amount in lines:
        value = round_money(D(amount))
        if value == 0:
            raise LedgerError("Lines cannot be zero.")
        prepared.append((_own(user, account), value))
    if sum((a for _, a in prepared), ZERO) != 0:
        raise LedgerError("Transaction does not balance.")
    if category is not None and category.user_id != user.id:
        raise LedgerError("That category is not yours.")
    txn = m.Transaction.objects.create(
        user=user, occurred_on=occurred_on, kind=kind, description=description[:200],
        category=category, source=source,
    )
    m.TransactionLine.objects.bulk_create(
        [m.TransactionLine(transaction=txn, account=a, amount=v) for a, v in prepared]
    )
    return txn


# --------------------------------------------------------------------------- everyday postings
def record_expense(user, *, amount, category: m.Category, paid_from: m.Account, occurred_on=None,
                   note="", source=m.TransactionSource.QUICK_ADD):
    if category.kind != m.CategoryKind.EXPENSE:
        raise LedgerError("Pick a spending category.")
    value = _amount(amount)
    return post(
        user, occurred_on=occurred_on or timezone.localdate(), kind=m.TransactionKind.EXPENSE,
        description=note or category.name, category=category, source=source,
        lines=[(category.account, value), (paid_from, -value)],
    )


def transfer(user, *, amount, from_account: m.Account, to_account: m.Account, occurred_on=None,
             note="", kind=m.TransactionKind.TRANSFER):
    if from_account.pk == to_account.pk:
        raise LedgerError("Pick two different accounts.")
    value = _amount(amount)
    return post(
        user, occurred_on=occurred_on or timezone.localdate(), kind=kind,
        description=note or f"{from_account.name} → {to_account.name}",
        lines=[(to_account, value), (from_account, -value)],
    )


@dataclass
class InflowResult:
    inflow: m.Inflow
    saved: Decimal


@transaction.atomic
@with_money_context
def record_inflow(user, *, amount, source, into: m.Account, received_on=None, next_expected_on=None,
                  next_expected_amount=None, savings_share=None, note=""):
    """Money in, then pay yourself first: the savings share moves to Savings straight away."""
    settings = user.pfms_settings
    share = D(settings.savings_share if savings_share is None else savings_share)
    if not (0 <= share <= 1):
        raise LedgerError("Savings share must be between 0% and 100%.")
    value = _amount(amount)
    received_on = received_on or timezone.localdate()
    category = m.Category.objects.get(user=user, kind=m.CategoryKind.INCOME, name=SOURCE_CATEGORY[source])
    label = note or m.InflowSource(source).label
    income = post(
        user, occurred_on=received_on, kind=m.TransactionKind.INCOME, description=label, category=category,
        source=m.TransactionSource.MANUAL, lines=[(into, value), (category.account, -value)],
    )
    saved = round_money(value * share)
    saving_txn = None
    if saved > 0:
        savings = m.Account.objects.get(user=user, role=m.AccountRole.SAVINGS)
        saving_txn = transfer(
            user, amount=saved, from_account=into, to_account=savings, occurred_on=received_on,
            note=f"Pay yourself first ({share * 100:.0f}% of {label})", kind=m.TransactionKind.SAVING,
        )
    inflow = m.Inflow.objects.create(
        user=user, transaction=income, savings_transaction=saving_txn, source=source, source_note=note,
        received_on=received_on, amount=value, savings_share=share, savings_amount=saved,
        next_expected_on=next_expected_on, next_expected_amount=next_expected_amount,
    )
    return InflowResult(inflow, saved)


@transaction.atomic
def record_split(user, *, description, total, my_share, friends_shares: dict, paid_from: m.Account,
                 category: m.Category, occurred_on=None):
    """I paid a shared bill. My share is spending; friends' shares are owed to me."""
    total = _amount(total)
    my_share = round_money(D(my_share))
    shares = {f: _amount(a) for f, a in friends_shares.items()}
    if my_share + sum(shares.values(), ZERO) != total:
        raise LedgerError("Shares must add up to the total.")
    friends_acct = m.Account.objects.get(user=user, role=m.AccountRole.FRIENDS)
    owed = sum(shares.values(), ZERO)
    lines = [(paid_from, -total), (friends_acct, owed)]
    if my_share > 0:
        lines.append((category.account, my_share))
    txn = post(user, occurred_on=occurred_on or timezone.localdate(), kind=m.TransactionKind.SPLIT,
               description=description, category=category, lines=lines)
    all_shares = list(shares.values()) + ([my_share] if my_share > 0 else [])
    method = m.SplitMethod.EQUAL if max(all_shares) - min(all_shares) <= Decimal("0.01") else m.SplitMethod.UNEQUAL
    split = m.Split.objects.create(
        user=user, description=description, occurred_on=txn.occurred_on, total=total,
        transaction=txn, method=method,
    )
    if my_share > 0:
        m.SplitShare.objects.create(split=split, friend=None, amount=my_share)
    for friend, amount in shares.items():
        m.SplitShare.objects.create(split=split, friend=friend, amount=amount)
    return split


# --------------------------------------------------------------------------- corrections
@transaction.atomic
def void(user, txn: m.Transaction, reason=""):
    if txn.user_id != user.id:
        raise LedgerError("That transaction is not yours.")
    if txn.status == m.TransactionStatus.VOID:
        raise LedgerError("Already voided.")
    if hasattr(txn, "inflow") or hasattr(txn, "inflow_saving"):
        inflow = getattr(txn, "inflow", None) or getattr(txn, "inflow_saving", None)
        others = [t for t in (inflow.transaction, inflow.savings_transaction) if t and t.pk != txn.pk]
    else:
        others = []
    before = snapshot(txn)
    for t in [txn, *others]:
        if t.status == m.TransactionStatus.VOID:
            continue
        t.status = m.TransactionStatus.VOID
        t.voided_at = timezone.now()
        t.void_reason = reason[:200]
        t.save(update_fields=["status", "voided_at", "void_reason", "updated_at"])
        m.AuditLog.objects.create(
            user=user, transaction=t, transaction_ref=t.pk, action=m.AuditLogAction.VOID,
            before=before if t.pk == txn.pk else snapshot(t), after=snapshot(t), note=reason[:200],
        )
    return txn


def is_simple_expense(txn: m.Transaction) -> bool:
    lines = list(txn.lines.all())
    return (
        txn.kind == m.TransactionKind.EXPENSE
        and txn.status == m.TransactionStatus.POSTED
        and len(lines) == 2
        and sum(1 for line in lines if line.amount > 0) == 1
    )


@transaction.atomic
def edit_expense(user, txn: m.Transaction, *, amount, category: m.Category, paid_from: m.Account,
                 occurred_on, description):
    """Change a posted expense in place and record before/after in the audit log."""
    if txn.user_id != user.id:
        raise LedgerError("That transaction is not yours.")
    if not is_simple_expense(txn):
        raise LedgerError("Only a simple spend can be edited; void and re-enter anything else.")
    value = _amount(amount)
    _own(user, paid_from)
    before = snapshot(txn)
    txn.lines.all().delete()
    m.TransactionLine.objects.bulk_create([
        m.TransactionLine(transaction=txn, account=category.account, amount=value),
        m.TransactionLine(transaction=txn, account=paid_from, amount=-value),
    ])
    txn.category = category
    txn.occurred_on = occurred_on
    txn.description = (description or category.name)[:200]
    txn.save()
    after = snapshot(txn)
    if after != before:
        m.AuditLog.objects.create(
            user=user, transaction=txn, transaction_ref=txn.pk, action=m.AuditLogAction.EDIT,
            before=before, after=after,
        )
    return txn


# --------------------------------------------------------------------------- reading balances
def posted_lines(user):
    return m.TransactionLine.objects.filter(transaction__user=user, transaction__status=m.TransactionStatus.POSTED)


def balances(user, as_of: dt.date | None = None) -> dict[int, Decimal]:
    """Account id -> signed balance (debit positive). Voided transactions are ignored."""
    qs = posted_lines(user)
    if as_of:
        qs = qs.filter(transaction__occurred_on__lte=as_of)
    rows = qs.values("account_id").annotate(total=Sum("amount"))
    return {row["account_id"]: row["total"] for row in rows}


def balance_of_roles(user, roles, as_of=None) -> Decimal:
    ids = set(m.Account.objects.filter(user=user, role__in=roles).values_list("id", flat=True))
    return sum((v for k, v in balances(user, as_of).items() if k in ids), ZERO)


def trial_balance(user) -> Decimal:
    """Sum of every posted line. Always 0.00 in a healthy ledger."""
    return posted_lines(user).aggregate(t=Sum("amount"))["t"] or ZERO


def spending_between(user, start: dt.date, end: dt.date) -> Decimal:
    """Net spending (expense accounts) for start <= date <= end."""
    return (
        posted_lines(user)
        .filter(account__kind=m.AccountKind.EXPENSE, transaction__occurred_on__range=(start, end))
        .aggregate(t=Sum("amount"))["t"]
        or ZERO
    )


def income_between(user, start: dt.date, end: dt.date) -> Decimal:
    total = (
        posted_lines(user)
        .filter(account__kind=m.AccountKind.INCOME, transaction__occurred_on__range=(start, end))
        .aggregate(t=Sum("amount"))["t"]
        or ZERO
    )
    return -total  # income accounts carry credits


def frequent_spends(user, days: int = 60, limit: int = 6):
    """Most repeated (category, amount, paid-from) combinations, for one-tap repeat."""
    since = timezone.localdate() - dt.timedelta(days=days)
    rows = (
        m.TransactionLine.objects.filter(
            transaction__user=user, transaction__status=m.TransactionStatus.POSTED,
            transaction__kind=m.TransactionKind.EXPENSE, transaction__occurred_on__gte=since,
            amount__gt=0, account__kind=m.AccountKind.EXPENSE,
        )
        .exclude(transaction__category__isnull=True)
        .values("transaction__category_id", "transaction__category__name", "amount")
        .annotate(n=Count("id"), last=Max("transaction__occurred_on"))
        .order_by("-n", "-last")[:limit]
    )
    return [
        {"category_id": r["transaction__category_id"], "category": r["transaction__category__name"],
         "amount": r["amount"], "times": r["n"]}
        for r in rows
    ]


__all__ = [
    "LedgerError", "post", "record_expense", "transfer", "record_inflow", "record_split", "void",
    "edit_expense", "is_simple_expense", "balances", "balance_of_roles", "trial_balance",
    "spending_between", "income_between", "frequent_spends", "snapshot", "SPENDABLE_ROLES",
]
