import logging

from redis.exceptions import RedisError
from rest_framework.throttling import ScopedRateThrottle

logger = logging.getLogger(__name__)


class ResilientScopedRateThrottle(ScopedRateThrottle):
    """Scoped throttle that fails open when Redis is unreachable.

    Without this a Redis outage turns every request into a 500, including status
    reads that only need Postgres. The WAF per-IP limit still applies.
    """

    def allow_request(self, request, view):
        try:
            return super().allow_request(request, view)
        except RedisError:
            logger.error(
                "throttle cache unavailable, allowing request",
                extra={"event": "throttle.unavailable"},
            )
            return True
