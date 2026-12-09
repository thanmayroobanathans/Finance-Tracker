"""Spaced revision schedule (Abhyasa applied to coursework)."""
from __future__ import annotations

import datetime as dt

LADDER = [1, 3, 7, 14, 30, 60]


def next_step(topic, recalled: bool, today: dt.date) -> tuple[int, int, dt.date]:
    """Return (interval_days, confidence, next_review_on) after a recall attempt."""
    if recalled:
        idx = 0
        for i, days in enumerate(LADDER):
            if topic.interval_days >= days:
                idx = min(i + 1, len(LADDER) - 1)
        if topic.interval_days == 0:
            idx = 0
        interval = LADDER[idx]
        confidence = min(5, topic.confidence + 1)
    else:
        interval = LADDER[0]
        confidence = max(1, topic.confidence - 1)
    return interval, confidence, today + dt.timedelta(days=interval)
