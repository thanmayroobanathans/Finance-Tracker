from decimal import Decimal

from django import template

from core.money import fmt_inr, round_to

register = template.Library()


@register.filter
def inr(value):
    """₹1,23,456.78 (half-up)."""
    if value is None or value == "":
        return "—"
    return fmt_inr(value)


@register.filter
def inr_abs(value):
    if value is None:
        return "—"
    return fmt_inr(abs(Decimal(value)))


@register.filter
def pct(fraction, places=1):
    """0.2 -> 20.0%"""
    if fraction is None:
        return "—"
    return f"{round_to(Decimal(fraction) * 100, int(places))}%"


@register.filter
def dp(value, places=2):
    if value is None:
        return "—"
    return str(round_to(Decimal(value), int(places)))


@register.filter
def progress(part, whole):
    """Percentage 0..100 for a progress bar."""
    try:
        if not whole or Decimal(whole) <= 0:
            return 0
        return max(0, min(100, int(Decimal(part) / Decimal(whole) * 100)))
    except Exception:
        return 0
