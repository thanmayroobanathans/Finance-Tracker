"""Recognise what a table is from its header words, and turn its rows into validated records.

Nothing depends on page URLs, element ids or CSS classes. A table is recognised when its header row
names enough of a category's fields. Only the mapped fields are kept; every other column (registration
numbers, seat numbers, personal details) is dropped here and never stored.
"""
from __future__ import annotations

import datetime as dt
import re
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation

from .tables import Table, clean

CODE_RE = re.compile(r"\b([A-Z]{3,4}\s?\d{3,4}[A-Z]?)\b")
TIME_RE = re.compile(r"(\d{1,2})[:.](\d{2})\s*([AaPp][Mm])?")
DAYS = {"MON": 0, "TUE": 1, "WED": 2, "THU": 3, "FRI": 4, "SAT": 5, "SUN": 6}

# category -> field -> aliases (lower-case). Exact header matches win over prefix matches.
FIELDS: dict[str, dict[str, list[str]]] = {
    "attendance": {
        "code": ["course code", "code", "course"],
        "title": ["course title", "course name", "title", "subject"],
        "component": ["course type", "type", "component"],
        "attended": ["attended classes", "attended", "classes attended", "present"],
        "total": ["total classes", "total", "classes conducted", "conducted", "total hours"],
        "percent": ["attendance percentage", "attendance %", "percentage", "attendance", "%"],
    },
    "marks": {
        "code": ["course code", "code"],
        "title": ["mark title", "assessment title", "title", "component", "assessment"],
        "max": ["max. mark", "max mark", "max marks", "maximum marks", "max"],
        "weight": ["weightage %", "weightage", "weight %", "weight"],
        "scored": ["scored mark", "scored marks", "marks scored", "marks obtained", "scored", "obtained"],
    },
    "exams": {
        "code": ["course code", "code"],
        "title": ["course title", "title", "course name"],
        "exam": ["exam type", "exam", "assessment"],
        "date": ["exam date", "date"],
        "session": ["exam time", "exam session", "session", "time", "timing"],
        "venue": ["venue", "exam venue", "hall"],
    },
    "assignments": {
        "code": ["course code", "code"],
        "title": ["assignment title", "assignment", "title", "da title", "description"],
        "due": ["due date", "last date", "deadline", "submission date", "date"],
    },
    "courses": {
        "code": ["course code", "code"],
        "title": ["course title", "course name", "title"],
        "component": ["course type", "type", "component"],
        "credits": ["credits", "credit", "c"],
        "slot": ["slot", "slots"],
        "venue": ["venue", "room"],
        "faculty": ["faculty name", "faculty details", "faculty", "faculty name & school"],
    },
    "grades": {
        "code": ["course code", "code"],
        "title": ["course title", "course name", "title"],
        "credits": ["credits", "credit", "c"],
        "grade": ["grade", "grade obtained", "final grade"],
        "term": ["exam month", "exam held", "semester", "term"],
    },
    "calendar": {
        "date": ["date", "day / date"],
        "title": ["event", "events", "description", "details", "occasion", "holiday", "remarks"],
    },
    "announcements": {
        "title": ["title", "subject", "announcement", "heading"],
        "date": ["date", "posted on", "published"],
        "body": ["description", "content", "message", "details"],
    },
}
REQUIRED = {
    "attendance": {"code", "attended", "total"},
    "marks": {"title", "max", "scored"},
    "exams": {"code", "date"},
    "assignments": {"title", "due"},
    "courses": {"code", "title"},
    "grades": {"code", "grade"},
    "calendar": {"date", "title"},
    "announcements": {"title", "body"},
}
# fields that, if present, tilt recognition towards one category over another
SIGNATURE = {
    "attendance": {"attended", "percent"}, "marks": {"max", "scored", "weight"}, "exams": {"exam", "session", "venue"},
    "assignments": {"due"}, "courses": {"slot", "faculty", "credits"}, "grades": {"grade", "term"},
    "calendar": set(), "announcements": {"body"},
}
CATEGORIES = list(FIELDS) + ["timetable"]
LABELS = {
    "courses": "Course registrations", "timetable": "Timetable", "attendance": "Attendance", "marks": "Internal marks",
    "exams": "Exam schedule", "assignments": "Assignment deadlines", "calendar": "Academic calendar",
    "grades": "Results and grades", "announcements": "Announcements",
}


