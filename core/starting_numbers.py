"""The user's starting numbers (spec section 3). Used by the seed script and the tests."""
from dataclasses import dataclass
from decimal import Decimal


@dataclass(frozen=True)
class StartingNumbers:
    monthly_income: Decimal = Decimal("1500.00")
    monthly_spending: Decimal = Decimal("1200.00")
    savings_today: Decimal = Decimal("500.00")
    daily_habit: Decimal = Decimal("10.00")
    expected_return: Decimal = Decimal("0.10")  # 10.0000% a year, effective
    inflation: Decimal = Decimal("0.06")  # 6.0000% a year
    horizon_years: int = 10
    reserve_months: int = 3


STARTING = StartingNumbers()

# Values the spec says the code must reproduce (money to 2 dp, rates to 10 dp, others to 4 dp).
EXPECTED = {
    "monthly_surplus": Decimal("300.00"),
    "savings_rate_pct": Decimal("20.0000"),
    "monthly_rate": Decimal("0.0079741404"),
    "fv_10y": Decimal("61256.03"),
    "fv_10y_real": Decimal("34205.05"),
    "reserve_months_covered": Decimal("0.4167"),
    "reserve_target": Decimal("3600.00"),
    "doubling_years": Decimal("7.2725"),
    "habit_monthly": Decimal("304.17"),
    "habit_fv_10y": Decimal("60791.92"),
}
