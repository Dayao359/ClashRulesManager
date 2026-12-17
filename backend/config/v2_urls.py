from django.conf import settings
from django.contrib.auth.models import User
from django.shortcuts import redirect
from django.urls import include, path

from .urls import urlpatterns as legacy


def start(request):
    setup = settings.LOCAL_SETUP and not User.objects.exists()
    response = redirect("setup" if setup else "dispatch:board")
    response["X-CRM-Local"] = "1"
    return response


urlpatterns = [path("", start, name="index"), path("v2/", include("dispatch.urls")), *legacy]
