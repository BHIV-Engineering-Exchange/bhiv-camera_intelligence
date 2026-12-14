"""
Automated Test Suite for Webcam Auto-Start, Consent, Stop/Restart Lifecycle,
Duplicate Prevention, Frame Server Delivery, and RTSP Isolation.
"""

import shutil
import sys
import tempfile
import time
import unittest
from pathlib import Path

import numpy as np
from fastapi.testclient import TestClient

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from ai_engine.client.config_client import BackendConfigClient
from ai_engine.client.persistent_dispatcher import PersistentTelemetryDispatcher
from ai_engine.service import EdgeIngestionService
from ai_engine.stream.camera_config import CameraConfig, CameraStatus
from ai_engine.stream.edge_frame_server import create_edge_frame_app


class FakeVideoCapture:
    """Thread-safe mock OpenCV VideoCapture tracking open/release calls."""

    def __init__(self, uri, registry: list):
        self.uri = uri
        self.opened = True
        self.released = False
        self.frames_read = 0
        registry.append(self)

    def isOpened(self) -> bool:
        return self.opened and not self.released

    def set(self, prop, val):
        return True

    def read(self):
        if not self.isOpened():
            return False, None
        self.frames_read += 1
        frame = np.full((240, 320, 3), (self.frames_read * 17) % 255, dtype=np.uint8)
        time.sleep(0.01)
        return True, frame

    def release(self):
        self.released = True
        self.opened = False


