from django.conf import settings
from django.contrib.auth import login
from django.contrib.auth.models import User
from django.db import transaction
from django.http import Http404
from django.shortcuts import redirect, render
from django.views.decorators.cache import never_cache
from django.views.decorators.debug import sensitive_post_parameters
from django.views.decorators.http import require_http_methods
from django.views.decorators.csrf import csrf_protect

from .forms import SetupForm


def index(request):
    setup_required = settings.LOCAL_SETUP and not User.objects.exists()
    response = redirect("setup" if setup_required else "admin:routing_rule_changelist")
    if settings.LOCAL_SETUP:
        response["X-CRM-Local"] = "1"
    return response


@never_cache
@sensitive_post_parameters("password1", "password2")
@csrf_protect
@require_http_methods(["GET", "POST"])
def setup(request):
    if not settings.LOCAL_SETUP or request.META.get("REMOTE_ADDR") not in ("127.0.0.1", "::1"):
        raise Http404
    if User.objects.exists():
        return redirect("index")
    form = SetupForm(request.POST or None, initial={"username": "admin"})
    if request.method == "POST" and form.is_valid():
        with transaction.atomic():
            if User.objects.exists():
                return redirect("index")
            user = form.save(commit=False)
            user.is_staff = user.is_superuser = True
            user.save()
        login(request, user)
        return redirect("index")
    return render(request, "setup.html", {"form": form})
