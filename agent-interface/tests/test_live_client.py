import os
import json
import unittest
from pathlib import Path
from unittest.mock import patch

import httpx
from streamlit.testing.v1 import AppTest

from client import (
    BackendCapabilityError,
    BackendCommunicationError,
    LiveBackendClient,
)


class LiveBackendClientTests(unittest.TestCase):
    def make_client(self, handler):
        with patch.dict(os.environ, {"DASHBOARD_USE_KUBE": "0"}):
            client = LiveBackendClient("http://agent-backend")
        client._client = lambda: httpx.Client(
            base_url=client.base_url,
            timeout=client._timeout,
            transport=httpx.MockTransport(handler),
        )
        return client

    def test_query_posts_contract_and_preserves_backend_investigation(self):
        request_payloads = []
        backend_response = {
            "thread_id": "thread-1",
            "status": "awaiting_approval",
            "message": "Proposal awaits approval.",
            "steps": [
                {
                    "node": "diagnose",
                    "title": "Read pod events",
                    "detail": "FailedScheduling: no matching node",
                    "tool_name": "get_pod_events",
                    "duration_ms": 14,
                }
            ],
            "proposal": {
                "root_cause": "Node selector does not match.",
                "fix_summary": "Remove the invalid selector.",
                "action_preview": "actual preview",
                "target_pod": "demo/pod-1",
            },
            "ai_context": {
                "classifier_label": None,
                "classifier_confidence": None,
                "router_tier": "strong",
                "router_score": None,
                "critic_status": None,
                "critic_note": None,
                "rag_sources": [],
            },
            "usage": {"prompt_tokens": 10, "completion_tokens": 4, "total_tokens": 14},
        }

        def handler(request):
            request_payloads.append((request.url.path, json.loads(request.read())))
            return httpx.Response(200, json=backend_response, request=request)

        result = self.make_client(handler).query(
            "thread-1", "investigate pod-1", "demo"
        )

        self.assertEqual(request_payloads[0][0], "/api/query")
        self.assertEqual(
            request_payloads[0][1],
            {
                "thread_id": "thread-1",
                "query": "investigate pod-1",
                "namespace": "demo",
            },
        )
        self.assertEqual(result.status, "awaiting_approval")
        self.assertEqual(result.steps[0].tool_name, "get_pod_events")
        self.assertIn("FailedScheduling", result.steps[0].detail)
        self.assertEqual(result.proposal.root_cause, "Node selector does not match.")
        self.assertEqual(result.usage.total_tokens, 14)

    def test_decisions_post_approval_rejection_and_feedback_payloads(self):
        sent = []

        def handler(request):
            sent.append((request.url.path, json.loads(request.read())))
            return httpx.Response(
                200,
                json={
                    "thread_id": "thread-1",
                    "status": "rejected",
                    "message": "Decision processed.",
                },
                request=request,
            )

        client = self.make_client(handler)
        for action, feedback in (
            ("approve", None),
            ("reject", None),
            ("feedback", "keep the selector"),
        ):
            with self.subTest(action=action):
                result = client.decide("thread-1", action, feedback)
                self.assertEqual(result.status, "rejected")

        self.assertEqual(
            sent,
            [
                (
                    "/api/decision",
                    {"thread_id": "thread-1", "decision": "approve", "feedback": None},
                ),
                (
                    "/api/decision",
                    {"thread_id": "thread-1", "decision": "reject", "feedback": None},
                ),
                (
                    "/api/decision",
                    {
                        "thread_id": "thread-1",
                        "decision": "feedback",
                        "feedback": "keep the selector",
                    },
                ),
            ],
        )

    def test_backend_error_status_is_preserved_as_a_response(self):
        def handler(request):
            return httpx.Response(
                200,
                json={
                    "thread_id": "thread-1",
                    "status": "error",
                    "message": "No proposal is awaiting approval.",
                },
                request=request,
            )

        result = self.make_client(handler).decide("thread-1", "approve")
        self.assertEqual(result.status, "error")
        self.assertEqual(result.message, "No proposal is awaiting approval.")

    def test_timeout_and_connection_errors_are_explicit(self):
        def timeout_handler(_request):
            raise httpx.ReadTimeout("slow response")

        def connection_handler(request):
            raise httpx.ConnectError("connection refused", request=request)

        with self.assertRaisesRegex(BackendCommunicationError, "timed out"):
            self.make_client(timeout_handler).query("thread-1", "test", "demo")
        with self.assertRaisesRegex(BackendCommunicationError, "Could not reach"):
            self.make_client(connection_handler).query("thread-1", "test", "demo")

    def test_http_and_invalid_response_errors_are_explicit(self):
        def http_error_handler(request):
            return httpx.Response(
                422,
                json={"detail": "invalid decision"},
                request=request,
            )

        def malformed_json_handler(request):
            return httpx.Response(200, text="not JSON", request=request)

        def malformed_schema_handler(request):
            return httpx.Response(
                200,
                json={"thread_id": "thread-1", "status": "unknown"},
                request=request,
            )

        with self.assertRaisesRegex(
            BackendCommunicationError, "HTTP 422.*invalid decision"
        ):
            self.make_client(http_error_handler).query("thread-1", "test", "demo")
        with self.assertRaisesRegex(BackendCommunicationError, "invalid response"):
            self.make_client(malformed_json_handler).query("thread-1", "test", "demo")
        with self.assertRaisesRegex(BackendCommunicationError, "Unsupported agent response status"):
            self.make_client(malformed_schema_handler).query("thread-1", "test", "demo")

    def test_api_only_mode_does_not_invent_cluster_endpoints(self):
        with patch.dict(os.environ, {"DASHBOARD_USE_KUBE": "0"}):
            client = LiveBackendClient("http://agent-backend")

        self.assertFalse(client.cluster_data_available)
        for operation in (
            client.list_namespaces,
            client.list_scenarios,
            lambda: client.list_pods("demo"),
            lambda: client.inject_fault("demo", "scenario"),
            lambda: client.cleanup_namespace("demo"),
        ):
            with self.subTest(operation=operation):
                with self.assertRaises(BackendCapabilityError):
                    operation()


