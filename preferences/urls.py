from django.urls import path

from .views import edit

app_name = "preferences"

urlpatterns = [path("", edit, name="edit")]
