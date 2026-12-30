from django.conf import settings


def client_ip(request) -> str:
    """Return the caller's IP, trusting only our own proxies.

    Each trusted proxy appends the address it saw to X-Forwarded-For, so the
    real client is TRUSTED_PROXY_COUNT entries from the right. Anything further
    left was supplied by the client and can be forged.
    """
    count = settings.TRUSTED_PROXY_COUNT
    forwarded = [part.strip() for part in request.META.get("HTTP_X_FORWARDED_FOR", "").split(",")]
    if count > 0 and len(forwarded) >= count and forwarded[-count]:
        return forwarded[-count]
    return request.META.get("REMOTE_ADDR", "-")
