from django import template
from django.utils.safestring import mark_safe

register = template.Library()


@register.filter
def pct0(value):
    try:
        return f"{float(value):.0f}%"
    except (TypeError, ValueError):
        return "—"


@register.filter
def num1(value):
    try:
        return f"{float(value):.1f}"
    except (TypeError, ValueError):
        return "—"


@register.filter
def split_lines(value):
    return [l for l in str(value).split("\n")]


@register.simple_tag
def motif(name, cls=""):
    """Inline SVG motifs. Drawn with currentColor and gradients, so they follow the theme."""
    return mark_safe(MOTIFS[name].replace("{cls}", cls))


@register.simple_tag
def icon(name, size=20):
    d = ICONS.get(name, ICONS["dot"])
    return mark_safe(f'<svg class="ic" width="{size}" height="{size}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">{d}</svg>')


@register.filter
def dow(i):
    try:
        return ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"][int(i)]
    except (TypeError, ValueError, IndexError):
        return ""


@register.filter
def getitem(d, k):
    try:
        return d.get(k)
    except AttributeError:
        return None


ICONS = {
    "sanctuary": '<path d="M3 20h18M5 20v-8a7 7 0 0 1 14 0v8M12 5V3"/><path d="M9 20v-5a3 3 0 0 1 6 0v5"/>',
    "artha": '<circle cx="12" cy="12" r="9"/><path d="M9 9.5h5a2 2 0 0 1 0 4H9m1 0 4 4M8 9.5h8"/>',
    "vidya": '<path d="M4 5a2 2 0 0 1 2-2h13v16H6a2 2 0 0 0-2 2V5Z"/><path d="M8 7h7M8 11h5"/>',
    "karma": '<path d="M4 12.5 9 17.5 20 6.5"/>',
    "abhyasa": '<path d="M12 3c3 4 5 6 5 10a5 5 0 0 1-10 0c0-2 1-3 2-4 .3 1.2 1 2 2 2 0-3 0-5 1-8Z"/>',
    "sankalpa": '<path d="M12 3 3 8l9 5 9-5-9-5Z"/><path d="m3 13 9 5 9-5M3 17.5 12 22l9-4.5"/>',
    "smriti": '<path d="M5 4h11a3 3 0 0 1 3 3v13H8a3 3 0 0 1-3-3V4Z"/><path d="M9 9h6M9 13h4"/>',
    "mentor": '<path d="M12 3c-4.5 0-8 3.2-8 7.2 0 2.2 1.1 4.2 2.8 5.5V20l3.6-2c.5.1 1 .2 1.6.2 4.5 0 8-3.200 8-7.200S16.500 3 12 3Z"/>',
    "calendar": '<rect x="3.5" y="5" width="17" height="15.5" rx="2.5"/><path d="M3.5 10h17M8 3v4M16 3v4"/>',
    "insight": '<path d="M4 20V10M10 20V4M16 20v-7M22 20H2"/>',
    "bell": '<path d="M6 17V11a6 6 0 1 1 12 0v6l1.5 2h-15L6 17Z"/><path d="M10 21h4"/>',
    "settings": '<circle cx="12" cy="12" r="3"/><path d="M12 2.5v3M12 18.5v3M2.5 12h3M18.5 12h3M5.3 5.3l2.1 2.1M16.6 16.6l2.1 2.1M18.7 5.3l-2.1 2.1M7.4 16.6l-2.1 2.1"/>',
    "more": '<circle cx="5" cy="12" r="1.5"/><circle cx="12" cy="12" r="1.5"/><circle cx="19" cy="12" r="1.5"/>',
    "plus": '<path d="M12 5v14M5 12h14"/>',
    "sun": '<circle cx="12" cy="12" r="4"/><path d="M12 2v2M12 20v2M2 12h2M20 12h2M5 5l1.5 1.5M17.5 17.5 19 19M19 5l-1.5 1.5M6.5 17.5 5 19"/>',
    "moon": '<path d="M20 14.5A8 8 0 0 1 9.500 4 8 8 0 1 0 20 14.500Z"/>',
    "focus": '<circle cx="12" cy="12" r="9"/><circle cx="12" cy="12" r="4"/><path d="M12 3v2M12 19v2"/>',
    "dot": '<circle cx="12" cy="12" r="2"/>',
}