def norm(h: str) -> str:
    return clean(h).lower().rstrip(":").replace("  ", " ")


def map_header(row: list[str], category: str) -> dict[str, int]:
    heads = [norm(c) for c in row]
    mapping: dict[str, int] = {}
    used: set[int] = set()
    fields = FIELDS[category]
    for exact in (True, False):
        for f, aliases in fields.items():
            if f in mapping:
                continue
            for alias in aliases:
                hit = None
                for i, h in enumerate(heads):
                    if i in used or not h:
                        continue
                    if (h == alias) if exact else (len(alias) >= 4 and (h.startswith(alias) or alias in h)):
                        hit = i
                        break
                if hit is not None:
                    mapping[f] = hit
                    used.add(hit)
                    break
    return mapping


@dataclass
class Recognised:
    category: str
    header_row: int
    mapping: dict[str, int]
    score: float


def recognise(table: Table, only: str | None = None) -> Recognised | None:
    if only == "timetable" or (only is None and is_timetable_grid(table)):
        return Recognised("timetable", -1, {}, 99) if is_timetable_grid(table) else None
    best = None
    for hi, row in enumerate(table.rows[:8]):
        if sum(1 for c in row if c) < 2:
            continue
        for cat in ([only] if only else FIELDS):
            m = map_header(row, cat)
            if not REQUIRED[cat] <= set(m):
                continue
            score = len(m) + 2 * len(SIGNATURE[cat] & set(m)) - 0.01 * hi
            if best is None or score > best.score:
                best = Recognised(cat, hi, m, score)
    return best


# --------------------------------------------------------------------------- values
DATE_FORMATS = ["%d-%b-%Y", "%d-%m-%Y", "%Y-%m-%d", "%d/%m/%Y", "%d %b %Y", "%d-%B-%Y", "%d %B %Y", "%d.%m.%Y", "%d-%b-%y", "%b %d, %Y"]


def parse_date(s: str) -> dt.date | None:
    s = clean(s).split(" (")[0].strip().title()
    m = re.search(r"\d{1,2}[-/ .][A-Za-z]{3,9}[-/ .]\d{2,4}|\d{4}-\d{2}-\d{2}|\d{1,2}[-/.]\d{1,2}[-/.]\d{4}|[A-Za-z]{3} \d{1,2}, \d{4}", s)
    if not m:
        return None
    token = m.group(0)
    for f in DATE_FORMATS:
        try:
            return dt.datetime.strptime(token, f).date()
        except ValueError:
            continue
    return None


def parse_num(s: str) -> Decimal | None:
    m = re.search(r"-?\d+(?:\.\d+)?", (s or "").replace(",", ""))
    if not m:
        return None
    try:
        return Decimal(m.group(0))
    except InvalidOperation:
        return None


def parse_time(s: str) -> str | None:
    m = TIME_RE.search(s or "")
    if not m:
        return None
    h, mi, ap = int(m.group(1)), int(m.group(2)), (m.group(3) or "").lower()
    if ap == "pm" and h < 12:
        h += 12
    if ap == "am" and h == 12:
        h = 0
    if h > 23 or mi > 59:
        return None
    return f"{h:02d}:{mi:02d}"


def find_code(s: str) -> str | None:
    m = CODE_RE.search((s or "").upper())
    return m.group(1).replace(" ", "") if m else None


# --------------------------------------------------------------------------- rows
@dataclass
class Extracted:
    category: str
    rows: list[dict] = field(default_factory=list)
    rejected: list[str] = field(default_factory=list)


def _cell(row, mapping, f):
    i = mapping.get(f)
    return row[i] if i is not None and i < len(row) else ""


EXAM_WORDS = re.compile(r"^(cat\s*-?\s*[12i]+|fat|mid\s*term|final|quiz|lab\s*(fat|exam)?|term end)", re.I)


