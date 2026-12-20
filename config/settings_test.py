"""Self-contained settings for the automated test suite.

Uses SQLite and eager Celery so no external services are required. The test
runner creates an isolated in-memory database.
"""

import os

# Satisfy settings.py's production guard before importing it.
os.environ.setdefault("DJANGO_SECRET_KEY", "test-only-secret-key-not-used-in-production")

from .settings import *  # noqa: E402,F401,F403

DEBUG = False
SECRET_KEY = "test-only-secret-key-not-used-in-production"
SECURE_SSL_REDIRECT = False  # test client speaks plain HTTP
ALLOWED_HOSTS = ["testserver", "localhost", "127.0.0.1"]

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.sqlite3",
        "NAME": ":memory:",
    }
}

CELERY_TASK_ALWAYS_EAGER = True
CELERY_TASK_EAGER_PROPAGATES = True

# No Redis needed in unit tests.
CACHES = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}}

PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]

# Keep test output readable.
LOGGING["root"]["level"] = "WARNING"  # noqa: F405
