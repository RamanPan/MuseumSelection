from django.contrib.auth.forms import UserCreationForm
from django.contrib.auth.models import User
from django.db import transaction

from events import bus

from .events import UserRegistered


@transaction.atomic
def register_user(form: UserCreationForm) -> User:
    user = form.save()
    bus.publish(UserRegistered(user_id=user.pk))
    return user
