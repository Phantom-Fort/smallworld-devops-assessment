from rest_framework import serializers

from .models import ProcessingTask


class ProcessRequestSerializer(serializers.Serializer):
    email = serializers.EmailField(max_length=254)
    message = serializers.CharField(
        min_length=1, max_length=2000, trim_whitespace=True, allow_blank=False
    )


class TaskStatusSerializer(serializers.ModelSerializer):
    task_id = serializers.UUIDField(source="id", read_only=True)

    class Meta:
        model = ProcessingTask
        fields = ["task_id", "status", "result", "error", "created_at", "updated_at"]
        read_only_fields = fields
