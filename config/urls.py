from django.contrib import admin
from django.contrib.auth.views import LoginView, LogoutView
from django.urls import include, path

from catalog.views import home
from profiles.views import register
from recommendations.views import compare

urlpatterns = [
    path("", home, name="home"),
    path("catalog/", include("catalog.urls")),
    path("compare/", compare, name="compare"),
    path("recommendations/", include("recommendations.urls")),
    path("accounts/register/", register, name="register"),
    path("accounts/login/", LoginView.as_view(), name="login"),
    path("accounts/logout/", LogoutView.as_view(), name="logout"),
    path("profile/preferences/", include("preferences.urls")),
    path("profile/", include("profiles.urls")),
    path("admin/", admin.site.urls),
]
