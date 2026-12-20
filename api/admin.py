from django.contrib import admin

from .models import ProcessingTask


@admin.register(ProcessingTask)
class ProcessingTaskAdmin(admin.ModelAdmin):
    list_display = ("id", "owner", "status", "created_at", "updated_at")
    list_filter = ("status",)
    search_fields = ("id", "owner__username", "email")
    readonly_fields = ("id", "owner", "email", "message", "status", "result", "error", "created_at", "updated_at")
