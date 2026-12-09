"""Grade maths. Percentages are Decimals; nothing is rounded until display."""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

HUNDRED = Decimal(100)
ZERO = Decimal(0)


@dataclass
class CourseStanding:
    graded_weight: Decimal          # weight (of 100) already marked
    earned: Decimal                 # marks earned, in points of the 100
    current_percent: Decimal | None  # earned / graded_weight
    remaining_weight: Decimal       # weight (of 100) still to come, including unlisted
    needed_percent: Decimal | None   # average needed on the rest to hit the target
    reachable: bool | None
    projected_percent: Decimal | None  # if the rest goes like the average so far
    weights_declared: Decimal


def standing(assessments, target_percent) -> CourseStanding:
    target = Decimal(target_percent)
    declared = sum((Decimal(a.weight) for a in assessments), ZERO)
    graded = [a for a in assessments if a.scored is not None]
    graded_w = sum((Decimal(a.weight) for a in graded), ZERO)
    earned = sum((Decimal(a.scored) / Decimal(a.max_marks) * Decimal(a.weight) for a in graded), ZERO)
    remaining = max(HUNDRED - graded_w, ZERO)
    current = (earned / graded_w * HUNDRED) if graded_w > 0 else None
    needed = reachable = None
    if remaining > 0:
        needed = max((target - earned) / remaining * HUNDRED, ZERO)
        reachable = needed <= HUNDRED
    elif graded_w > 0:
        reachable = earned >= target
    projected = None
    if current is not None:
        projected = earned + current / HUNDRED * remaining
    return CourseStanding(graded_w, earned, current, remaining, needed, reachable, projected, declared)


# VIT-style relative grading varies by course; this is only a rough planning band, labelled as such.
BANDS = [(90, "S"), (80, "A"), (70, "B"), (60, "C"), (50, "D"), (40, "E")]


def band(percent) -> str:
    if percent is None:
        return "—"
    for floor, letter in BANDS:
        if percent >= floor:
            return letter
    return "F"


def gpa_estimate(rows) -> Decimal | None:
    """rows: iterable of (credits, percent|None). Planning estimate on a 10-point scale; real grades are relative."""
    points = {"S": 10, "A": 9, "B": 8, "C": 7, "D": 6, "E": 5, "F": 0}
    total = credits = ZERO
    for cr, pc in rows:
        if pc is None or not cr:
            continue
        total += Decimal(cr) * Decimal(points[band(pc)])
        credits += Decimal(cr)
    return total / credits if credits else None
