"""
Comprehensive Automated Test Suite for DVR/NVR Device Management APIs
Task 3 Verification

Covers:
1. Create a valid DVR device.
2. Reject invalid vendor profile.
3. Reject invalid ports.
4. Reject invalid channel count.
5. Reject duplicate device_code.
6. Retrieve a DVR device.
7. Return 404 for nonexistent DVR.
8. List DVR devices.
9. Filter by location.
10. Update DVR device.
11. Partial update preserves unspecified fields.
12. Deactivate DVR device.
13. Reactivate DVR device.
14. Prevent unsafe deletion when cameras are associated.
15. Reject unauthorized access.
16. Verify credential references and secrets are not exposed.
17. Confirm existing camera APIs still work.
"""

import sys
import unittest
from pathlib import Path
from pydantic import ValidationError
from fastapi import HTTPException, status

# Add server directory to sys.path
PROJECT_ROOT = Path(__file__).resolve().parents[1]
SERVER_ROOT = PROJECT_ROOT / "server"

if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))
if str(SERVER_ROOT) not in sys.path:
    sys.path.insert(0, str(SERVER_ROOT))

from app.database.session import SessionLocal
from app.models.user import User, user_locations
from app.models.location import Location
from app.models.camera import Camera
from app.models.dvr_device import DVRDevice
from app.core.security import get_password_hash

from app.schemas.dvr_device import (
    DVRDeviceCreate,
    DVRDeviceUpdate,
    DVRDeviceStatusUpdate,
    DVRDeviceResponse,
)
from app.schemas.camera import CameraCreate

from app.api.v1.endpoints.dvr_devices import (
    list_dvr_devices as list_dvr_devices_ep,
    create_dvr_device as create_dvr_device_ep,
    get_dvr_device as get_dvr_device_ep,
    update_dvr_device as update_dvr_device_ep,
    set_dvr_device_status as set_dvr_device_status_ep,
    delete_dvr_device as delete_dvr_device_ep,
)
from app.api.v1.endpoints.cameras import (
    create_camera as create_camera_ep,
    list_cameras as list_cameras_ep,
    get_camera as get_camera_ep,
)


