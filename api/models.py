import uuid

from django.conf import settings
from django.db import models


class ProcessingTask(models.Model):
    """Durable record of a submitted processing request.

    Postgres is the source of truth: the row is committed before the Celery
    message is sent, so a broker failure can never silently lose accepted work.
    """

    class Status(models.TextChoices):
        PENDING = "PENDING", "Pending"
        STARTED = "STARTED", "Started"
        SUCCESS = "SUCCESS", "Success"
        FAILURE = "FAILURE", "Failure"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    owner = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="processing_tasks",
    )
    email = models.EmailField()
    message = models.TextField(max_length=2000)
    status = models.CharField(
        max_length=16, choices=Status.choices, default=Status.PENDING, db_index=True
    )
    result = models.JSONField(null=True, blank=True)
    error = models.TextField(blank=True, default="")
    celery_task_id = models.CharField(max_length=255, blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["owner", "status"], name="task_owner_status_idx"),
        ]

    def __str__(self) -> str:
        return f"{self.id} ({self.status})"
