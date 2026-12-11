from django.apps import AppConfig


class EventHandlersConfig(AppConfig):
    name = "config"

    def ready(self) -> None:
        from events import bus
        from preferences.services import initialize_registered_user
        from profiles.events import UserRegistered

        bus.subscribe(UserRegistered, initialize_registered_user)