def extract_rows(table: Table, rec: Recognised, today: dt.date, context_code: str | None = None) -> Extracted:
    if rec.category == "timetable":
        return extract_timetable(table)
    out = Extracted(rec.category)
    cat, m = rec.category, rec.mapping
    group = None   # e.g. exam type given as a section row
    for raw in table.rows[rec.header_row + 1:]:
        filled = [c for c in raw if c]
        distinct = set(filled)          # a colspan section row repeats one value across cells
        if len(distinct) == 1 and cat == "exams" and EXAM_WORDS.match(filled[0]):
            group = filled[0].upper().replace(" ", "")
            continue
        if len(distinct) < 2:
            continue
        if [norm(c) for c in raw] == [norm(c) for c in table.rows[rec.header_row]]:
            continue  # repeated header
        g = lambda f: _cell(raw, m, f)
        try:
            row = _row(cat, g, today, context_code, group)
        except ValueError as exc:
            out.rejected.append(f"{' | '.join(filled)[:80]}: {exc}")
            continue
        if row:
            out.rows.append(row)
    return out


def _require(cond, why):
    if not cond:
        raise ValueError(why)


def _sane_date(d, today, why):
    _require(d is not None, f"no readable {why}")
    _require(abs((d - today).days) <= 800, f"{why} {d} is too far from today")
    return d.isoformat()


def _row(cat, g, today, context_code, group):
    if cat == "attendance":
        code = find_code(g("code")) or find_code(g("title"))
        _require(code, "no course code")
        att, tot, pct = parse_num(g("attended")), parse_num(g("total")), parse_num(g("percent"))
        _require(att is not None and tot is not None, "attended/total missing")
        _require(0 <= att <= tot and tot <= 1000, f"attended {att} of {tot} is impossible")
        _require(pct is None or 0 <= pct <= 100, "percentage outside 0-100")
        return {"code": code, "title": clean(re.sub(CODE_RE, "", g("title")) or g("title")).strip(" -")[:100], "component": clean(g("component")).upper()[:12],
                "attended": int(att), "total": int(tot), "percent": None if pct is None else str(pct)}
    if cat == "marks":
        code = find_code(g("code")) or context_code
        _require(code, "no course code (choose the course when importing)")
        mx, sc, w = parse_num(g("max")), parse_num(g("scored")), parse_num(g("weight"))
        _require(mx is not None and mx > 0, "maximum mark missing")
        _require(sc is None or 0 <= sc <= mx, f"scored {sc} exceeds maximum {mx}")
        _require(w is None or 0 <= w <= 100, "weightage outside 0-100")
        title = clean(g("title"))[:80]
        _require(title, "no title")
        return {"code": code, "title": title, "max": str(mx), "scored": None if sc is None else str(sc), "weight": None if w is None else str(w)}
    if cat == "exams":
        code = find_code(g("code"))
        _require(code, "no course code")
        exam = clean(g("exam")) or group or "Exam"
        d = _sane_date(parse_date(g("date")), today, "exam date")
        return {"code": code, "title": clean(g("title"))[:100], "exam": exam.upper()[:30], "date": d,
                "session": clean(g("session"))[:40], "venue": clean(g("venue"))[:40]}
    if cat == "assignments":
        code = find_code(g("code")) or context_code
        title = clean(g("title"))[:80]
        _require(title, "no title")
        d = _sane_date(parse_date(g("due")), today, "due date")
        return {"code": code, "title": title, "due": d}
    if cat == "courses":
        code = find_code(g("code"))
        _require(code, "no course code")
        cr = parse_num(g("credits"))
        _require(cr is None or 0 <= cr <= 30, "credits look wrong")
        return {"code": code, "title": clean(g("title"))[:100], "component": clean(g("component")).upper()[:12],
                "credits": None if cr is None else str(cr), "slot": clean(g("slot"))[:20], "venue": clean(g("venue"))[:40],
                "faculty": clean(g("faculty")).split(" - ")[0][:80]}
    if cat == "grades":
        code = find_code(g("code"))
        grade = clean(g("grade")).upper()
        _require(code and re.fullmatch(r"[SABCDEFNPWU]{1,2}|AA|RA", grade or "-"), "no course code or grade")
        cr = parse_num(g("credits"))
        return {"code": code, "title": clean(g("title"))[:120], "credits": str(cr or 0), "grade": grade[:3], "term": clean(g("term"))[:40]}
    if cat == "calendar":
        d = _sane_date(parse_date(g("date")), today, "date")
        title = clean(g("title"))[:100]
        _require(title, "no event text")
        return {"date": d, "title": title}
    if cat == "announcements":
        title = clean(g("title"))[:200]
        _require(title, "no title")
        d = parse_date(g("date"))
        return {"title": title, "date": d.isoformat() if d else None, "body": clean(g("body"))[:2000]}
    return None