class TestDVRDeviceAPIs(unittest.TestCase):
    @classmethod
    def _cleanup_test_data(cls, db):
        loc_names = ["DVR API Facility Alpha", "DVR API Facility Beta"]
        locs = db.query(Location).filter(Location.name.in_(loc_names)).all()
        loc_ids = [l.id for l in locs]
        if loc_ids:
            db.query(Camera).filter(Camera.location_id.in_(loc_ids)).delete(synchronize_session=False)
            db.query(DVRDevice).filter(DVRDevice.location_id.in_(loc_ids)).delete(synchronize_session=False)
            db.commit()

            test_user_emails = [
                "admin.dvra@test.internal",
                "admin.dvrb@test.internal",
                "viewer.dvra@test.internal",
            ]
            users = db.query(User).filter(User.email.in_(test_user_emails)).all()
            for u in users:
                db.execute(user_locations.delete().where(user_locations.c.user_id == u.id))
                db.delete(u)
            db.commit()

            for l in locs:
                db.delete(l)
            db.commit()

    @classmethod
    def setUpClass(cls):
        cls.db = SessionLocal()
        cls._cleanup_test_data(cls.db)

        # 1. Super Admin
        cls.super_admin = cls.db.query(User).filter(User.email == "admin@cameraintelligence.com").first()
        assert cls.super_admin is not None, "Bootstrap super_admin not found in database!"

        # 2. Locations
        cls.loc_a = Location(
            name="DVR API Facility Alpha",
            address="100 NVR Blvd, Sector 1",
            timezone="UTC",
            is_active=True,
        )
        cls.loc_b = Location(
            name="DVR API Facility Beta",
            address="200 NVR Blvd, Sector 2",
            timezone="UTC",
            is_active=True,
        )
        cls.db.add_all([cls.loc_a, cls.loc_b])
        cls.db.commit()
        cls.db.refresh(cls.loc_a)
        cls.db.refresh(cls.loc_b)

        hashed_pw = get_password_hash("TestPassword123!")

        # 3. Users
        cls.loc_admin_a = User(
            email="admin.dvra@test.internal",
            full_name="Location A DVR Admin",
            password_hash=hashed_pw,
            system_role="location_admin",
            is_active=True,
        )
        cls.loc_admin_b = User(
            email="admin.dvrb@test.internal",
            full_name="Location B DVR Admin",
            password_hash=hashed_pw,
            system_role="location_admin",
            is_active=True,
        )
        cls.viewer_a = User(
            email="viewer.dvra@test.internal",
            full_name="Location A Viewer",
            password_hash=hashed_pw,
            system_role="viewer",
            is_active=True,
        )
        cls.db.add_all([cls.loc_admin_a, cls.loc_admin_b, cls.viewer_a])
        cls.db.commit()
        for u in [cls.loc_admin_a, cls.loc_admin_b, cls.viewer_a]:
            cls.db.refresh(u)

        # Assign user locations
        cls.db.execute(
            user_locations.insert().values(
                [
                    {"user_id": cls.loc_admin_a.id, "location_id": cls.loc_a.id},
                    {"user_id": cls.loc_admin_b.id, "location_id": cls.loc_b.id},
                    {"user_id": cls.viewer_a.id, "location_id": cls.loc_a.id},
                ]
            )
        )
        cls.db.commit()

    @classmethod
    def tearDownClass(cls):
        cls._cleanup_test_data(cls.db)
        cls.db.close()

    def setUp(self):
        self.db.rollback()

    def test_01_create_valid_dvr_device(self):
        """1. Verify creating a valid DVR device returns HTTP 201 response."""
        data = DVRDeviceCreate(
            location_id=self.loc_a.id,
            device_code="DVR-API-01",
            name="Main Entrance Hikvision NVR",
            vendor_profile="hikvision",
            host="192.168.1.50",
            rtsp_port=554,
            http_port=80,
            credential_secret_ref="vault:dvr_main_pass",
            channel_count=16,
            substream_enabled=True,
            is_active=True,
        )

        res = create_dvr_device_ep(data=data, current_user=self.loc_admin_a, db=self.db)
        self.assertIsInstance(res, DVRDeviceResponse)
        self.assertEqual(res.device_code, "DVR-API-01")
        self.assertEqual(res.vendor_profile, "hikvision")
        self.assertEqual(res.channel_count, 16)
        self.assertEqual(res.camera_count, 0)
        self.assertEqual(res.location_name, "DVR API Facility Alpha")
        self.assertTrue(res.is_active)

    def test_02_reject_invalid_vendor_profile(self):
        """2. Verify rejecting unsupported vendor profile in Pydantic schema."""
        with self.assertRaises(ValidationError) as ctx:
            DVRDeviceCreate(
                location_id=self.loc_a.id,
                device_code="DVR-FAIL-VENDOR",
                name="Unsupported Vendor DVR",
                vendor_profile="unknown_brand_xyz",
                host="192.168.1.51",
                channel_count=8,
            )
        self.assertIn("vendor_profile", str(ctx.exception))

    def test_03_reject_invalid_ports(self):
        """3. Verify rejecting invalid port numbers (0 or > 65535)."""
        # rtsp_port = 0
        with self.assertRaises(ValidationError):
            DVRDeviceCreate(
                location_id=self.loc_a.id,
                device_code="DVR-FAIL-PORT-0",
                name="Bad Port DVR",
                host="192.168.1.52",
                rtsp_port=0,
                channel_count=8,
            )

        # rtsp_port = 70000
        with self.assertRaises(ValidationError):
            DVRDeviceCreate(
                location_id=self.loc_a.id,
                device_code="DVR-FAIL-PORT-HIGH",
                name="Bad Port DVR",
                host="192.168.1.52",
                rtsp_port=70000,
                channel_count=8,
            )

        # http_port = 70000
        with self.assertRaises(ValidationError):
            DVRDeviceCreate(
                location_id=self.loc_a.id,
                device_code="DVR-FAIL-HTTP-PORT",
                name="Bad Port DVR",
                host="192.168.1.52",
                http_port=70000,
                channel_count=8,
            )

    def test_04_reject_invalid_channel_count(self):
        """4. Verify rejecting invalid channel counts (0 or > 128)."""
        # channel_count = 0
        with self.assertRaises(ValidationError):
            DVRDeviceCreate(
                location_id=self.loc_a.id,
                device_code="DVR-FAIL-CHAN-0",
                name="Zero Channel DVR",
                host="192.168.1.53",
                channel_count=0,
            )

        # channel_count = 129
        with self.assertRaises(ValidationError):
            DVRDeviceCreate(
                location_id=self.loc_a.id,
                device_code="DVR-FAIL-CHAN-129",
                name="Oversized Channel DVR",
                host="192.168.1.53",
                channel_count=129,
            )

    def test_05_reject_duplicate_device_code(self):
        """5. Verify duplicate device_code returns HTTP 409 Conflict."""
        data1 = DVRDeviceCreate(
            location_id=self.loc_a.id,
            device_code="DVR-DUP-CHECK",
            name="Original DVR",
            host="192.168.1.54",
            channel_count=4,
        )
        create_dvr_device_ep(data=data1, current_user=self.loc_admin_a, db=self.db)

        # Duplicate attempt (case-insensitive)
        data2 = DVRDeviceCreate(
            location_id=self.loc_a.id,
            device_code="dvr-dup-check",
            name="Duplicate DVR",
            host="192.168.1.55",
            channel_count=4,
        )
        with self.assertRaises(HTTPException) as ctx:
            create_dvr_device_ep(data=data2, current_user=self.loc_admin_a, db=self.db)
        self.assertEqual(ctx.exception.status_code, status.HTTP_409_CONFLICT)

    def test_06_retrieve_dvr_device(self):
        """6. Verify retrieving a DVR device by ID."""
        data = DVRDeviceCreate(
            location_id=self.loc_a.id,
            device_code="DVR-GET-TEST",
            name="Retrieve Test DVR",
            vendor_profile="dahua",
            host="192.168.1.56",
            channel_count=8,
        )
        created = create_dvr_device_ep(data=data, current_user=self.loc_admin_a, db=self.db)

        retrieved = get_dvr_device_ep(dvr_id=created.id, current_user=self.viewer_a, db=self.db)
        self.assertEqual(retrieved.id, created.id)
        self.assertEqual(retrieved.device_code, "DVR-GET-TEST")
        self.assertEqual(retrieved.vendor_profile, "dahua")

    def test_07_return_404_nonexistent_dvr(self):
        """7. Verify returning HTTP 404 for nonexistent DVR device."""
        with self.assertRaises(HTTPException) as ctx:
            get_dvr_device_ep(dvr_id=999999, current_user=self.viewer_a, db=self.db)
        self.assertEqual(ctx.exception.status_code, status.HTTP_404_NOT_FOUND)

    def test_08_list_dvr_devices(self):
        """8. Verify listing DVR devices with pagination."""
        res = list_dvr_devices_ep(current_user=self.viewer_a, db=self.db, page=1, size=10)
        self.assertGreaterEqual(res.total, 1)
        self.assertGreaterEqual(len(res.items), 1)
        self.assertEqual(res.page, 1)
        self.assertEqual(res.size, 10)

    def test_09_filter_by_location(self):
        """9. Verify location filter scopes list results accurately."""
        # Create one in loc_b
        data_b = DVRDeviceCreate(
            location_id=self.loc_b.id,
            device_code="DVR-LOC-B-TEST",
            name="Location B DVR",
            host="192.168.2.50",
            channel_count=4,
        )
        create_dvr_device_ep(data=data_b, current_user=self.loc_admin_b, db=self.db)

        # Super admin views location A
        res_a = list_dvr_devices_ep(current_user=self.super_admin, db=self.db, location_id=self.loc_a.id)
        self.assertTrue(all(item.location_id == self.loc_a.id for item in res_a.items))

        # Super admin views location B
        res_b = list_dvr_devices_ep(current_user=self.super_admin, db=self.db, location_id=self.loc_b.id)
        self.assertTrue(all(item.location_id == self.loc_b.id for item in res_b.items))

    def test_10_update_dvr_device(self):
        """10. Verify updating DVR device attributes."""
        data = DVRDeviceCreate(
            location_id=self.loc_a.id,
            device_code="DVR-UPDATE-TEST",
            name="Before Update DVR",
            host="192.168.1.60",
            rtsp_port=554,
            channel_count=4,
        )
        created = create_dvr_device_ep(data=data, current_user=self.loc_admin_a, db=self.db)

        update_data = DVRDeviceUpdate(
            name="After Update DVR",
            host="192.168.1.65",
            rtsp_port=8554,
            channel_count=8,
            substream_enabled=False,
        )
        updated = update_dvr_device_ep(dvr_id=created.id, data=update_data, current_user=self.loc_admin_a, db=self.db)
        self.assertEqual(updated.name, "After Update DVR")
        self.assertEqual(updated.host, "192.168.1.65")
        self.assertEqual(updated.rtsp_port, 8554)
        self.assertEqual(updated.channel_count, 8)
        self.assertFalse(updated.substream_enabled)

    def test_11_partial_update_preserves_unspecified_fields(self):
        """11. Verify partial update preserves unspecified fields without resetting to defaults."""
        data = DVRDeviceCreate(
            location_id=self.loc_a.id,
            device_code="DVR-PARTIAL-TEST",
            name="Partial Target DVR",
            vendor_profile="uniview",
            host="192.168.1.70",
            rtsp_port=554,
            http_port=8080,
            channel_count=16,
            substream_enabled=True,
        )
        created = create_dvr_device_ep(data=data, current_user=self.loc_admin_a, db=self.db)

        # Update only name
        partial = DVRDeviceUpdate(name="Renamed Only DVR")
        updated = update_dvr_device_ep(dvr_id=created.id, data=partial, current_user=self.loc_admin_a, db=self.db)

        self.assertEqual(updated.name, "Renamed Only DVR")
        self.assertEqual(updated.device_code, "DVR-PARTIAL-TEST")
        self.assertEqual(updated.vendor_profile, "uniview")
        self.assertEqual(updated.host, "192.168.1.70")
        self.assertEqual(updated.rtsp_port, 554)
        self.assertEqual(updated.http_port, 8080)
        self.assertEqual(updated.channel_count, 16)
        self.assertTrue(updated.substream_enabled)

    def test_12_deactivate_dvr_device(self):
        """12. Verify deactivating a DVR device via /status endpoint."""
        data = DVRDeviceCreate(
            location_id=self.loc_a.id,
            device_code="DVR-DEACT-TEST",
            name="Deactivation Test DVR",
            host="192.168.1.80",
            channel_count=4,
            is_active=True,
        )
        created = create_dvr_device_ep(data=data, current_user=self.loc_admin_a, db=self.db)

        deact_res = set_dvr_device_status_ep(
            dvr_id=created.id,
            data=DVRDeviceStatusUpdate(is_active=False),
            current_user=self.loc_admin_a,
            db=self.db,
        )
        self.assertFalse(deact_res.is_active)

    def test_13_reactivate_dvr_device(self):
        """13. Verify reactivating a previously deactivated DVR device."""
        data = DVRDeviceCreate(
            location_id=self.loc_a.id,
            device_code="DVR-REACT-TEST",
            name="Reactivation Test DVR",
            host="192.168.1.81",
            channel_count=4,
            is_active=False,
        )
        created = create_dvr_device_ep(data=data, current_user=self.loc_admin_a, db=self.db)
        self.assertFalse(created.is_active)

        react_res = set_dvr_device_status_ep(
            dvr_id=created.id,
            data=DVRDeviceStatusUpdate(is_active=True),
            current_user=self.loc_admin_a,
            db=self.db,
        )
        self.assertTrue(react_res.is_active)

    def test_14_prevent_unsafe_deletion_when_cameras_associated(self):
        """14. Verify deletion is blocked with HTTP 409 Conflict when cameras are associated with the DVR."""
        data = DVRDeviceCreate(
            location_id=self.loc_a.id,
            device_code="DVR-SAFE-DEL-TEST",
            name="Protected Deletion DVR",
            host="192.168.1.90",
            channel_count=4,
        )
        dvr = create_dvr_device_ep(data=data, current_user=self.loc_admin_a, db=self.db)

        # Associate a camera
        cam = Camera(
            camera_code="CAM-ATTACHED-TO-DVR",
            name="Channel 1 Camera",
            location_id=self.loc_a.id,
            dvr_device_id=dvr.id,
            channel_number=1,
            camera_role="general",
            stream_type="rtsp",
        )
        self.db.add(cam)
        self.db.commit()

        # Attempt to delete DVR -> Expect HTTP 409 Conflict
        with self.assertRaises(HTTPException) as ctx:
            delete_dvr_device_ep(dvr_id=dvr.id, current_user=self.loc_admin_a, db=self.db)
        self.assertEqual(ctx.exception.status_code, status.HTTP_409_CONFLICT)
        self.assertIn("associated camera channel", ctx.exception.detail)

        # Detach/remove camera
        self.db.delete(cam)
        self.db.commit()

        # Now deletion succeeds with HTTP 204
        res = delete_dvr_device_ep(dvr_id=dvr.id, current_user=self.loc_admin_a, db=self.db)
        self.assertEqual(res.status_code, status.HTTP_204_NO_CONTENT)

        # Confirm gone
        with self.assertRaises(HTTPException) as ctx:
            get_dvr_device_ep(dvr_id=dvr.id, current_user=self.viewer_a, db=self.db)
        self.assertEqual(ctx.exception.status_code, status.HTTP_404_NOT_FOUND)

    def test_15_reject_unauthorized_access(self):
        """15. Verify role and location-based authorization rules."""
        # 1. Viewer cannot create DVR
        data = DVRDeviceCreate(
            location_id=self.loc_a.id,
            device_code="DVR-UNAUTH-VIEWER",
            name="Viewer Attempt DVR",
            host="192.168.1.95",
            channel_count=4,
        )
        with self.assertRaises(HTTPException) as ctx:
            create_dvr_device_ep(data=data, current_user=self.viewer_a, db=self.db)
        self.assertEqual(ctx.exception.status_code, status.HTTP_403_FORBIDDEN)

        # 2. Location Admin B cannot create DVR for Location A
        with self.assertRaises(HTTPException) as ctx:
            create_dvr_device_ep(data=data, current_user=self.loc_admin_b, db=self.db)
        self.assertEqual(ctx.exception.status_code, status.HTTP_403_FORBIDDEN)

        # 3. Location Admin B cannot view DVR in Location A
        created = create_dvr_device_ep(data=data, current_user=self.loc_admin_a, db=self.db)
        with self.assertRaises(HTTPException) as ctx:
            get_dvr_device_ep(dvr_id=created.id, current_user=self.loc_admin_b, db=self.db)
        self.assertEqual(ctx.exception.status_code, status.HTTP_403_FORBIDDEN)

    def test_16_credential_references_and_secrets_not_exposed(self):
        """16. Verify credential references and raw passwords are never accepted or exposed in responses."""
        # 1. Rejection of inline plaintext credentials
        with self.assertRaises(ValidationError) as ctx:
            DVRDeviceCreate(
                location_id=self.loc_a.id,
                device_code="DVR-SECRET-TEST",
                name="Secret Test DVR",
                host="192.168.1.99",
                credential_secret_ref="rtsp://admin:SecretPassword123@192.168.1.99:554",
                channel_count=4,
            )
        self.assertIn("Plaintext credentials", str(ctx.exception))

        # 2. Response schema omits credential_secret_ref
        data = DVRDeviceCreate(
            location_id=self.loc_a.id,
            device_code="DVR-SAFE-SCHEMA-TEST",
            name="Safe Schema DVR",
            host="192.168.1.99",
            credential_secret_ref="vault:dvr_safe_key",
            channel_count=4,
        )
        res = create_dvr_device_ep(data=data, current_user=self.loc_admin_a, db=self.db)
        self.assertFalse(hasattr(res, "credential_secret_ref"))
        self.assertNotIn("credential_secret_ref", res.model_dump())

    def test_17_confirm_existing_camera_apis_still_work(self):
        """17. Verify existing standalone camera APIs continue working with zero regressions."""
        cam_data = CameraCreate(
            name="Test IP Camera Standalone",
            camera_code="CAM-STANDALONE-STILL-WORKS",
            location_id=self.loc_a.id,
            camera_role="general",
            stream_type="rtsp",
        )
        cam_res = create_camera_ep(data=cam_data, current_user=self.loc_admin_a, db=self.db)
        self.assertEqual(cam_res.camera_code, "CAM-STANDALONE-STILL-WORKS")
        self.assertEqual(cam_res.location_id, self.loc_a.id)

        # Retrieve camera
        retrieved = get_camera_ep(camera_id=cam_res.id, current_user=self.viewer_a, db=self.db)
        self.assertEqual(retrieved.id, cam_res.id)
        self.assertEqual(retrieved.name, "Test IP Camera Standalone")

        # List cameras
        cam_list = list_cameras_ep(current_user=self.viewer_a, db=self.db, location_id=self.loc_a.id)
        self.assertGreaterEqual(cam_list.total, 1)

    def test_18_dvr_device_rtsp_path_template_crud_and_validation(self):
        """18. Verify DVR device creation, retrieval, and update with custom rtsp_path_template."""
        # 1. Create with valid template
        template = "/custom/stream/{channel_number}/{stream_type}"
        data = DVRDeviceCreate(
            location_id=self.loc_a.id,
            device_code="DVR-CUSTOM-TEMPLATE-01",
            name="Custom Template DVR",
            vendor_profile="custom_rtsp",
            host="192.168.1.120",
            rtsp_path_template=template,
            channel_count=8,
        )
        res = create_dvr_device_ep(data=data, current_user=self.loc_admin_a, db=self.db)
        self.assertEqual(res.rtsp_path_template, template)
        self.assertEqual(res.vendor_profile, "custom_rtsp")

        # 2. Update template
        new_template = "/h264/ch{channel}/{subtype}"
        update_data = DVRDeviceUpdate(rtsp_path_template=new_template)
        updated = update_dvr_device_ep(dvr_id=res.id, data=update_data, current_user=self.loc_admin_a, db=self.db)
        self.assertEqual(updated.rtsp_path_template, new_template)

        # 3. Reject invalid template (no leading slash)
        with self.assertRaises(ValidationError):
            DVRDeviceCreate(
                location_id=self.loc_a.id,
                device_code="DVR-BAD-TEMPLATE",
                name="Bad Template DVR",
                host="192.168.1.121",
                rtsp_path_template="stream/{channel}",
                channel_count=4,
            )

        # 4. Reject invalid template (directory traversal)
        with self.assertRaises(ValidationError):
            DVRDeviceCreate(
                location_id=self.loc_a.id,
                device_code="DVR-BAD-TEMPLATE-2",
                name="Bad Template DVR 2",
                host="192.168.1.121",
                rtsp_path_template="/stream/../../{channel}",
                channel_count=4,
            )


if __name__ == "__main__":
    unittest.main()
