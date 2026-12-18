"""
Edge AI Engine Unit Tests for Extended /internal/health Telemetry Bridge.
Runs inside ai_engine/.venv.
"""

import sys
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from ai_engine.service import EdgeIngestionService
from ai_engine.stream.edge_frame_server import create_edge_frame_app
from ai_engine.stream.stream_manager import CameraStreamManager


class TestEdgeTelemetryBridge(unittest.TestCase):
    def test_01_internal_health_merges_telemetry_handler_cleanly(self):
        stream_manager = CameraStreamManager()
        mock_telemetry = {
            "service_status": "running",
            "uptime_seconds": 42.5,
            "hardware": {
                "cuda_available": True,
                "cuda_enabled": True,
                "device_name": "NVIDIA GeForce RTX 3080",
                "models": {"yolo_loaded": True, "face_loaded": True, "reid_loaded": True},
            },
            "pipeline": {
                "total_frames_processed": 100,
                "total_persons_detected": 5,
                "total_events_generated": 2,
                "avg_inference_latency_ms": 14.2,
                "enrolled_templates": 1,
            },
            "telemetry_dispatcher": {
                "queue_size": 0,
                "total_enqueued": 2,
                "total_dispatched": 2,
                "is_connected": True,
            },
            "workstations": [],
        }

        app = create_edge_frame_app(
            stream_manager=stream_manager,
            telemetry_handler=lambda: mock_telemetry,
        )
        client = TestClient(app)
        resp = client.get("/internal/health")
        self.assertEqual(resp.status_code, 200)
        body = resp.json()
        self.assertEqual(body["status"], "healthy")
        self.assertEqual(body["camera_count"], 0)
        self.assertEqual(body["service_status"], "running")
        self.assertEqual(body["hardware"]["device_name"], "NVIDIA GeForce RTX 3080")
        self.assertEqual(body["pipeline"]["enrolled_templates"], 1)

    def test_02_edge_service_get_health_includes_hardware_block(self):
        service = EdgeIngestionService(
            enable_frame_server=False,
            enable_heartbeat=False,
        )
        health = service.get_health()
        self.assertIn("hardware", health)
        self.assertIn("cuda_available", health["hardware"])
        self.assertIn("device_name", health["hardware"])
        self.assertIn("models", health["hardware"])

    def test_03_sync_propagates_auth_error_to_last_sync_error(self):
        service = EdgeIngestionService(
            enable_frame_server=False,
            enable_heartbeat=False,
        )
        # Simulate BackendConfigClient failing with 401/missing creds
        service.config_client.email = None
        service.config_client.password = None
        service.config_client.auth_token = None
        res = service.sync_configuration()
        self.assertEqual(res["cameras_synced"], 0)
        self.assertTrue(service.last_sync_error)
        self.assertIn("error", res)

    def test_04_start_camera_wakes_sleeping_reconnect_worker(self):
        from ai_engine.stream.camera_config import CameraConfig

        stream_manager = CameraStreamManager()
        cfg = CameraConfig(
            camera_id=991,
            camera_code="CAM-RECONNECT-TEST",
            name="Reconnect Test",
            stream_uri="rtsp://192.168.1.106:8554",
            location_id=1,
            reconnect_interval_seconds=5.0,
        )
        stream_manager.add_camera(cfg)
        worker = stream_manager._workers[991]
        worker._wake_event.clear()

        # Simulate running worker sleeping in backoff
        class _AliveStub:
            def is_alive(self):
                return True

        worker._thread = _AliveStub()  # type: ignore[assignment]
        worker._stop_event.clear()
        self.assertTrue(stream_manager.start_camera(991))
        self.assertTrue(worker._wake_event.is_set())


if __name__ == "__main__":
    unittest.main(verbosity=2)