# --------------------------------------------------------------------------- timetable grid
LABEL_TOKENS = re.compile(r"^(mon|tue|wed|thu|fri|sat|sun)\w*$|^(theory|lab|start|end|day|hours?|time)$", re.I)


def _day(cell: str):
    c = cell.strip()[:3].upper()
    return DAYS.get(c) if re.match(r"^[A-Za-z]{3}", cell.strip()) else None


def is_timetable_grid(table: Table) -> bool:
    day_rows = sum(1 for r in table.rows if r and (_day(r[0]) is not None) and len(r) >= 4)
    times = sum(1 for r in table.rows for c in r if TIME_RE.search(c))
    codes = sum(1 for r in table.rows for c in r if CODE_RE.search(c.upper()))
    return day_rows >= 3 and times >= 3 and codes >= 1


def _strip_labels(row):
    i = 0
    while i < len(row) and (not row[i] or LABEL_TOKENS.match(row[i].strip())):
        i += 1
    return row[:i], row[i:]


def extract_timetable(table: Table) -> Extracted:
    out = Extracted("timetable")
    headers = {}   # label ("theory"/"lab"/"") -> list of start times
    for r in table.rows:
        if _day(r[0]) is not None if r else False:
            continue
        labels, cells = _strip_labels(r)
        times = [parse_time(c) for c in cells]
        if sum(1 for t in times if t) >= 3:
            key = next((l.lower() for l in labels if l.lower() in ("theory", "lab")), "")
            if key in headers and any(l.lower() == "end" for l in labels):
                continue   # keep start times
            headers.setdefault(key, times)
    if not headers:
        out.rejected.append("No time header row found in the timetable grid.")
        return out
    seen = set()
    day = None
    for r in table.rows:
        if not r:
            continue
        if _day(r[0]) is not None:
            day = _day(r[0])
        elif not (r[0].strip().lower() in ("theory", "lab") and day is not None):
            continue
        labels, cells = _strip_labels(r)
        kind = next((l.lower() for l in labels if l.lower() in ("theory", "lab")), "")
        times = headers.get(kind) or headers.get("") or next(iter(headers.values()))
        for i, c in enumerate(cells):
            code = find_code(c)
            if not code or i >= len(times):
                continue
            parts = [p.strip() for p in c.split("-")]
            venue = parts[3] if len(parts) >= 4 else ""
            comp = parts[2].upper() if len(parts) >= 3 else ""
            key = (code, day, times[i])
            if key in seen:
                continue
            seen.add(key)
            out.rows.append({"code": code, "weekday": day, "start": times[i], "venue": venue[:40], "component": comp[:12], "slot": parts[0][:10] if parts else ""})
    if not out.rows:
        out.rejected.append("The grid was recognised but no course codes lined up with times.")
    return out


# --------------------------------------------------------------------------- whole documents
@dataclass
class Capture:
    found: dict[str, Extracted] = field(default_factory=dict)
    tables_seen: int = 0

    def add(self, ex: Extracted):
        if ex.category in self.found:
            self.found[ex.category].rows.extend(ex.rows)
            self.found[ex.category].rejected.extend(ex.rejected)
        else:
            self.found[ex.category] = ex


def capture(tables: list[Table], today: dt.date, only: str | None = None, course_code: str | None = None) -> Capture:
    cap = Capture(tables_seen=len(tables))
    for t in tables:
        rec = recognise(t, only)
        if not rec:
            continue
        ctx = course_code or find_code(t.context[-160:]) if rec.category in ("marks", "assignments") else None
        cap.add(extract_rows(t, rec, today, ctx))
    for ex in cap.found.values():   # duplicate rows inside one capture
        uniq, keys = [], set()
        for r in ex.rows:
            k = tuple(sorted((a, str(b)) for a, b in r.items()))
            if k not in keys:
                keys.add(k)
                uniq.append(r)
        ex.rows = uniq
    return cap
