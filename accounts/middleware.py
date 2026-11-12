"""
Passkey gate.

Nothing inside the ERP renders until the visitor has cleared the e-mail +
6-digit passkey screen. The gate itself, the Django admin panel and static or
media files are the only exemptions.
"""

import threading

from django.conf import settings
from django.shortcuts import redirect
from django.urls import reverse

_thread_locals = threading.local()


def get_current_request():
    """Retrieve the current thread's HTTP request."""
    return getattr(_thread_locals, "request", None)


class PasskeyGateMiddleware:
    EXEMPT_PREFIXES = ("/gate", "/admin", "/static", "/media", "/favicon.ico")

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        _thread_locals.request = request
        try:
            path = request.path_info

            if not path.startswith(self.EXEMPT_PREFIXES):
                cleared = request.session.get(settings.GATE_SESSION_KEY, False)
                if not (cleared and request.user.is_authenticated):
                    request.session.flush()
                    return redirect(f"{reverse('accounts:gate')}?next={path}")

            return self.get_response(request)
        finally:
            _thread_locals.request = None
