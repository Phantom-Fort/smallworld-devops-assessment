"""Celery task that simulates processing a submitted message.

No external services are called. The "processing" produces deterministic
synthetic output from the submitted message so it can be asserted in tests.
"""

import hashlib
import logging
import time
import uuid

from celery import shared_task
from celery.utils.time import get_exponential_backoff_interval
from django.db import InterfaceError, OperationalError

from .models import ProcessingTask

logger = logging.getLogger(__name__)

# Deterministic namespace for synthetic output identifiers.
_RESULT_NAMESPACE = uuid.UUID("6f1e2b8a-4d0c-4a41-9a5f-2d7a0c1b3e44")


RETRY_BACKOFF_SECONDS = 5
RETRY_BACKOFF_MAX_SECONDS = 60


def _simulate_processing(message: str) -> dict:
    """Produce synthetic, deterministic output. Replace with real work later."""
    time.sleep(0.05)
    digest = hashlib.sha256(message.encode("utf-8")).hexdigest()
    reference = uuid.uuid5(_RESULT_NAMESPACE, digest)
    return {
        "synthetic": True,
        "word_count": len(message.split()),
        "char_count": len(message),
        "checksum": digest[:16],
        "reference_id": str(reference),
        "summary": f"Processed {len(message.split())} word(s); reference {reference}",
    }


@shared_task(
    bind=True,
    name="api.process_message",
    acks_late=True,
    max_retries=3,
    # Database blips (e.g. an RDS failover) are retried here. Processing errors
    # are retried explicitly below so the final failure can be recorded.
    autoretry_for=(OperationalError, InterfaceError),
    retry_backoff=RETRY_BACKOFF_SECONDS,
    retry_backoff_max=RETRY_BACKOFF_MAX_SECONDS,
)
def process_message(self, task_id: str) -> dict:
    try:
        task = ProcessingTask.objects.get(pk=task_id)
    except ProcessingTask.DoesNotExist:
        logger.warning(
            "task missing when worker picked it up",
            extra={"event": "task.missing", "task_id": task_id},
        )
        return {"skipped": "missing"}

    # Idempotency: a redelivered message for an already-successful task is a
    # no-op, so worker crashes/retries cannot duplicate side effects.
    if task.status == ProcessingTask.Status.SUCCESS:
        return task.result or {"skipped": "already_completed"}

    task.status = ProcessingTask.Status.STARTED
    task.error = ""
    task.save(update_fields=["status", "error", "updated_at"])
    logger.info(
        "processing started",
        extra={"event": "task.started", "task_id": str(task.id)},
    )

    try:
        result = _simulate_processing(task.message)
    except Exception as exc:
        if self.request.retries < self.max_retries:
            logger.warning(
                "processing failed, retrying",
                extra={
                    "event": "task.retry",
                    "task_id": str(task.id),
                    "outcome": f"attempt_{self.request.retries + 1}",
                },
            )
            raise self.retry(
                exc=exc,
                countdown=get_exponential_backoff_interval(
                    factor=RETRY_BACKOFF_SECONDS,
                    retries=self.request.retries,
                    maximum=RETRY_BACKOFF_MAX_SECONDS,
                    full_jitter=True,
                ),
            )
        task.status = ProcessingTask.Status.FAILURE
        task.error = "processing failed after retries"
        task.save(update_fields=["status", "error", "updated_at"])
        logger.error(
            "processing failed permanently",
            extra={
                "event": "task.failed",
                "task_id": str(task.id),
                "outcome": "exhausted_retries",
            },
        )
        raise

    task.status = ProcessingTask.Status.SUCCESS
    task.result = result
    task.error = ""
    task.save(update_fields=["status", "result", "error", "updated_at"])
    logger.info(
        "processing completed",
        extra={
            "event": "task.completed",
            "task_id": str(task.id),
            "outcome": "success",
        },
    )
    return result
