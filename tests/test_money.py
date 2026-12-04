from decimal import Decimal

import pytest

from core.money import D, fmt_inr, fmt_pct, from_paise, money_context, round_money, to_paise


def test_floats_are_refused():
    with pytest.raises(TypeError):
        D(10.5)
    with pytest.raises(TypeError):
        to_paise(0.1)


def test_bool_is_refused():
    with pytest.raises(TypeError):
        D(True)


def test_strings_with_rupee_sign_and_commas():
    assert D("₹1,23,456.78") == Decimal("123456.78")
    with pytest.raises(ValueError):
        D("ten")
    with pytest.raises(ValueError):
        D("NaN")


def test_exact_decimal_arithmetic():
    assert D("0.1") + D("0.2") == D("0.3")


@pytest.mark.parametrize(
    "value, expected",
    [
        ("0.005", "0.01"),
        ("2.675", "2.68"),  # binary float would give 2.67
        ("2.665", "2.67"),  # half-up, not banker's rounding
        ("-0.005", "-0.01"),
        ("10.004", "10.00"),
    ],
)
def test_round_half_up(value, expected):
    assert round_money(value) == Decimal(expected)


def test_paise_round_trip():
    assert to_paise("10.00") == 1000
    assert to_paise(D("0.01")) == 1
    assert to_paise(-5) == -500
    assert from_paise(1000) == Decimal("10.00")
    assert str(from_paise(1)) == "0.01"
    assert str(from_paise(-123456)) == "-1234.56"


def test_to_paise_refuses_sub_paisa():
    with pytest.raises(ValueError):
        to_paise("10.005")
    assert to_paise(round_money("10.005")) == 1001


def test_from_paise_needs_int():
    with pytest.raises(TypeError):
        from_paise(Decimal("10"))


@pytest.mark.parametrize(
    "value, expected",
    [
        ("0", "₹0.00"),
        ("10", "₹10.00"),
        ("1500", "₹1,500.00"),
        ("61256.0282", "₹61,256.03"),
        ("123456.78", "₹1,23,456.78"),
        ("12345678.9", "₹1,23,45,678.90"),
        ("-304.1666", "-₹304.17"),
    ],
)
def test_indian_format(value, expected):
    assert fmt_inr(value) == expected


def test_fmt_pct():
    assert fmt_pct("0.2") == "20.0000%"


def test_context_is_half_up():
    from decimal import ROUND_HALF_UP, getcontext

    with money_context():
        assert getcontext().rounding == ROUND_HALF_UP
