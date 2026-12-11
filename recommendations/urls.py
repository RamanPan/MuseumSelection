from django.urls import path

from . import views


app_name = "recommendations"
urlpatterns = [
    path("new/", views.setup, name="setup"),
    path("history/", views.history, name="history"),
    path("<int:run_id>/", views.detail, name="detail"),
    path("<int:run_id>/repeat/", views.repeat, name="repeat"),
]
