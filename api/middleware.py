import ipaddress
import logging
import time

from django.http import JsonResponse

from .net import client_ip

logger = logging.getLogger(__name__)


class HealthCheckHostMiddleware:
    """Answer ALB health checks that use the target's private IP as Host.

    ALB target health checks send the target IP in the Host header, which is
    never in ALLOWED_HOSTS. Rather than loosening ALLOWED_HOSTS, answer directly
    for the exact health path and only when the host is a private IP literal.
    Every real API request still goes through strict ALLOWED_HOSTS validation.
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if request.path == "/api/health/":
            raw_host = request.META.get("HTTP_HOST", "")
            host = raw_host.rsplit(":", 1)[0] if raw_host.count(":") == 1 else raw_host
            try:
                if ipaddress.ip_address(host).is_private:
                    return JsonResponse({"status": "ok"})
            except ValueError:
                pass
        return self.get_response(request)


class RequestLoggingMiddleware:
    """Emit one structured log line per API request.

    Logs method, path, status and duration only. Query strings, headers,
    request bodies and tokens are deliberately never logged.
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if not request.path.startswith("/api/"):
            return self.get_response(request)

        started = time.monotonic()
        response = self.get_response(request)
        duration_ms = round((time.monotonic() - started) * 1000, 2)

        logger.info(
            "request completed",
            extra={
                "event": "request.completed",
                "method": request.method,
                "path": request.path,
                "status_code": response.status_code,
                "duration_ms": duration_ms,
                "client_ip": client_ip(request),
            },
        )
        return response
