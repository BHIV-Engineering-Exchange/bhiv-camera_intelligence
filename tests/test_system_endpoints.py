"""
Automated Tests for System Telemetry, AI Engine Bridge & Auth Password Rotation APIs.
Runs inside server/.venv with strict ID-scoped cleanup (never wipes existing database data).
"""

import sys
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

from fastapi import HTTPException
from fastapi.testclient import TestClient

PROJECT_ROOT = Path(__file__).resolve().parents[1]
SERVER_ROOT = PROJECT_ROOT / "server"
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))
if str(SERVER_ROOT) not in sys.path:
    sys.path.insert(0, str(SERVER_ROOT))

from app.main import app
from app.database.session import SessionLocal
from app.models.user import User, user_locations
from app.models.location import Location
from app.models.camera import Camera
from app.models.workstation_zone import WorkstationZone
from app.core.security import get_password_hash, create_access_token
from app.services.edge_bridge_service import edge_bridge_service


class TestSystemAndSettingsEndpoints(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.client = TestClient(app)
        cls.db = SessionLocal()
        cls.created_user_ids: list[int] = []
        cls.created_zone_ids: list[int] = []
        cls.created_cam_ids: list[int] = []
        cls.created_loc_ids: list[int] = []

        cls.loc_a = Location(name="SysAudit Loc A", address="100 A St", timezone="UTC", is_active=True)
        cls.loc_b = Location(name="SysAudit Loc B", address="200 B St", timezone="America/New_York", is_active=True)
        cls.db.add_all([cls.loc_a, cls.loc_b])
        cls.db.commit()
        cls.db.refresh(cls.loc_a)
        cls.db.refresh(cls.loc_b)
        cls.created_loc_ids.extend([cls.loc_a.id, cls.loc_b.id])

        cls.cam_a = Camera(
            camera_code="CAM-SYSAUDIT-A",
            name="SysAudit Cam A",
            location_id=cls.loc_a.id,
            camera_role="workstation",
            stream_type="rtsp",
            connection_status="online",
            is_active=True,
        )
        cls.cam_b = Camera(
            camera_code="CAM-SYSAUDIT-B",
            name="SysAudit Cam B",
            location_id=cls.loc_b.id,
            camera_role="general",
            stream_type="rtsp",
            connection_status="offline",
            is_active=True,
        )
        cls.db.add_all([cls.cam_a, cls.cam_b])
        cls.db.commit()
        cls.db.refresh(cls.cam_a)
        cls.db.refresh(cls.cam_b)
        cls.created_cam_ids.extend([cls.cam_a.id, cls.cam_b.id])

        cls.zone_a = WorkstationZone(
            location_id=cls.loc_a.id,
            camera_id=cls.cam_a.id,
            zone_code="ZONE-SYSAUDIT-A",
            name="SysAudit Zone A",
            polygon_points=[[0.2, 0.2], [0.8, 0.2], [0.8, 0.8], [0.2, 0.8]],
            inactivity_threshold_seconds=600,
            is_active=True,
        )
        cls.zone_b = WorkstationZone(
            location_id=cls.loc_b.id,
            camera_id=cls.cam_b.id,
            zone_code="ZONE-SYSAUDIT-B",
            name="SysAudit Zone B",
            polygon_points=[[0.1, 0.1], [0.9, 0.1], [0.9, 0.9], [0.1, 0.9]],
            inactivity_threshold_seconds=900,
            is_active=True,
        )
        cls.db.add_all([cls.zone_a, cls.zone_b])
        cls.db.commit()
        cls.db.refresh(cls.zone_a)
        cls.db.refresh(cls.zone_b)
        cls.created_zone_ids.extend([cls.zone_a.id, cls.zone_b.id])

        cls.viewer_user = User(
            email="sys_viewer_test@cameraintelligence.com",
            full_name="Sys Audit Viewer",
            password_hash=get_password_hash("ViewerPass123!"),
            system_role="viewer",
            is_active=True,
        )
        cls.operator_user = User(
            email="sys_operator_test@cameraintelligence.com",
            full_name="Sys Audit Operator",
            password_hash=get_password_hash("OperatorPass123!"),
            system_role="operator",
            is_active=True,
        )
        cls.db.add_all([cls.viewer_user, cls.operator_user])
        cls.db.commit()
        cls.db.refresh(cls.viewer_user)
        cls.db.refresh(cls.operator_user)
        cls.created_user_ids.extend([cls.viewer_user.id, cls.operator_user.id])

        # Scope viewer & operator strictly to Loc A
        cls.db.execute(
            user_locations.insert(),
            [
                {"user_id": cls.viewer_user.id, "location_id": cls.loc_a.id},
                {"user_id": cls.operator_user.id, "location_id": cls.loc_a.id},
            ],
        )
        cls.db.commit()

        viewer_tok, _, _ = create_access_token(subject=cls.viewer_user.id)
        operator_tok, _, _ = create_access_token(subject=cls.operator_user.id)
        cls.viewer_headers = {"Authorization": f"Bearer {viewer_tok}"}
        cls.operator_headers = {"Authorization": f"Bearer {operator_tok}"}

    @classmethod
    def tearDownClass(cls):
        cls.db.rollback()
        if cls.created_user_ids:
            cls.db.execute(
                user_locations.delete().where(user_locations.c.user_id.in_(cls.created_user_ids))
            )
        if cls.created_zone_ids:
            cls.db.query(WorkstationZone).filter(
                WorkstationZone.id.in_(cls.created_zone_ids)
            ).delete(synchronize_session=False)
        if cls.created_cam_ids:
            cls.db.query(Camera).filter(Camera.id.in_(cls.created_cam_ids)).delete(
                synchronize_session=False
            )
        if cls.created_user_ids:
            cls.db.query(User).filter(User.id.in_(cls.created_user_ids)).delete(
                synchronize_session=False
            )
        if cls.created_loc_ids:
            cls.db.query(Location).filter(Location.id.in_(cls.created_loc_ids)).delete(
                synchronize_session=False
            )
        cls.db.commit()
        cls.db.close()

    def test_01_ai_engine_status_online_scoped_and_sanitized(self):
        mock_edge_payload = {
            "status": "healthy",
            "service_status": "running",
            "uptime_seconds": 125.5,
            "camera_count": 2,
            "online_count": 1,
            "active_viewers": {str(self.cam_a.id): 2, str(self.cam_b.id): 1},
            "hardware": {
                "cuda_available": True,
                "cuda_enabled": True,
                "device_name": "NVIDIA GeForce RTX 3080",
                "vram_total_mb": 10240.0,
                "vram_allocated_mb": 1450.2,
                "sampling_fps": 5.0,
                "models": {
                    "yolo_loaded": True,
                    "face_recognition_enabled": True,
                    "face_loaded": True,
                    "reid_loaded": True,
                },
            },
            "pipeline": {
                "total_frames_processed": 420,
                "total_persons_detected": 15,
                "total_events_generated": 4,
                "avg_inference_latency_ms": 18.4,
                "enrolled_templates": 3,
            },
            "telemetry_dispatcher": {
                "queue_size": 0,
                "total_enqueued": 4,
                "total_dispatched": 4,
                "total_retried": 0,
                "total_dropped": 0,
                "consecutive_failures": 0,
                "is_connected": True,
                "queue_db_path": "C:\\secret_internal_dir\\telemetry_queue.db",
            },
            "cameras": [
                {
                    "camera_id": self.cam_a.id,
                    "camera_code": self.cam_a.camera_code,
                    "status": "online",
                    "fps_captured": 24.0,
                    "stream_uri": "rtsp://admin:supersecret@192.168.1.10:554/stream1",
                },
                {
                    "camera_id": self.cam_b.id,
                    "camera_code": self.cam_b.camera_code,
                    "status": "offline",
                    "fps_captured": 0.0,
                },
            ],
            "workstations": [
                {"zone_id": self.zone_a.id, "zone_code": self.zone_a.zone_code, "occupied": True},
                {"zone_id": self.zone_b.id, "zone_code": self.zone_b.zone_code, "occupied": False},
            ],
        }

        with patch.object(
            edge_bridge_service, "get_edge_health", new=AsyncMock(return_value=mock_edge_payload)
        ):
            resp = self.client.get("/api/v1/system/ai-engine/status", headers=self.viewer_headers)

        self.assertEqual(resp.status_code, 200, resp.text)
        body = resp.json()
        self.assertTrue(body["edge_online"])
        self.assertTrue(body["database_summary"]["database_healthy"])
        # Viewer is scoped only to Loc A -> 1 camera, 1 zone
        self.assertEqual(body["database_summary"]["cameras_total"], 1)
        self.assertEqual(body["database_summary"]["zones_total"], 1)

        telem = body["edge_telemetry"]
        self.assertEqual(len(telem["cameras"]), 1)
        self.assertEqual(telem["cameras"][0]["camera_id"], self.cam_a.id)
        self.assertNotIn("supersecret", str(telem))
        self.assertEqual(len(telem["workstations"]), 1)
        self.assertEqual(telem["workstations"][0]["zone_id"], self.zone_a.id)
        self.assertEqual(telem["telemetry_dispatcher"]["queue_db_name"], "telemetry_queue.db")
        self.assertNotIn("secret_internal_dir", str(telem))

    def test_02_ai_engine_status_offline_honest_fallback(self):
        with patch.object(
            edge_bridge_service,
            "get_edge_health",
            new=AsyncMock(return_value={"status": "unreachable", "error": "Connection refused"}),
        ):
            resp = self.client.get("/api/v1/system/ai-engine/status", headers=self.viewer_headers)

        self.assertEqual(resp.status_code, 200, resp.text)
        body = resp.json()
        self.assertFalse(body["edge_online"])
        self.assertEqual(body["edge_telemetry"]["status"], "unreachable")
        self.assertTrue(body["database_summary"]["database_healthy"])

    def test_03_ai_engine_sync_rbac_and_offline_handling(self):
        # Viewer forbidden from triggering sync
        resp_viewer = self.client.post("/api/v1/system/ai-engine/sync", headers=self.viewer_headers)
        self.assertEqual(resp_viewer.status_code, 403)

        # Operator succeeds when Edge responds
        with patch.object(
            edge_bridge_service,
            "trigger_sync",
            new=AsyncMock(
                return_value={
                    "status": "success",
                    "message": "Synced cleanly",
                    "cameras_synced": 2,
                    "zones_synced": 1,
                    "templates_synced": 4,
                }
            ),
        ):
            resp_ok = self.client.post("/api/v1/system/ai-engine/sync", headers=self.operator_headers)
        self.assertEqual(resp_ok.status_code, 200, resp_ok.text)
        self.assertEqual(resp_ok.json()["cameras_synced"], 2)

        # Operator receives 503 if Edge is offline
        with patch.object(
            edge_bridge_service, "trigger_sync", new=AsyncMock(return_value=None)
        ):
            resp_off = self.client.post("/api/v1/system/ai-engine/sync", headers=self.operator_headers)
        self.assertEqual(resp_off.status_code, 503)

    def test_04_system_info_sanitized_and_location_scoped(self):
        resp = self.client.get("/api/v1/system/info", headers=self.viewer_headers)
        self.assertEqual(resp.status_code, 200, resp.text)
        data = resp.json()
        self.assertTrue(data["database_healthy"])
        self.assertNotIn("password", resp.text.lower())
        self.assertNotIn("secret_key", resp.text.lower())
        loc_ids = [loc["id"] for loc in data["authorized_locations"]]
        self.assertEqual(loc_ids, [self.loc_a.id])

    def test_05_change_password_validation_and_rotation(self):
        # Wrong current password rejected
        bad_curr = self.client.post(
            "/api/v1/auth/change-password",
            json={"current_password": "WrongPassword!", "new_password": "NewSecurePassword1!"},
            headers=self.viewer_headers,
        )
        self.assertEqual(bad_curr.status_code, 400)

        # Reusing current password rejected
        same_pw = self.client.post(
            "/api/v1/auth/change-password",
            json={"current_password": "ViewerPass123!", "new_password": "ViewerPass123!"},
            headers=self.viewer_headers,
        )
        self.assertEqual(same_pw.status_code, 400)

        # Valid password update succeeds and new password works on /login
        ok_resp = self.client.post(
            "/api/v1/auth/change-password",
            json={"current_password": "ViewerPass123!", "new_password": "RotatedPass456!"},
            headers=self.viewer_headers,
        )
        self.assertEqual(ok_resp.status_code, 200, ok_resp.text)

        login_resp = self.client.post(
            "/api/v1/auth/login",
            json={"email": self.viewer_user.email, "password": "RotatedPass456!"},
        )
        self.assertEqual(login_resp.status_code, 200, login_resp.text)


if __name__ == "__main__":
    unittest.main(verbosity=2)
