from django.urls import path

from . import downloads, views

app_name = "dispatch"
urlpatterns = [
    path("", views.board, name="board"),
    path("groups/add/", views.edit, name="add"),
    path("groups/<slug:key>/edit/", views.edit, name="edit"),
    path("groups/<slug:key>/archive/", views.toggle, {"archive": True}, name="archive"),
    path("groups/<slug:key>/restore/", views.toggle, {"archive": False}, name="restore"),
    path("history/<int:pk>/rollback/", views.rollback, name="rollback"),
    path("clients/", views.clients, name="clients"),
    path("clients/new/", views.new_device, name="new_device"),
    path("clients/<int:pk>/preview/", views.preview, name="preview"),
    path("clients/<int:pk>/issue/", views.issue, name="issue"),
    path("manifest.json", downloads.manifest, name="manifest"),
    path("rules/<slug:key>.yaml", downloads.rules, name="rules"),
]
