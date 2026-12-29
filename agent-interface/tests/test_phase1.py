import os
import unittest
from pathlib import Path

from mock_backend import MockBackend
from schemas import AgentResponse, PodInfo
from streamlit.testing.v1 import AppTest


class DashboardPhase1Tests(unittest.TestCase):
    def test_from_dict_accepts_every_backend_status(self):
        statuses = ("awaiting_approval", "completed", "rejected", "escalated", "error")
        for status in statuses:
            with self.subTest(status=status):
                response = AgentResponse.from_dict(
                    {
                        "thread_id": "thread-1",
                        "status": status,
                        "message": "Status test",
                    }
                )
                self.assertEqual(response.status, status)

    def test_from_dict_rejects_unknown_status(self):
        with self.assertRaisesRegex(ValueError, "Unsupported agent response status"):
            AgentResponse.from_dict({"thread_id": "thread-1", "status": "unknown"})

    def test_from_dict_rejects_missing_status(self):
        with self.assertRaisesRegex(ValueError, "Unsupported agent response status"):
            AgentResponse.from_dict({"thread_id": "thread-1"})

    def test_mock_feedback_and_rejection_do_not_heal_pod(self):
        backend = MockBackend()
        pod = backend.inject_fault("demo", "02-pending")
        proposal = backend.query("thread-reject", pod.name, "demo")
        self.assertEqual(proposal.status, "awaiting_approval")

        revised = backend.decide("thread-reject", "feedback", "Keep the node selector")
        self.assertEqual(revised.status, "awaiting_approval")
        rejected = backend.decide("thread-reject", "reject")
        self.assertEqual(rejected.status, "rejected")

        current = next(p for p in backend.list_pods("demo") if p.name == pod.name)
        self.assertNotEqual(current.health, "running")

    def test_mock_approval_changes_only_simulated_pod_state(self):
        backend = MockBackend()
        pod = backend.inject_fault("demo", "03-oom-killed")
        proposal = backend.query("thread-approve", pod.name, "demo")
        self.assertEqual(proposal.status, "awaiting_approval")

        result = backend.decide("thread-approve", "approve")
        self.assertEqual(result.status, "completed")
        self.assertIn("Kubernetes không bị thay đổi", result.message)
        self.assertIn("Không gọi write tool", result.steps[0].detail)
        current = next(p for p in backend.list_pods("demo") if p.name == pod.name)
        self.assertEqual((current.health, current.ready), ("running", "1/1"))


class DashboardUiFlowTests(unittest.TestCase):
    def setUp(self):
        self.previous_mock_setting = os.environ.get("DASHBOARD_MOCK")
        os.environ["DASHBOARD_MOCK"] = "1"
        self.app = AppTest.from_file(
            str(Path(__file__).resolve().parents[1] / "app.py"),
            default_timeout=20,
        ).run()

    def tearDown(self):
        if self.previous_mock_setting is None:
            os.environ.pop("DASHBOARD_MOCK", None)
        else:
            os.environ["DASHBOARD_MOCK"] = self.previous_mock_setting

    def _create_and_heal(self):
        self.assertFalse(self.app.exception)
        self.assertTrue(self.app.session_state["client"].is_mock)
        next(b for b in self.app.button if b.label.startswith("Tạo lỗi mô phỏng")).click().run()
        self.assertFalse(self.app.exception)
        next(b for b in self.app.button if b.label == "Heal").click().run()
        self.assertFalse(self.app.exception)
        self.assertTrue(self.app.session_state["awaiting_approval"])

    def test_ui_feedback_and_rejection_keep_mock_pod_unhealthy(self):
        self._create_and_heal()
        self.app.text_input[0].set_value("Keep the selector")
        next(b for b in self.app.button if b.label == "Gửi hướng dẫn lại").click().run()
        self.assertFalse(self.app.exception)
        self.assertTrue(self.app.session_state["awaiting_approval"])

        next(b for b in self.app.button if b.label == "❌ Từ chối đề xuất").click().run()
        self.assertFalse(self.app.exception)
        self.assertFalse(self.app.session_state["awaiting_approval"])
        self.assertEqual(self.app.session_state["messages"][-1]["response"].status, "rejected")

    def test_ui_approval_is_simulated_and_updates_only_mock_client(self):
        self._create_and_heal()
        client = self.app.session_state["client"]
        selected_pod: PodInfo = self.app.session_state["selected_pod"]

        next(b for b in self.app.button if b.label == "✅ Mô phỏng duyệt").click().run()
        self.assertFalse(self.app.exception)
        self.assertEqual(self.app.session_state["messages"][-1]["response"].status, "completed")
        current = next(p for p in client.list_pods("demo") if p.name == selected_pod.name)
        self.assertEqual((current.health, current.ready), ("running", "1/1"))

    def test_ui_renders_every_backend_status(self):
        expectations = {
            "awaiting_approval": ("warning", "Đang chờ bạn duyệt"),
            "completed": ("success", "Đã hoàn tất"),
            "rejected": ("info", "Đã từ chối"),
            "escalated": ("warning", "Cần người xử lý tiếp"),
            "error": ("error", "Không thể hoàn tất yêu cầu"),
        }
        for status, (message_type, label) in expectations.items():
            with self.subTest(status=status):
                self.app.session_state["messages"] = [
                    {
                        "role": "assistant",
                        "response": AgentResponse(
                            thread_id="thread-status",
                            status=status,
                            message=f"Status {status}",
                        ),
                    }
                ]
                self.app.session_state["awaiting_approval"] = status == "awaiting_approval"
                self.app.run()
                self.assertFalse(self.app.exception)
                messages = getattr(self.app, message_type)
                expected_label = expectations[status][1]
                self.assertTrue(any(expected_label in item.value for item in messages))

    def test_ui_surfaces_namespace_connection_errors(self):
        class OfflineClient:
            is_mock = False
            cluster_mode_label = "Backend unavailable"
            cluster_data_available = True

            def list_namespaces(self):
                raise RuntimeError("offline")

            def list_scenarios(self):
                raise RuntimeError("offline")

        self.app.session_state["client"] = OfflineClient()
        self.app.run()
        self.assertFalse(self.app.exception)
        self.assertTrue(any("offline" in item.value for item in self.app.error))

    def test_ui_shows_empty_pod_state(self):
        self.app.session_state["client"]._backend._pods["demo"] = []
        self.app.run()
        self.assertFalse(self.app.exception)
        self.assertTrue(any("chưa có Pod nào" in item.value for item in self.app.info))


if __name__ == "__main__":
    unittest.main()
