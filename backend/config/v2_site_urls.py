from django.urls import include, path

from dispatch.admin import site

urlpatterns = [
    path("v2/admin/", site.urls),
    path("v2/", include("dispatch.urls")),
]
