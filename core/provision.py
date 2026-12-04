"""Give a new user their default accounts, categories, settings and rules.

Called by the seed script and automatically on first login, so a user made with
``createsuperuser`` gets a working setup too.
"""
from django.db import transaction

from . import models as m

ASSET_ACCOUNTS = [
    ("Cash", m.AccountRole.CASH),
    ("Bank", m.AccountRole.BANK),
    ("UPI", m.AccountRole.UPI),
    ("Friends (owed by/to)", m.AccountRole.FRIENDS),
    ("Savings", m.AccountRole.SAVINGS),
    ("Investments", m.AccountRole.INVESTMENT),
]

# (name, quick-add button, essential, semester one-off)
EXPENSE_CATEGORIES = [
    ("Canteen", True, True, False),
    ("Snacks", True, False, False),
    ("Travel", True, True, False),
    ("Recharge", True, True, False),
    ("Stationery", True, True, False),
    ("Subscriptions", True, False, False),
    ("Outings", True, False, False),
    ("Other", True, False, False),
    ("Books", False, True, True),
    ("Fees", False, True, True),
    ("Travel home", False, True, True),
    ("Fests", False, False, True),
]

INCOME_CATEGORIES = ["Pocket money", "Stipend", "Part-time work", "Freelance", "Gifts", "Other income"]

# Inflow source -> income category name
SOURCE_CATEGORY = {
    m.InflowSource.POCKET_MONEY: "Pocket money",
    m.InflowSource.STIPEND: "Stipend",
    m.InflowSource.PART_TIME: "Part-time work",
    m.InflowSource.FREELANCE: "Freelance",
    m.InflowSource.GIFT: "Gifts",
    m.InflowSource.REFUND: "Other income",
    m.InflowSource.OTHER: "Other income",
}

RULES = [
    (r"swiggy|zomato", m.RuleMatchType.REGEX, "Snacks"),
    (r"uber|ola|rapido|irctc|redbus|metro", m.RuleMatchType.REGEX, "Travel"),
    (r"jio|airtel|vodafone|\bvi\b|bsnl", m.RuleMatchType.REGEX, "Recharge"),
    (r"netflix|spotify|prime|hotstar|youtube", m.RuleMatchType.REGEX, "Subscriptions"),
    ("canteen", m.RuleMatchType.CONTAINS, "Canteen"),
]


def is_provisioned(user) -> bool:
    return m.UserSettings.objects.filter(user=user).exists()


@transaction.atomic
def provision_user(user, **settings_overrides) -> m.UserSettings:
    """Idempotent: does nothing if the user already has settings."""
    existing = m.UserSettings.objects.filter(user=user).first()
    if existing:
        return existing
    settings = m.UserSettings.objects.create(user=user, **settings_overrides)

    for order, (name, role) in enumerate(ASSET_ACCOUNTS):
        m.Account.objects.create(user=user, name=name, kind=m.AccountKind.ASSET, role=role, sort_order=order)
    m.Account.objects.create(
        user=user, name="Opening balances", kind=m.AccountKind.EQUITY, role=m.AccountRole.OPENING, is_system=True
    )

    categories = {}
    for order, (name, quick, essential, one_off) in enumerate(EXPENSE_CATEGORIES):
        account = m.Account.objects.create(
            user=user, name=f"Spending: {name}", kind=m.AccountKind.EXPENSE,
            role=m.AccountRole.EXPENSE, is_system=True, sort_order=order,
        )
        categories[name] = m.Category.objects.create(
            user=user, name=name, kind=m.CategoryKind.EXPENSE, account=account,
            is_quick_add=quick, is_essential=essential, is_semester_one_off=one_off, sort_order=order,
        )
    for order, name in enumerate(INCOME_CATEGORIES):
        account = m.Account.objects.create(
            user=user, name=f"Income: {name}", kind=m.AccountKind.INCOME,
            role=m.AccountRole.INCOME, is_system=True, sort_order=order,
        )
        m.Category.objects.create(
            user=user, name=name, kind=m.CategoryKind.INCOME, account=account, is_quick_add=False, sort_order=order
        )

    for priority, (pattern, match_type, category) in enumerate(RULES, start=1):
        m.Rule.objects.create(
            user=user, pattern=pattern, match_type=match_type, category=categories[category], priority=priority * 10
        )
    return settings
