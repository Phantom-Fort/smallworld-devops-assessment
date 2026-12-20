from unittest import mock

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.urls import reverse
from rest_framework.authtoken.models import Token
from rest_framework.test import APIClient, APITestCase
from rest_framework.throttling import ScopedRateThrottle

from .models import ProcessingTask
from .tasks import process_message

User = get_user_model()

VALID_PAYLOAD = {"email": "person@example.com", "message": "Please process this synthetic message."}


class ProcessApiTests(APITestCase):
    def setUp(self):
        cache.clear()  # reset DRF throttle counters between tests
        self.alice = User.objects.create_user(username="alice", password="test-pass-123")
        self.bob = User.objects.create_user(username="bob", password="test-pass-123")
        self.alice_token = Token.objects.create(user=self.alice)
        self.bob_token = Token.objects.create(user=self.bob)

        self.client = APIClient()
        self.client.credentials(HTTP_AUTHORIZATION=f"Token {self.alice_token.key}")

        self.process_url = reverse("process")
        self.status_url_name = "task-status"

    def _authenticate_as_bob(self):
        self.client.credentials(HTTP_AUTHORIZATION=f"Token {self.bob_token.key}")

    # --- authentication ---------------------------------------------------
    def test_process_requires_authentication(self):
        anonymous = APIClient()
        response = anonymous.post(self.process_url, VALID_PAYLOAD, format="json")
        self.assertEqual(response.status_code, 401)
        self.assertEqual(ProcessingTask.objects.count(), 0)

    def test_status_requires_authentication(self):
        task = ProcessingTask.objects.create(owner=self.alice, **VALID_PAYLOAD)
        anonymous = APIClient()
        response = anonymous.get(reverse(self.status_url_name, args=[task.id]))
        self.assertEqual(response.status_code, 401)

    # --- validation -------------------------------------------------------
    def test_invalid_input_rejected(self):
        cases = {
            "missing email": {"message": "hello"},
            "missing message": {"email": "person@example.com"},
            "malformed email": {"email": "not-an-email", "message": "hello"},
            "blank message": {"email": "person@example.com", "message": "   "},
            "message too long": {"email": "person@example.com", "message": "x" * 2001},
            "empty body": {},
        }
        for label, payload in cases.items():
            with self.subTest(label=label):
                response = self.client.post(self.process_url, payload, format="json")
                self.assertEqual(response.status_code, 400, response.content)
        self.assertEqual(ProcessingTask.objects.count(), 0)

    # --- happy path -------------------------------------------------------
    def test_successful_submission_returns_task_id_and_completes(self):
        response = self.client.post(self.process_url, VALID_PAYLOAD, format="json")

        self.assertEqual(response.status_code, 202)
        task_id = response.data["task_id"]
        self.assertIn("status_url", response.data)

        task = ProcessingTask.objects.get(pk=task_id)
        self.assertEqual(task.owner, self.alice)
        self.assertEqual(task.email, VALID_PAYLOAD["email"])
        # Tests run Celery eagerly, so the worker has already finished.
        self.assertEqual(task.status, ProcessingTask.Status.SUCCESS)
        self.assertTrue(task.result["synthetic"])
        self.assertIn("reference_id", task.result)

        status_response = self.client.get(reverse(self.status_url_name, args=[task_id]))
        self.assertEqual(status_response.status_code, 200)
        self.assertEqual(status_response.data["task_id"], task_id)
        self.assertEqual(status_response.data["status"], "SUCCESS")
        self.assertEqual(status_response.data["result"], task.result)
        # Status responses never expose the submitted email/message body.
        self.assertEqual(
            set(status_response.data.keys()),
            {"task_id", "status", "result", "error", "created_at", "updated_at"},
        )

    def test_status_returns_pending_for_unprocessed_task(self):
        task = ProcessingTask.objects.create(owner=self.alice, **VALID_PAYLOAD)
        response = self.client.get(reverse(self.status_url_name, args=[task.id]))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["status"], "PENDING")
        self.assertIsNone(response.data["result"])

    def test_unknown_task_returns_404(self):
        response = self.client.get(
            reverse(self.status_url_name, args=["00000000-0000-0000-0000-000000000000"])
        )
        self.assertEqual(response.status_code, 404)

    # --- rate limiting ----------------------------------------------------
    def test_process_endpoint_is_rate_limited(self):
        with mock.patch.object(
            ScopedRateThrottle, "THROTTLE_RATES", {"process": "2/min", "status": "120/min"}
        ):
            first = self.client.post(self.process_url, VALID_PAYLOAD, format="json")
            second = self.client.post(self.process_url, VALID_PAYLOAD, format="json")
            third = self.client.post(self.process_url, VALID_PAYLOAD, format="json")
        self.assertEqual(first.status_code, 202)
        self.assertEqual(second.status_code, 202)
        self.assertEqual(third.status_code, 429)

    # --- authorization / ownership ----------------------------------------
    def test_second_user_cannot_view_someone_elses_task(self):
        create_response = self.client.post(self.process_url, VALID_PAYLOAD, format="json")
        self.assertEqual(create_response.status_code, 202)
        alice_task_id = create_response.data["task_id"]

        self._authenticate_as_bob()
        response = self.client.get(reverse(self.status_url_name, args=[alice_task_id]))

        # 404 (not 403) so task IDs cannot be probed for existence.
        self.assertEqual(response.status_code, 404)
        self.assertNotIn("result", response.data)
        self.assertNotIn("email", response.data)

    def test_owner_can_only_see_own_tasks(self):
        alice_task = ProcessingTask.objects.create(owner=self.alice, **VALID_PAYLOAD)
        bob_task = ProcessingTask.objects.create(owner=self.bob, **VALID_PAYLOAD)

        # Alice sees her own task...
        own = self.client.get(reverse(self.status_url_name, args=[alice_task.id]))
        self.assertEqual(own.status_code, 200)
        # ...and gets 404 for Bob's, while Bob can see his own.
        self.assertEqual(
            self.client.get(reverse(self.status_url_name, args=[bob_task.id])).status_code, 404
        )
        self._authenticate_as_bob()
        self.assertEqual(
            self.client.get(reverse(self.status_url_name, args=[bob_task.id])).status_code, 200
        )
        self.assertEqual(
            self.client.get(reverse(self.status_url_name, args=[alice_task.id])).status_code, 404
        )

    # --- health check host handling ---------------------------------------
    def test_health_check_accepts_private_ip_host(self):
        # ALB target health checks send the target's private IP as Host.
        response = self.client.get(reverse("health"), HTTP_HOST="10.20.11.15:8000")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data, {"status": "ok"})

    def test_non_health_path_still_rejects_unknown_host(self):
        response = APIClient().get(reverse("health").replace("health", "process"), HTTP_HOST="10.20.11.15")
        self.assertEqual(response.status_code, 400)

    # --- task idempotency -------------------------------------------------
    def test_task_processing_is_idempotent(self):
        task = ProcessingTask.objects.create(owner=self.alice, **VALID_PAYLOAD)

        first = process_message(str(task.id))
        second = process_message(str(task.id))  # simulated redelivery

        task.refresh_from_db()
        self.assertEqual(task.status, ProcessingTask.Status.SUCCESS)
        self.assertEqual(first, second)
        self.assertEqual(task.result, first)
