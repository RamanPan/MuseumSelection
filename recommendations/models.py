from django.conf import settings
from django.db import models


class RecommendationRun(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    created_at = models.DateTimeField(auto_now_add=True)
    parameters = models.JSONField()
    criteria = models.JSONField()
    excluded = models.JSONField()
    dq = models.FloatField(null=True)
    c1 = models.BooleanField(null=True)
    c2 = models.BooleanField(null=True)
    summary = models.TextField()

    class Meta:
        ordering = ["-created_at", "-pk"]
        indexes = [
            models.Index(fields=["user", "-created_at", "-id"], name="rec_user_history_idx"),
        ]


class RecommendationItem(models.Model):
    run = models.ForeignKey(RecommendationRun, on_delete=models.CASCADE, related_name="items")
    # Historical ID deliberately survives catalog deletion.
    venue_id = models.PositiveBigIntegerField()
    name = models.CharField(max_length=255)
    venue_type = models.CharField(max_length=10)
    available_services = models.JSONField()
    matched_services = models.JSONField()
    values = models.JSONField()
    deviations = models.JSONField()
    assessments = models.JSONField()
    s = models.FloatField()
    r = models.FloatField()
    q = models.FloatField()
    rank_s = models.PositiveIntegerField()
    rank_r = models.PositiveIntegerField()
    rank_q = models.PositiveIntegerField()
    is_compromise = models.BooleanField()

    class Meta:
        ordering = ["rank_q"]
        constraints = [
            models.UniqueConstraint(fields=["run", field], name=f"rec_unique_{field}")
            for field in ("venue_id", "rank_s", "rank_r", "rank_q")
        ] + [
            models.CheckConstraint(
                condition=models.Q(rank_s__gte=1, rank_r__gte=1, rank_q__gte=1),
                name="rec_positive_ranks",
            ),
        ]
