"""
Phase 5 Verification Suite (Backend + Live Edge Bridge + Isolated PostgreSQL DB):
Verifies genuine multipart portrait enrollment via FastAPI -> EdgeFrameServer (127.0.0.1:8001),
PostgreSQL persistence in camera_intelligence_test, edge-sync delivery, rejection of non-face portraits,
detection/recognition event persistence, and workstation presence session lifecycle.
"""

import sys
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

PROJECT_ROOT = Path(__file__).resolve().parents[1]
SERVER_ROOT = PROJECT_ROOT / "server"
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))
if str(SERVER_ROOT) not in sys.path:
    sys.path.insert(0, str(SERVER_ROOT))

from app.core.security import create_access_token
from app.main import app as fastapi_app
from app.models.camera import Camera
from app.models.detection_event import DetectionEvent
from app.models.employee import Employee
from app.models.location import Location
from app.models.presence_session import PresenceSession
from app.models.workstation_zone import WorkstationZone
from tests.isolated_test_db import (
    cleanup_test_face_enrollment_records,
    ensure_test_super_admin,
    get_isolated_test_session,
    override_app_db,
    restore_app_db,
)


DATASET_DIR = PROJECT_ROOT / "ai_engine" / "datasets" / "face_recognition"
EMP1_ENROLL_IMG = DATASET_DIR / "employee_001" / "face_01.jpg"
EMP1_ANGLE2_IMG = DATASET_DIR / "employee_001" / "face_02.jpg"
SAMPLE_FACE_IMG = PROJECT_ROOT / "tests" / "sample_face.jpg"


