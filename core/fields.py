"""Model fields for money and rates."""
from __future__ import annotations

from decimal import Decimal

from django import forms
from django.core.exceptions import ValidationError
from django.db import models

from .money import D, PAISA, from_paise, to_paise


class MoneyField(models.BigIntegerField):
    """INR amount. Python side: Decimal rupees. Database side: BIGINT paise.

    The column is named ``<field>_paise`` so the unit is obvious in raw SQL.
    Floats and sub-paisa values are refused on save, never silently rounded.
    """

    description = "Amount in INR, stored as integer paise"

    def get_attname_column(self):
        attname = self.get_attname()
        return attname, self.db_column or f"{self.name}_paise"

    def from_db_value(self, value, expression, connection):
        if value is None:
            return None
        return from_paise(int(value))

    def to_python(self, value):
        if value is None or isinstance(value, Decimal):
            return value
        try:
            return D(value)
        except (TypeError, ValueError) as exc:
            raise ValidationError(str(exc), code="invalid") from exc

    def validate(self, value, model_instance):
        super().validate(value, model_instance)
        if value is not None and D(value).quantize(PAISA) != D(value):
            raise ValidationError("Amounts can have at most 2 decimal places.", code="precision")

    def get_prep_value(self, value):
        if value is None:
            return None
        return to_paise(value)

    def value_to_string(self, obj):
        value = self.value_from_object(obj)
        return None if value is None else str(value)

    def formfield(self, **kwargs):
        defaults = {"form_class": forms.DecimalField, "max_digits": 16, "decimal_places": 2}
        defaults.update(kwargs)
        return models.Field.formfield(self, **defaults)


class RateField(models.DecimalField):
    """A rate stored as a fraction to 10 decimals: 10% a year = 0.1000000000."""

    description = "Rate as a fraction, NUMERIC(14,10)"

    def __init__(self, *args, **kwargs):
        kwargs.setdefault("max_digits", 14)
        kwargs.setdefault("decimal_places", 10)
        super().__init__(*args, **kwargs)

    def deconstruct(self):
        name, path, args, kwargs = super().deconstruct()
        if kwargs.get("max_digits") == 14:
            del kwargs["max_digits"]
        if kwargs.get("decimal_places") == 10:
            del kwargs["decimal_places"]
        return name, path, args, kwargs