class ApiOnlyDashboardTests(unittest.TestCase):
    def setUp(self):
        self.previous = {
            key: os.environ.get(key)
            for key in ("DASHBOARD_MOCK", "DASHBOARD_USE_KUBE", "AGENT_BACKEND_URL")
        }
        os.environ["DASHBOARD_MOCK"] = "0"
        os.environ["DASHBOARD_USE_KUBE"] = "0"
        os.environ["AGENT_BACKEND_URL"] = "http://127.0.0.1:8000"
        app_path = Path(__file__).resolve().parents[1] / "app.py"
        self.app = AppTest.from_file(str(app_path), default_timeout=20).run()

    def tearDown(self):
        for key, value in self.previous.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value

    def test_api_only_mode_has_manual_namespace_and_no_cluster_calls(self):
        self.assertFalse(self.app.exception)
        self.assertFalse(self.app.session_state["client"].cluster_data_available)
        self.assertEqual(self.app.session_state.namespace, "demo")
        self.assertTrue(
            any("not pod inventory" in item.value for item in self.app.info)
        )
        self.assertTrue(
            any("Pod inventory is not exposed" in item.value for item in self.app.info)
        )

    def test_live_response_discloses_unavailable_components(self):
        from schemas import AIContext, AgentResponse

        self.app.session_state.messages = [
            {
                "role": "assistant",
                "response": AgentResponse(
                    thread_id="thread-1",
                    status="error",
                    message="Backend error",
                    ai_context=AIContext(router_tier="strong"),
                ),
            }
        ]
        self.app.run()
        self.assertFalse(self.app.exception)
        rendered = "\n".join(item.value for item in self.app.markdown)
        self.assertIn("Classifier: inactive", rendered)
        self.assertIn("Model tier: strong", rendered)
        self.assertIn("ML router: inactive", rendered)
        self.assertIn("Critic: unavailable", rendered)
        self.assertIn("RAG: no sources returned", rendered)
