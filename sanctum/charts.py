"""Server-rendered SVG. No chart library, no network, readable by screen readers via <title>."""
from __future__ import annotations

from django.utils.html import escape
from django.utils.safestring import mark_safe


def bars(values, labels, *, width=320, height=120, unit="") -> str:
    values = [float(v) for v in values]
    top = max(values + [1])
    n = max(len(values), 1)
    gap = 6
    bw = (width - gap * (n + 1)) / n
    parts = [f'<svg class="chart" viewBox="0 0 {width} {height + 22}" role="img" aria-label="Bar chart">']
    for i, (v, lab) in enumerate(zip(values, labels)):
        h = 0 if v <= 0 else max(3, v / top * (height - 8))
        x = gap + i * (bw + gap)
        parts.append(f'<rect class="bar-rect" x="{x:.1f}" y="{height - h:.1f}" width="{bw:.1f}" height="{h:.1f}" rx="3"><title>{escape(lab)}: {v:g}{escape(unit)}</title></rect>')
        parts.append(f'<text x="{x + bw / 2:.1f}" y="{height + 15}" text-anchor="middle" class="axis">{escape(lab)}</text>')
    parts.append("</svg>")
    return mark_safe("".join(parts))


def line(series, *, width=320, height=140, labels=None, fmt="{:,.0f}") -> str:
    """series: list of (name, [values]) drawn on a shared scale. Draws up to 3 lines."""
    allv = [float(v) for _, vs in series for v in vs] or [0]
    lo, hi = min(allv + [0]), max(allv + [1])
    span = (hi - lo) or 1
    pad = 6
    n = max((len(vs) for _, vs in series), default=1)

    def xy(i, v):
        x = pad + (width - 2 * pad) * (i / max(n - 1, 1))
        y = height - pad - (height - 2 * pad) * ((float(v) - lo) / span)
        return x, y

    parts = [f'<svg class="chart" viewBox="0 0 {width} {height + 20}" role="img" aria-label="Line chart">']
    for i, (name, vs) in enumerate(series):
        pts = " ".join(f"{xy(j, v)[0]:.1f},{xy(j, v)[1]:.1f}" for j, v in enumerate(vs))
        parts.append(f'<polyline class="ln ln{i}" points="{pts}" fill="none"><title>{escape(name)}</title></polyline>')
        if vs:
            x, y = xy(len(vs) - 1, vs[-1])
            parts.append(f'<circle class="dot dot{i}" cx="{x:.1f}" cy="{y:.1f}" r="3.5"><title>{escape(name)}: {escape(fmt.format(float(vs[-1])))}</title></circle>')
    if labels:
        parts.append(f'<text x="{pad}" y="{height + 14}" class="axis">{escape(labels[0])}</text>')
        parts.append(f'<text x="{width - pad}" y="{height + 14}" text-anchor="end" class="axis">{escape(labels[-1])}</text>')
    parts.append("</svg>")
    return mark_safe("".join(parts))


def heat(cells, *, cols=7) -> str:
    """cells: list of (label, bool). Draws a consistency grid, oldest first."""
    size, gap = 14, 4
    rows = -(-len(cells) // cols)
    w, h = cols * (size + gap), rows * (size + gap)
    parts = [f'<svg class="heat" viewBox="0 0 {w} {h}" role="img" aria-label="Last {len(cells)} days">']
    for i, (lab, on) in enumerate(cells):
        x, y = (i % cols) * (size + gap), (i // cols) * (size + gap)
        parts.append(f'<rect x="{x}" y="{y}" width="{size}" height="{size}" rx="3" class="{"on" if on else "off"}"><title>{escape(str(lab))}</title></rect>')
    parts.append("</svg>")
    return mark_safe("".join(parts))


def ring(fraction, *, size=96, label="") -> str:
    f = max(0.0, min(1.0, float(fraction)))
    r = size / 2 - 7
    c = 2 * 3.14159265 * r
    return mark_safe(
        f'<svg class="ring" viewBox="0 0 {size} {size}" role="img" aria-label="{escape(label)} {f * 100:.0f}%">'
        f'<circle class="ring-bg" cx="{size / 2}" cy="{size / 2}" r="{r}" fill="none"/>'
        f'<circle class="ring-fg" cx="{size / 2}" cy="{size / 2}" r="{r}" fill="none" stroke-dasharray="{c * f:.2f} {c:.2f}" transform="rotate(-90 {size / 2} {size / 2})"/>'
        f'<text x="50%" y="52%" text-anchor="middle" dominant-baseline="middle" class="ring-txt">{f * 100:.0f}%</text></svg>'
    )
