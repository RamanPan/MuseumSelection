from django.conf import settings
from django.db import models


class Favorite(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    venue = models.ForeignKey("catalog.Venue", on_delete=models.CASCADE)

    class Meta:
        verbose_name = "избранный объект"
        verbose_name_plural = "избранные объекты"
        constraints = [
            models.UniqueConstraint(fields=("user", "venue"), name="profiles_favorite_unique"),
        ]
