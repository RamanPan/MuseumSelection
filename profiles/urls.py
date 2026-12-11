from django.urls import path

from . import views

app_name = "profiles"

urlpatterns = [
    path("", views.detail, name="detail"),
    path("edit/", views.edit, name="edit"),
    path("favorites/", views.favorites, name="favorites"),
    path("favorites/<int:venue_id>/add/", views.add_favorite, name="add_favorite"),
    path("favorites/<int:venue_id>/remove/", views.remove_favorite, name="remove_favorite"),
]
