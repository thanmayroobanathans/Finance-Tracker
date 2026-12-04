def pfms(request):
    theme = "system"
    user = getattr(request, "user", None)
    if user is not None and user.is_authenticated:
        settings = getattr(user, "pfms_settings", None) if hasattr(user, "pfms_settings") else None
        if settings:
            theme = settings.theme
    return {"theme": theme}