# Peacock feather: a stem with barbs and a layered "eye". Flute: a diagonal bar with finger holes.
# Mandala: concentric rings of petals. Palace: a skyline of domes and arches.
MOTIFS = {
    "feather": """<svg class="motif feather {cls}" viewBox="0 0 120 260" aria-hidden="true" fill="none">
<defs><radialGradient id="fe" cx="50%" cy="50%" r="50%"><stop offset="0" stop-color="var(--gold)"/><stop offset=".35" stop-color="var(--peacock)"/><stop offset=".7" stop-color="var(--indigo-2)"/><stop offset="1" stop-color="transparent"/></radialGradient></defs>
<path d="M60 258C58 200 60 120 60 40" stroke="var(--gold)" stroke-width="1.4" opacity=".8"/>
<g stroke="var(--peacock)" stroke-width=".7" opacity=".55">
<path d="M60 220C40 205 24 190 14 168M60 205C42 190 28 172 20 150M60 190C44 174 32 156 26 134M60 175C46 158 36 140 32 118"/>
<path d="M60 220C80 205 96 190 106 168M60 205C78 190 92 172 100 150M60 190C76 174 88 156 94 134M60 175C74 158 84 140 88 118"/>
</g>
<ellipse cx="60" cy="86" rx="40" ry="62" fill="url(#fe)" opacity=".55"/>
<ellipse cx="60" cy="86" rx="40" ry="62" stroke="var(--gold)" stroke-width=".9" opacity=".7"/>
<ellipse cx="60" cy="86" rx="25" ry="40" stroke="var(--peacock)" stroke-width="1" opacity=".9"/>
<ellipse cx="60" cy="86" rx="13" ry="22" fill="var(--indigo-1)" stroke="var(--gold)" stroke-width="1"/>
<ellipse cx="60" cy="86" rx="5" ry="9" fill="var(--gold)" opacity=".85"/>
</svg>""",
    "flute": """<svg class="motif flute {cls}" viewBox="0 0 300 24" aria-hidden="true" fill="none"><rect x="2" y="8" width="296" height="8" rx="4" stroke="var(--gold)" stroke-width="1" opacity=".75"/><g fill="var(--gold)" opacity=".7"><circle cx="150" cy="12" r="1.8"/><circle cx="175" cy="12" r="1.8"/><circle cx="200" cy="12" r="1.8"/><circle cx="225" cy="12" r="1.8"/><circle cx="250" cy="12" r="1.8"/><circle cx="125" cy="12" r="1.2"/></g><path d="M36 8v8M70 8v8" stroke="var(--peacock)" stroke-width="1.4" opacity=".8"/></svg>""",
    "mandala": """<svg class="motif mandala {cls}" viewBox="-100 -100 200 200" aria-hidden="true" fill="none" stroke="var(--gold)" stroke-width=".6">
<circle r="96" opacity=".35"/><circle r="70" opacity=".5"/><circle r="44" opacity=".6"/><circle r="18" opacity=".8"/>
<g opacity=".55"><g id="pt"><path d="M0-96C10-76 10-60 0-44C-10-60-10-76 0-96Z"/></g>
<use href="#pt" transform="rotate(30)"/><use href="#pt" transform="rotate(60)"/><use href="#pt" transform="rotate(90)"/><use href="#pt" transform="rotate(120)"/><use href="#pt" transform="rotate(150)"/><use href="#pt" transform="rotate(180)"/><use href="#pt" transform="rotate(210)"/><use href="#pt" transform="rotate(240)"/><use href="#pt" transform="rotate(270)"/><use href="#pt" transform="rotate(300)"/><use href="#pt" transform="rotate(330)"/></g>
<g stroke="var(--peacock)" opacity=".5"><path d="M0-70L61-35 61 35 0 70-61 35-61-35Z"/><path d="M0-44 38-22 38 22 0 44-38 22-38-22Z"/></g></svg>""",
    "palace": """<svg class="motif palace {cls}" viewBox="0 0 800 120" preserveAspectRatio="xMidYMax slice" aria-hidden="true">
<g fill="currentColor"><path d="M0 120V92h40V78h14V64a8 8 0 0 1 16 0v14h14v14h30V70c0-12 12-22 24-34 12 12 24 22 24 34v22h30V84h20V70h12c0-10 6-14 12-22 6 8 12 12 12 22h12v14h18V58l8-12v-8h4v8l8 12v26h20V92h26V76c0-10 10-18 18-28 8 10 18 18 18 28v16h24V84h18V70h16V60c0-9 8-14 14-22 6 8 14 13 14 22v10h16v14h22V92h28V74c0-14 12-24 24-38 12 14 24 24 24 38v18h30V80h20V66h14V54a9 9 0 0 1 18 0v12h14v14h22v12h40v14h26V84h16V70h18V56c0-8 8-14 14-22 6 8 14 14 14 22v14h18v14h20v22H0Z"/></g></svg>""",
    "knot": """<svg class="motif knot {cls}" viewBox="0 0 24 24" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="1.2"><path d="M12 2C9 7 9 11 12 14c3-3 3-7 0-12ZM12 22c3-5 3-9 0-12-3 3-3 7 0 12ZM2 12c5-3 9-3 12 0-3 3-7 3-12 0ZM22 12c-5 3-9 3-12 0 3-3 7-3 12 0Z"/></svg>""",
}


@register.filter
def ago(value):
    """'just now' under a minute, otherwise '3 hours ago' (one unit, like Django's timesince)."""
    from django.utils import timezone
    from django.utils.timesince import timesince
    if not value:
        return ""
    if (timezone.now() - value).total_seconds() < 60:
        return "just now"
    return f"{timesince(value, depth=1)} ago"
