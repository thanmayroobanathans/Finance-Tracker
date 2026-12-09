SECTIONS = {
    "sanctuary": {"sanctuary"},
    "artha": {"home", "wealth", "budget", "learn", "quick_add", "undo_last", "money_in", "transfer", "transactions",
              "transaction_edit", "transaction_void", "accounts", "friends", "settle", "habits", "habit_stop"},
    "vidya": {"vidya", "revise", "course_add", "course_detail", "course_edit"},
    "vtop": {"vtop", "vtop_connect", "vtop_capture", "vtop_receive", "vtop_imports", "vtop_import", "vtop_settings"},
    "karma": {"tasks", "week", "focus", "focus_done"},
    "calendar": {"calendar"},
    "abhyasa": {"practices", "urges"},
    "sankalpa": {"ambitions", "ambition_add", "ambition_detail", "achievement"},
    "smriti": {"reflect"},
    "mentor": {"mentor"},
    "insight": {"insight"},
    "notifications": {"notifications"},
    "settings": {"settings", "profile_settings", "data"},
}


def _section(request):
    match = getattr(request, "resolver_match", None)
    name = match.url_name if match else None
    for key, names in SECTIONS.items():
        if name in names:
            return key, name
    return "", name


def sanctum(request):
    user = getattr(request, "user", None)
    section, url_name = _section(request)
    ctx = {"unread": 0, "reduce_motion": False, "display_name": "", "section": section, "url_name": url_name}
    if user is not None and user.is_authenticated:
        from . import models as sm
        ctx["unread"] = sm.Notification.objects.filter(user=user, read=False).count()
        prof = sm.Profile.objects.filter(user=user).first()
        if prof:
            ctx["reduce_motion"] = prof.reduce_motion
            ctx["display_name"] = prof.greeting_name
    return ctx
