import logging

from django.http import Http404
from rest_framework import status
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from .models import ProcessingTask
from .net import client_ip
from .serializers import ProcessRequestSerializer, TaskStatusSerializer
from .tasks import process_message

logger = logging.getLogger(__name__)


class HealthView(APIView):
    """Unauthenticated liveness probe. Does not check Postgres or Redis."""

    authentication_classes = []
    permission_classes = [AllowAny]
    throttle_classes = []

    def get(self, request):
        return Response({"status": "ok"})


class ProcessView(APIView):
    """Accept an email + message, persist it, queue processing, return a task ID."""

    permission_classes = [IsAuthenticated]
    throttle_scope = "process"

    def post(self, request):
        serializer = ProcessRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        # Persist first so accepted work is durable even if the broker is down.
        task = ProcessingTask.objects.create(
            owner=request.user,
            email=data["email"],
            message=data["message"],
        )

        try:
            async_result = process_message.delay(str(task.id))
        except Exception:
            task.status = ProcessingTask.Status.FAILURE
            task.error = "failed to enqueue task"
            task.save(update_fields=["status", "error", "updated_at"])
            logger.exception(
                "failed to enqueue task",
                extra={"event": "task.enqueue_failed", "task_id": str(task.id)},
            )
            return Response(
                {"detail": "Task queue is unavailable. Please retry shortly."},
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )

        # Outside the try: the message is already queued, so an error here must
        # not mark the task as failed.
        task.celery_task_id = async_result.id or ""
        task.save(update_fields=["celery_task_id", "updated_at"])

        logger.info(
            "task submitted",
            extra={
                "event": "task.submitted",
                "task_id": str(task.id),
                "user_id": request.user.pk,
                "outcome": "queued",
            },
        )
        return Response(
            {
                "task_id": str(task.id),
                "status": task.status,
                "status_url": f"/api/status/{task.id}/",
            },
            status=status.HTTP_202_ACCEPTED,
        )


class TaskStatusView(APIView):
    """Return the status of a task, only if the caller owns it."""

    permission_classes = [IsAuthenticated]
    throttle_scope = "status"

    def get(self, request, task_id):
        task = ProcessingTask.objects.filter(pk=task_id, owner=request.user).first()
        if task is None:
            # Distinguish "exists but not yours" for monitoring only; the
            # response is the same 404 as a non-existent task so task IDs
            # cannot be probed for existence.
            if ProcessingTask.objects.filter(pk=task_id).exists():
                logger.warning(
                    "cross-user task access denied",
                    extra={
                        "event": "auth.ownership_denied",
                        "task_id": str(task_id),
                        "user_id": request.user.pk,
                        "outcome": "denied",
                        "client_ip": client_ip(request),
                    },
                )
            raise Http404

        return Response(TaskStatusSerializer(task).data)
