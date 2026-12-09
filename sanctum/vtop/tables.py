"""Turn a saved/rendered page or pasted text into plain tables. Standard library only.

No fixed page structure is assumed: every <table> (including nested ones) becomes a list of rows of
cell text, together with the text that appears just before it (used to find a course code for marks
tables that sit under a course heading). Scripts, styles and form values are ignored.
"""
from __future__ import annotations

import csv
import io
import re
from dataclasses import dataclass, field
from html.parser import HTMLParser

WS = re.compile(r"\s+")


@dataclass
class Table:
    rows: list[list[str]] = field(default_factory=list)
    context: str = ""          # text shortly before the table


def clean(text: str) -> str:
    return WS.sub(" ", text.replace("\xa0", " ")).strip()


class _TableParser(HTMLParser):
    SKIP = {"script", "style", "noscript", "template", "svg", "head", "select", "option", "button"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.tables: list[Table] = []
        self.stack: list[dict] = []     # open tables
        self.skip = 0
        self.recent = ""                 # rolling text outside cells, for context

    def handle_starttag(self, tag, attrs):
        if tag in self.SKIP:
            self.skip += 1
            return
        if self.skip:
            return
        if tag == "table":
            open_cells = " ".join("".join(f["cell"]) for f in self.stack if f["cell"] is not None)
            t = Table(context=clean(self.recent + " " + open_cells)[-300:])
            self.tables.append(t)
            self.stack.append({"table": t, "row": None, "cell": None, "span": 1})
        elif not self.stack:
            if tag in ("br", "p", "div", "h1", "h2", "h3", "h4", "h5", "li"):
                self.recent += " "
        elif tag == "tr":
            top = self.stack[-1]
            top["row"] = []
            top["table"].rows.append(top["row"])
        elif tag in ("td", "th"):
            top = self.stack[-1]
            if top["row"] is None:
                top["row"] = []
                top["table"].rows.append(top["row"])
            span = dict(attrs).get("colspan") or "1"
            top["span"] = int(span) if span.isdigit() and 0 < int(span) <= 30 else 1
            top["cell"] = []
        elif tag == "br" and self.stack[-1]["cell"] is not None:
            self.stack[-1]["cell"].append(" ")
        elif tag == "input":   # VTOP-style read-only inputs sometimes hold values
            a = dict(attrs)
            if a.get("type", "text") in ("text", "") and "readonly" in a and self.stack[-1]["cell"] is not None:
                self.stack[-1]["cell"].append(a.get("value") or "")

    def _close_cell(self, top):
        if top["cell"] is not None and top["row"] is not None:
            text = clean("".join(top["cell"]))
            top["row"].extend([text] * top["span"])
            # text in an outer table's cell is context for tables nested inside it
            self.recent += " " + text
        top["cell"] = None

    def handle_endtag(self, tag):
        if tag in self.SKIP:
            self.skip = max(0, self.skip - 1)
            return
        if self.skip or not self.stack:
            return
        top = self.stack[-1]
        if tag in ("td", "th"):
            self._close_cell(top)
        elif tag == "tr":
            self._close_cell(top)
            top["row"] = None
        elif tag == "table":
            self._close_cell(top)
            self.stack.pop()

    def handle_data(self, data):
        if self.skip:
            return
        if self.stack and self.stack[-1]["cell"] is not None:
            self.stack[-1]["cell"].append(data)
        else:
            self.recent = (self.recent + " " + data)[-2000:]

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)


def from_html(html: str) -> list[Table]:
    p = _TableParser()
    p.feed(html)
    p.close()
    out = []
    for t in p.tables:
        rows = [r for r in t.rows if any(c for c in r)]
        if rows:
            out.append(Table(rows=rows, context=t.context))
    return out


def from_text(text: str) -> list[Table]:
    """Text copied from a browser table is tab-separated; CSV and 2+-space columns are accepted too."""
    text = text.replace("\r\n", "\n").strip("\n")
    if not text.strip():
        return []
    lines = [l for l in text.split("\n") if l.strip()]
    if sum("\t" in l for l in lines) >= max(1, len(lines) // 2):
        rows = [[clean(c) for c in l.split("\t")] for l in lines]
    elif sum("," in l for l in lines) >= max(1, len(lines) // 2):
        rows = [[clean(c) for c in r] for r in csv.reader(io.StringIO("\n".join(lines)))]
    else:
        rows = [[clean(c) for c in re.split(r"\s{2,}", l.strip())] for l in lines]
    return [Table(rows=rows)]


def from_any(data: str) -> list[Table]:
    if re.search(r"<\s*(table|html|tr)\b", data[:200000], re.I):
        return from_html(data)
    return from_text(data)