class TestCompleteBackendEnrollmentAndEventsAudit(unittest.TestCase):
    def setUp(self) -> None:
        override_app_db(fastapi_app)
        self.db = get_isolated_test_session()
        self.client = TestClient(fastapi_app)
        self.admin = ensure_test_super_admin(self.db)
        token, _, _ = create_access_token(
            subject=str(self.admin.id),
            extra_claims={"email": self.admin.email, "role": self.admin.system_role},
        )
        self.headers = {"Authorization": f"Bearer {token}"}
        self.created_loc_ids: list[int] = []
        self.created_emp_ids: list[int] = []
        self.created_cam_ids: list[int] = []
        self.created_zone_ids: list[int] = []

    def tearDown(self) -> None:
        for zid in self.created_zone_ids:
            self.db.query(DetectionEvent).filter(DetectionEvent.workstation_zone_id == zid).delete(synchronize_session=False)
            self.db.query(PresenceSession).filter(PresenceSession.workstation_zone_id == zid).delete(synchronize_session=False)
            self.db.query(WorkstationZone).filter(WorkstationZone.id == zid).delete(synchronize_session=False)
        for cid in self.created_cam_ids:
            self.db.query(DetectionEvent).filter(DetectionEvent.camera_id == cid).delete(synchronize_session=False)
            self.db.query(Camera).filter(Camera.id == cid).delete(synchronize_session=False)
        self.db.commit()
        cleanup_test_face_enrollment_records(
            self.db,
            employee_ids=self.created_emp_ids or None,
            location_ids=self.created_loc_ids or None,
        )
        self.db.close()
        restore_app_db(fastapi_app)

    def test_01_live_bridge_image_upload_enrollment_and_edge_sync(self) -> None:
        loc = Location(name="Audit Bridge Lab", timezone="Asia/Kolkata", is_active=True)
        self.db.add(loc)
        self.db.commit()
        self.db.refresh(loc)
        self.created_loc_ids.append(loc.id)

        emp = Employee(
            employee_code="EMP-BRG-001",
            full_name="Bridge Enrollment Employee",
            location_id=loc.id,
            is_active=True,
            enrollment_status="pending",
        )
        self.db.add(emp)
        self.db.commit()
        self.db.refresh(emp)
        self.created_emp_ids.append(emp.id)

        # Invalid image payload must return 400
        bad = self.client.post(
            f"/api/v1/employees/{emp.id}/face-enrollments/upload",
            headers=self.headers,
            files={"file": ("not_an_image.jpg", b"not-a-valid-jpeg", "image/jpeg")},
            data={"is_template": "true", "sample_count": "1", "is_active": "true"},
        )
        self.assertEqual(bad.status_code, 400, bad.text)

        # Genuine portrait photo -> live Edge (127.0.0.1:8001) RetinaFace + AuraFace extraction -> PostgreSQL
        img_bytes = EMP1_ENROLL_IMG.read_bytes()
        resp = self.client.post(
            f"/api/v1/employees/{emp.id}/face-enrollments/upload",
            headers=self.headers,
            files={"file": ("face_01.jpg", img_bytes, "image/jpeg")},
            data={"is_template": "true", "sample_count": "1", "is_active": "true"},
        )
        self.assertEqual(resp.status_code, 201, resp.text)
        body = resp.json()
        self.assertEqual(body["employee_id"], emp.id)
        self.assertEqual(body["embedding_dim"], 512)
        self.assertEqual(body["model_name"], "auraface_v1_glintr100")
        self.assertGreater(body["quality_score"], 0.9)

        # Verify employee transitioned to enrolled
        self.db.expire_all()
        emp_refreshed = self.db.query(Employee).filter(Employee.id == emp.id).first()
        self.assertEqual(emp_refreshed.enrollment_status, "enrolled")

        # Verify edge-sync returns the freshly enrolled template (and 512 floats)
        sync_resp = self.client.get("/api/v1/face-enrollments/edge-sync", headers=self.headers)
        self.assertEqual(sync_resp.status_code, 200)
        templates = sync_resp.json()["items"]
        matching = [t for t in templates if int(t["employee_id"]) == emp.id]
        self.assertEqual(len(matching), 1)
        self.assertEqual(len(matching[0]["embedding"]), 512)

    def test_02_detection_event_and_workstation_presence_persistence(self) -> None:
        loc = Location(name="Audit Event Lab", timezone="Asia/Kolkata", is_active=True)
        self.db.add(loc)
        self.db.commit()
        self.db.refresh(loc)
        self.created_loc_ids.append(loc.id)

        cam = Camera(
            location_id=loc.id,
            name="Audit Event Cam",
            camera_code="CAM-AUDIT-EVT",
            camera_role="workstation",
            stream_type="webcam",
            stream_secret_ref="0",
            is_active=True,
            connection_status="online",
        )
        emp = Employee(
            employee_code="EMP-EVT-001",
            full_name="Event Lifecycle Employee",
            location_id=loc.id,
            is_active=True,
            enrollment_status="enrolled",
        )
        self.db.add_all([cam, emp])
        self.db.commit()
        self.db.refresh(cam)
        self.db.refresh(emp)
        self.created_cam_ids.append(cam.id)
        self.created_emp_ids.append(emp.id)

        zone = WorkstationZone(
            location_id=loc.id,
            camera_id=cam.id,
            name="Audit Desk 1",
            zone_code="DESK-EVT-1",
            assigned_employee_id=emp.id,
            polygon_points=[[0.1, 0.1], [0.9, 0.1], [0.9, 0.9], [0.1, 0.9]],
            inactivity_threshold_seconds=60,
            is_active=True,
        )
        self.db.add(zone)
        self.db.commit()
        self.db.refresh(zone)
        self.created_zone_ids.append(zone.id)

        # Persist employee_recognized event
        r_rec = self.client.post(
            "/api/v1/events",
            headers=self.headers,
            json={
                "camera_id": cam.id,
                "location_id": loc.id,
                "event_type": "employee_recognized",
                "confidence": 0.92,
                "employee_id": emp.id,
                "tracker_id": f"cam{cam.id}_trk_1",
                "metadata_json": {"bbox": [100, 80, 300, 420], "frame_width": 640, "frame_height": 480},
            },
        )
        self.assertEqual(r_rec.status_code, 201, r_rec.text)
        self.assertEqual(r_rec.json()["employee_id"], emp.id)

        # Persist workstation_active -> opens PresenceSession
        r_act = self.client.post(
            "/api/v1/events",
            headers=self.headers,
            json={
                "camera_id": cam.id,
                "location_id": loc.id,
                "event_type": "workstation_active",
                "confidence": 0.96,
                "employee_id": emp.id,
                "workstation_zone_id": zone.id,
                "occurred_at": "2026-12-09T09:00:00+00:00",
                "metadata_json": {"current_state": "active"},
            },
        )
        self.assertEqual(r_act.status_code, 201, r_act.text)
        sess_id = r_act.json()["presence_session_id"]
        self.assertIsNotNone(sess_id)

        # Persist workstation_idle departure -> closes PresenceSession cleanly
        r_dep = self.client.post(
            "/api/v1/events",
            headers=self.headers,
            json={
                "camera_id": cam.id,
                "location_id": loc.id,
                "event_type": "workstation_idle",
                "confidence": 1.0,
                "employee_id": emp.id,
                "workstation_zone_id": zone.id,
                "occurred_at": "2026-12-09T09:02:00+00:00",
                "metadata_json": {"action": "exit", "current_state": "vacant", "is_departure": True},
            },
        )
        self.assertEqual(r_dep.status_code, 201, r_dep.text)

        self.db.expire_all()
        sess = self.db.query(PresenceSession).filter(PresenceSession.id == sess_id).first()
        self.assertEqual(sess.status, "closed")
        self.assertIsNotNone(sess.ended_at)
        self.assertEqual(sess.active_seconds, 120)

    def test_03_multi_angle_upload_and_employee_name_edge_sync(self) -> None:
        loc = Location(name="Audit MultiAngle Lab", timezone="Asia/Kolkata", is_active=True)
        self.db.add(loc)
        self.db.commit()
        self.db.refresh(loc)
        self.created_loc_ids.append(loc.id)

        emp = Employee(
            employee_code="EMP-MULTI-001",
            full_name="Multi Angle Employee",
            location_id=loc.id,
            is_active=True,
            enrollment_status="pending",
        )
        self.db.add(emp)
        self.db.commit()
        self.db.refresh(emp)
        self.created_emp_ids.append(emp.id)

        resp = self.client.post(
            f"/api/v1/employees/{emp.id}/face-enrollments/upload",
            headers=self.headers,
            files=[
                ("files", ("face_01.jpg", EMP1_ENROLL_IMG.read_bytes(), "image/jpeg")),
                ("files", ("face_02.jpg", EMP1_ANGLE2_IMG.read_bytes(), "image/jpeg")),
            ],
            data={"is_template": "true", "sample_count": "1", "is_active": "true"},
        )
        self.assertEqual(resp.status_code, 201, resp.text)
        body = resp.json()
        self.assertEqual(body["sample_count"], 2)
        self.assertEqual(body["embedding_dim"], 512)

        sync_resp = self.client.get("/api/v1/face-enrollments/edge-sync", headers=self.headers)
        self.assertEqual(sync_resp.status_code, 200)
        matching = [t for t in sync_resp.json()["items"] if int(t["employee_id"]) == emp.id]
        self.assertEqual(len(matching), 1)
        self.assertEqual(matching[0]["employee_name"], "Multi Angle Employee")


if __name__ == "__main__":
    unittest.main(verbosity=2)