class TestWebcamAutoStartAndControls(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.mkdtemp(prefix="webcam_autostart_test_")
        self.prefs_path = Path(self.temp_dir) / "webcam_preferences.json"
        self.queue_db = Path(self.temp_dir) / "queue.db"
        self.created_caps: list[FakeVideoCapture] = []

    def tearDown(self):
        shutil.rmtree(self.temp_dir, ignore_errors=True)

    def _make_service(self, cameras_payload: list[dict]) -> EdgeIngestionService:
        def adapter(method, url, headers=None, json=None):
            if "/api/v1/cameras" in url:
                return {"items": cameras_payload, "total": len(cameras_payload)}
            if "/api/v1/zones" in url:
                return {"items": [], "total": 0}
            return {}

        client = BackendConfigClient(
            base_url="http://mock-backend:8000",
            request_adapter=adapter,
        )
        dispatcher = PersistentTelemetryDispatcher(
            db_path=self.queue_db,
            transport=lambda p: True,
            auto_start=False,
        )

        # Lightweight mock detector so tests do not load heavy YOLO weights repeatedly
        class NoopDetector:
            def detect_and_track(self, frame, persist=True):
                return []

        return EdgeIngestionService(
            config_client=client,
            dispatcher=dispatcher,
            detector=NoopDetector(),
            enable_face_recognition=False,
            enable_frame_server=False,
            enable_heartbeat=False,
            capture_factory=lambda uri: FakeVideoCapture(uri, self.created_caps),
            webcam_preferences_path=self.prefs_path,
        )

    def test_01_consent_required_before_webcam_auto_start_while_rtsp_starts(self):
        """Webcam does not open VideoCapture without consent, while RTSP camera auto-starts."""
        cams = [
            {
                "id": 1,
                "camera_code": "CAM-WEBCAM-01",
                "name": "Laptop Webcam",
                "location_id": 1,
                "camera_role": "general",
                "stream_type": "webcam",
                "is_active": True,
            },
            {
                "id": 2,
                "camera_code": "CAM-RTSP-01",
                "name": "Lobby RTSP",
                "location_id": 1,
                "camera_role": "entry_exit",
                "stream_type": "rtsp",
                "is_active": True,
            },
        ]
        svc = self._make_service(cams)
        try:
            svc.start(sync_config=True)
            time.sleep(0.15)

            webcam_worker = svc.stream_manager._workers[1]
            rtsp_worker = svc.stream_manager._workers[2]

            # Webcam is registered but NOT capturing without consent
            self.assertFalse(webcam_worker.is_running)
            self.assertEqual(webcam_worker.health.status, CameraStatus.STOPPED)
            self.assertIn("consent", (webcam_worker.health.last_error or "").lower())

            # RTSP camera started automatically as expected
            self.assertTrue(rtsp_worker.is_running)
            self.assertEqual(rtsp_worker.health.status, CameraStatus.ONLINE)
            self.assertEqual(len(self.created_caps), 1)
            self.assertEqual(self.created_caps[0].uri, "rtsp://localhost:8554/CAM-RTSP-01")
        finally:
            svc.stop()

    def test_02_grant_consent_auto_starts_on_subsequent_launch_and_delivers_frames(self):
        """Once consent + auto-start are enabled, subsequent Edge launches capture webcam frames automatically."""
        cams = [
            {
                "id": 1,
                "camera_code": "CAM-WEBCAM-01",
                "name": "Laptop Webcam",
                "location_id": 1,
                "camera_role": "general",
                "stream_type": "webcam",
                "is_active": True,
            }
        ]

        # Launch 1: Grant consent and enable auto-start
        svc1 = self._make_service(cams)
        try:
            svc1.start(sync_config=True)
            status = svc1.update_webcam_preferences(consent_granted=True, auto_start_enabled=True)
            self.assertTrue(status["consent_granted"])
            self.assertTrue(status["auto_start_enabled"])
            time.sleep(0.3)

            w1 = svc1.stream_manager._workers[1]
            self.assertTrue(w1.is_running)
            self.assertEqual(w1.health.status, CameraStatus.ONLINE)
            self.assertGreater(w1.health.total_frames_sampled, 0)
        finally:
            svc1.stop()

        # Verify VideoCapture was released on shutdown
        self.assertTrue(all(cap.released for cap in self.created_caps))

        # Launch 2: New service instance automatically starts webcam with zero manual dashboard action
        prev_cap_count = len(self.created_caps)
        svc2 = self._make_service(cams)
        try:
            svc2.start(sync_config=True)
            time.sleep(0.35)

            w2 = svc2.stream_manager._workers[1]
            self.assertTrue(w2.is_running)
            self.assertEqual(w2.health.status, CameraStatus.ONLINE)
            self.assertGreater(w2.health.total_frames_sampled, 0)
            self.assertEqual(len(self.created_caps), prev_cap_count + 1)
            self.assertEqual(self.created_caps[-1].uri, 0)

            # Duplicate start prevention: repeated start calls do not spawn a second capture
            svc2.start_camera_stream(1)
            svc2.stream_manager.start_camera(1)
            svc2.sync_configuration()
            time.sleep(0.1)
            self.assertEqual(len(self.created_caps), prev_cap_count + 1)

            # Verify EdgeFrameServer delivers fresh JPEG snapshot & rejects when stopped
            app = create_edge_frame_app(
                stream_manager=svc2.stream_manager,
                webcam_status_handler=svc2.get_webcam_status,
                webcam_prefs_handler=svc2.update_webcam_preferences,
                camera_start_handler=svc2.start_camera_stream,
                camera_stop_handler=svc2.stop_camera_stream,
            )
            client = TestClient(app)
            snap_resp = client.get("/internal/cameras/1/snapshot")
            self.assertEqual(snap_resp.status_code, 200)
            self.assertEqual(snap_resp.headers["content-type"], "image/jpeg")
            self.assertGreater(len(snap_resp.content), 100)
        finally:
            svc2.stop()

        self.assertTrue(self.created_caps[-1].released)

    def test_03_immediate_stop_restart_and_disable_auto_start(self):
        """Stop Camera releases VideoCapture immediately; Start resumes; disabling auto-start prevents launch start."""
        cams = [
            {
                "id": 1,
                "camera_code": "CAM-WEBCAM-01",
                "name": "Laptop Webcam",
                "location_id": 1,
                "camera_role": "general",
                "stream_type": "webcam",
                "is_active": True,
            }
        ]
        svc = self._make_service(cams)
        app = create_edge_frame_app(
            stream_manager=svc.stream_manager,
            webcam_status_handler=svc.get_webcam_status,
            webcam_prefs_handler=svc.update_webcam_preferences,
            camera_start_handler=svc.start_camera_stream,
            camera_stop_handler=svc.stop_camera_stream,
        )
        client = TestClient(app)

        try:
            svc.start(sync_config=True)
            svc.update_webcam_preferences(consent_granted=True, auto_start_enabled=True)
            time.sleep(0.3)
            first_cap = self.created_caps[-1]
            self.assertFalse(first_cap.released)

            # Stop Camera immediately via internal bridge API
            stop_resp = client.post("/internal/cameras/1/stop")
            self.assertEqual(stop_resp.status_code, 200)
            self.assertEqual(stop_resp.json()["status"], "stopped")
            self.assertTrue(first_cap.released)
            self.assertFalse(svc.stream_manager._workers[1].is_running)
            self.assertIsNone(svc.stream_manager.get_latest_frame(1))

            # Snapshot returns 503 while stopped (no stale frame leaked)
            snap_stopped = client.get("/internal/cameras/1/snapshot")
            self.assertEqual(snap_stopped.status_code, 503)

            # Start Camera resumes capture cleanly (buffer reopened)
            start_resp = client.post("/internal/cameras/1/start", json={"grant_consent": False})
            self.assertEqual(start_resp.status_code, 200)
            time.sleep(0.3)
            self.assertTrue(svc.stream_manager._workers[1].is_running)
            snap_resumed = client.get("/internal/cameras/1/snapshot")
            self.assertEqual(snap_resumed.status_code, 200)

            # Disable auto-start
            prefs_resp = client.post(
                "/internal/webcam/preferences",
                json={"auto_start_enabled": False},
            )
            self.assertEqual(prefs_resp.status_code, 200)
            self.assertFalse(prefs_resp.json()["auto_start_enabled"])
        finally:
            svc.stop()

        # Subsequent launch does not auto-start webcam when auto_start_enabled=False
        cap_count_before = len(self.created_caps)
        svc_next = self._make_service(cams)
        try:
            svc_next.start(sync_config=True)
            time.sleep(0.15)
            self.assertFalse(svc_next.stream_manager._workers[1].is_running)
            self.assertEqual(len(self.created_caps), cap_count_before)
        finally:
            svc_next.stop()


if __name__ == "__main__":
    unittest.main()
