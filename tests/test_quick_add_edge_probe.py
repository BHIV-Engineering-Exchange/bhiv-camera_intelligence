"""
AI Engine / Edge Frame Server Automated Tests for Unified Quick Add Camera
Runs inside ai_engine/.venv:
- BackendConfigClient.resolve_stream_uri for multi-index webcams & clean RTSP/ONVIF URLs
- EdgeFrameServer POST /internal/cameras/test-connection (success, failure, invalid, secret masking)
- EdgeFrameServer POST /internal/cameras/{id}/start runtime stream_uri override
- EdgeIngestionService dynamic URI update on sync_configuration
"""

import os
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np
from fastapi.testclient import TestClient

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from ai_engine.client.config_client import BackendConfigClient
from ai_engine.service import EdgeIngestionService, ServiceStatus
from ai_engine.stream.camera_config import CameraConfig
from ai_engine.stream.edge_frame_server import create_edge_frame_app
from ai_engine.stream.stream_manager import CameraStreamManager


class _FakeVideoCapture:
    def __init__(self, target, succeed=True, frame_ok=True):
        self.target = target
        self.succeed = succeed
        self.frame_ok = frame_ok
        self.released = False

    def set(self, prop, val):
        return True

    def isOpened(self):
        return self.succeed

    def read(self):
        if not self.frame_ok:
            return False, None
        return True, np.zeros((480, 640, 3), dtype=np.uint8)

    def release(self):
        self.released = True


class TestQuickAddEdgeProbe(unittest.TestCase):
    def test_01_resolve_stream_uri_supports_webcam_indices_and_clean_urls(self):
        client = BackendConfigClient()

        # Custom webcam index without needing env vars
        self.assertEqual(
            client.resolve_stream_uri("2", {"camera_code": "CAM-WEBCAM-2", "stream_type": "webcam"}),
            "2",
        )
        self.assertEqual(
            client.resolve_stream_uri(None, {"camera_code": "CAM-WEBCAM-0", "stream_type": "webcam"}),
            "0",
        )

        # Clean non-credential RTSP / ONVIF URL resolves directly when no env var shadows it
        self.assertEqual(
            client.resolve_stream_uri(
                "rtsp://192.168.1.106:8554",
                {"camera_code": "CAM-AND-1", "stream_type": "rtsp"},
            ),
            "rtsp://192.168.1.106:8554",
        )
        self.assertEqual(
            client.resolve_stream_uri(
                "rtsp://192.168.1.60:554/stream1",
                {"camera_code": "CAM-ONV-1", "stream_type": "onvif"},
            ),
            "rtsp://192.168.1.60:554/stream1",
        )

        # Env var still takes precedence over literal fallback
        os.environ["CAM_ENV_FIRST"] = "rtsp://env-override:554/live"
        try:
            self.assertEqual(
                client.resolve_stream_uri(
                    "CAM_ENV_FIRST",
                    {"camera_code": "CAM-ENV", "stream_type": "rtsp"},
                ),
                "rtsp://env-override:554/live",
            )
        finally:
            os.environ.pop("CAM_ENV_FIRST", None)

    def test_02_edge_frame_server_test_connection_probe(self):
        mgr = CameraStreamManager()
        app = create_edge_frame_app(stream_manager=mgr)
        client = TestClient(app)

        with patch(
            "ai_engine.stream.edge_frame_server.cv2.VideoCapture",
            return_value=_FakeVideoCapture(0, succeed=True, frame_ok=True),
        ):
            ok_resp = client.post(
                "/internal/cameras/test-connection",
                json={
                    "camera_type": "rtsp",
                    "stream_uri": "rtsp://admin:pass123@192.168.1.50:554/live",
                },
            )
        self.assertEqual(ok_resp.status_code, 200)
        body = ok_resp.json()
        self.assertTrue(body["connected"])
        self.assertEqual(body["resolution"], "640x480")
        self.assertNotIn("pass123", body["safe_uri"])
        self.assertIn("***@", body["safe_uri"])

        with patch(
            "ai_engine.stream.edge_frame_server.cv2.VideoCapture",
            return_value=_FakeVideoCapture(2, succeed=False),
        ):
            fail_resp = client.post(
                "/internal/cameras/test-connection",
                json={"camera_type": "webcam", "webcam_index": 2},
            )
        self.assertEqual(fail_resp.status_code, 200)
        self.assertFalse(fail_resp.json()["connected"])
        self.assertEqual(fail_resp.json()["status"], "offline")

        bad_resp = client.post(
            "/internal/cameras/test-connection",
            json={"camera_type": "webcam", "webcam_index": -1},
        )
        self.assertEqual(bad_resp.status_code, 200)
        self.assertFalse(bad_resp.json()["connected"])
        self.assertEqual(bad_resp.json()["status"], "invalid")

    def test_03_edge_service_runtime_stream_uri_override_and_sync_update(self):
        class _DummyDetector:
            def detect_and_track(self, frame, persist=True, camera_id=None):
                return []

        class _FakeConfigClient:
            auth_token = "tok"
            last_employee_names = {}

            def __init__(self):
                self.uri = "rtsp://initial:554/stream"

            def sync_all(self, location_id=None):
                return (
                    [
                        CameraConfig(
                            camera_id=901,
                            camera_code="CAM-SYNC-901",
                            name="Sync Test",
                            stream_uri=self.uri,
                            location_id=1,
                            stream_type="rtsp",
                            is_active=True,
                        )
                    ],
                    [],
                )

            def fetch_face_templates(self, location_id=None):
                return {}

        fake_client = _FakeConfigClient()
        svc = EdgeIngestionService(
            config_client=fake_client,
            detector=_DummyDetector(),
            enable_face_recognition=False,
            enable_frame_server=False,
            enable_heartbeat=False,
            capture_factory=lambda uri: _FakeVideoCapture(uri, succeed=True),
        )
        svc.status = ServiceStatus.RUNNING
        svc.sync_configuration()
        self.assertEqual(svc.stream_manager._workers[901].config.stream_uri, "rtsp://initial:554/stream")

        # Updating URI via backend config updates existing worker URI dynamically
        fake_client.uri = "rtsp://updated:554/stream"
        svc.sync_configuration()
        self.assertEqual(svc.stream_manager._workers[901].config.stream_uri, "rtsp://updated:554/stream")

        # Starting with explicit transient runtime stream_uri overrides & persists in memory across sync
        res = svc.start_camera_stream(901, stream_uri="rtsp://runtime:554/live")
        self.assertEqual(res["status"], "started")
        self.assertEqual(svc.stream_manager._workers[901].config.stream_uri, "rtsp://runtime:554/live")

        svc.sync_configuration()
        self.assertEqual(svc.stream_manager._workers[901].config.stream_uri, "rtsp://runtime:554/live")
        svc.stream_manager.stop_all()


if __name__ == "__main__":
    unittest.main()
