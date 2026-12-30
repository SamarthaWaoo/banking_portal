from functools import wraps

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.http import JsonResponse
from django.shortcuts import redirect


def customer_required(view_func):
    """Logged-in, non-staff users only. Staff are sent to the admin console."""
    @login_required
    @wraps(view_func)
    def _wrapped(request, *args, **kwargs):
        if request.user.is_bank_staff:
            messages.info(request, "That page is for customers. You are signed in as bank staff.")
            return redirect('admin_dashboard:dashboard')
        return view_func(request, *args, **kwargs)
    return _wrapped


def json_customer_required(view_func):
    """Like customer_required but answers AJAX callers with JSON 401/403, not a redirect."""
    @wraps(view_func)
    def _wrapped(request, *args, **kwargs):
        if not request.user.is_authenticated:
            return JsonResponse({'error': 'authentication required'}, status=401)
        if request.user.is_bank_staff:
            return JsonResponse({'error': 'customers only'}, status=403)
        return view_func(request, *args, **kwargs)
    return _wrapped


def staff_required(view_func):
    """Active bank staff (is_staff or is_admin) only."""
    @wraps(view_func)
    def _wrapped(request, *args, **kwargs):
        user = request.user
        if not user.is_authenticated:
            return redirect(f"{_admin_login_url()}?next={request.path}")
        if not (user.is_active and user.is_bank_staff):
            messages.error(request, "You do not have permission to access the admin console.")
            return redirect('upi:dashboard')
        return view_func(request, *args, **kwargs)
    return _wrapped


def _admin_login_url():
    from django.urls import reverse
    return reverse('accounts:admin_login')
