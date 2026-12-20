from django.urls import path

from .views import HealthView, ProcessView, TaskStatusView

urlpatterns = [
    path("api/health/", HealthView.as_view(), name="health"),
    path("api/process/", ProcessView.as_view(), name="process"),
    path("api/status/<uuid:task_id>/", TaskStatusView.as_view(), name="task-status"),
]
