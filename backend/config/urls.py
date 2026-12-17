from django.contrib import admin
from django.urls import include, path
from rest_framework.routers import SimpleRouter

from routing import api, downloads, pages

router = SimpleRouter()
router.register("rules", api.RuleViewSet)
router.register("policies", api.PolicyViewSet)
router.register("versions", api.ReleaseViewSet)

urlpatterns = [
    path("", pages.index, name="index"),
    path("setup/", pages.setup, name="setup"),
    path("admin/", admin.site.urls),
    path("api/", include(router.urls)),
    path("rules/<slug:key>.yaml", downloads.ruleset, name="ruleset"),
]
