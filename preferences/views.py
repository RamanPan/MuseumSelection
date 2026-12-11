from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.http import HttpRequest, HttpResponse
from django.shortcuts import redirect, render
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods

from .forms import PreferenceForm
from .services import get_preferences, save_preferences


@never_cache
@login_required
@require_http_methods(["GET", "HEAD", "POST"])
def edit(request: HttpRequest) -> HttpResponse:
    if request.method == "POST":
        form = PreferenceForm(request.POST)
        if form.is_valid():
            save_preferences(request.user.pk, form.cleaned_data)
            messages.success(request, "Предпочтения сохранены.")
            return redirect("profiles:detail")
    else:
        form = PreferenceForm(instance=get_preferences(request.user.pk))
    return render(request, "preferences/edit.html", {"form": form})
