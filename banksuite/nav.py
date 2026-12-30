from django.shortcuts import redirect
from django.utils.http import url_has_allowed_host_and_scheme


def back(request, fallback='admin_dashboard:dashboard'):
    """Return to the page the action came from (same site only)."""
    ref = request.META.get('HTTP_REFERER', '')
    if url_has_allowed_host_and_scheme(ref, {request.get_host()}, request.is_secure()):
        return redirect(ref)
    return redirect(fallback)
