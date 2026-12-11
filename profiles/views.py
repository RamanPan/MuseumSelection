from django.contrib import messages
from django.contrib.auth import login
from django.contrib.auth.decorators import login_required
from django.contrib.auth.forms import UserCreationForm
from django.http import HttpRequest, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST, require_safe, require_http_methods

from catalog.models import Venue
from catalog.selectors import venue_cards

from .forms import ProfileForm
from .models import Favorite
from .services import register_user


@never_cache
@require_http_methods(["GET", "HEAD", "POST"])
def register(request: HttpRequest) -> HttpResponse:
    if request.user.is_authenticated:
        return redirect("profiles:detail")
    form = UserCreationForm(request.POST if request.method == "POST" else None)
    if request.method == "POST" and form.is_valid():
        login(request, register_user(form))
        return redirect("profiles:detail")
    return render(request, "profiles/register.html", {"form": form})


@never_cache
@login_required
@require_safe
def detail(request: HttpRequest) -> HttpResponse:
    return render(request, "profiles/detail.html")


@never_cache
@login_required
@require_http_methods(["GET", "HEAD", "POST"])
def edit(request: HttpRequest) -> HttpResponse:
    form = ProfileForm(
        request.POST if request.method == "POST" else None, instance=request.user
    )
    if request.method == "POST" and form.is_valid():
        user = form.save(commit=False)
        user.save(update_fields=ProfileForm.Meta.fields)
        messages.success(request, "Профиль обновлён.")
        return redirect("profiles:detail")
    return render(request, "profiles/edit.html", {"form": form})


@never_cache
@login_required
@require_safe
def favorites(request: HttpRequest) -> HttpResponse:
    venues = venue_cards(Venue.objects.filter(favorite__user=request.user))
    return render(request, "profiles/favorites.html", {"venues": venues})


def _favorite_redirect(request: HttpRequest) -> HttpResponse:
    next_url = request.POST.get("next", "")
    if next_url.startswith("/") and url_has_allowed_host_and_scheme(next_url, allowed_hosts=set()):
        return redirect(next_url)
    return redirect("profiles:favorites")


@login_required
@require_POST
def add_favorite(request: HttpRequest, venue_id: int) -> HttpResponse:
    venue = get_object_or_404(Venue, pk=venue_id)
    Favorite.objects.get_or_create(user=request.user, venue=venue)
    return _favorite_redirect(request)


@login_required
@require_POST
def remove_favorite(request: HttpRequest, venue_id: int) -> HttpResponse:
    Favorite.objects.filter(user=request.user, venue_id=venue_id).delete()
    return _favorite_redirect(request)
