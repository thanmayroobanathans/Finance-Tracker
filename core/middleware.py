from django.conf import settings
from django.http import HttpResponse

MESSAGE = (
    "PFMS is deployed but not configured yet.\n\n"
    "Add an environment variable named PFMS_SECRET_KEY (a long random value, marked Sensitive)\n"
    "in Vercel > Project > Settings > Environment Variables, then redeploy.\n"
)


class RequireSecretKey:
    """Refuse every request while the deployment has no real secret key."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if getattr(settings, "SECRET_KEY_MISSING", False):
            return HttpResponse(MESSAGE, status=503, content_type="text/plain; charset=utf-8")
        return self.get_response(request)
