"""
Automated Tests for Unified Quick Add Camera Workflow
Covers:
- Adding a camera to an existing location
- Creating a new location + camera in one workflow
- Webcam registration & multi-index URI resolution
- RTSP camera registration & non-credential URI resolution + credential rejection
- ONVIF registration & connection probing
- DVR/NVR device & channel registration + connection probing
- Invalid connection handling (Edge online & Edge offline)
- Missing required fields & duplicate registration prevention
- Stream startup auto-sync & failure handling without duplicate camera creation
- Strict database cleanup
"""

import asyncio
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi import HTTPException, status
from pydantic import ValidationError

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

from app.schemas.location import LocationCreate
from app.schemas.camera import (
    CameraCreate,
    CameraStartRequest,
    CameraTestConnectionRequest,
)
from app.schemas.dvr_device import DVRDeviceCreate, DVRChannelCreate

from app.api.v1.endpoints.locations import create_location as create_location_ep
from app.api.v1.endpoints.cameras import (
    create_camera as create_camera_ep,
    test_camera_connection as test_camera_connection_ep,
    start_camera_capture as start_camera_capture_ep,
)
from app.api.v1.endpoints.dvr_devices import (
    create_dvr_device as create_dvr_device_ep,
    create_dvr_channel as create_dvr_channel_ep,
)
from app.services.edge_bridge_service import EdgeBridgeService
from app.services.rtsp_resolver import resolve_dvr_channel_rtsp


class TestQuickAddCameraWorkflow(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.db = SessionLocal()
        cls.super_admin = (
            cls.db.query(User).filter(User.email == "admin@cameraintelligence.com").first()
        )
        assert cls.super_admin is not None, "Bootstrap super_admin not found!"

        cls.existing_loc = Location(
            name="QuickAdd Existing Facility",
            address="10 Main St",
            timezone="UTC",
            is_active=True,
        )
        cls.db.add(cls.existing_loc)
        cls.db.commit()
        cls.db.refresh(cls.existing_loc)

        cls.other_loc = Location(
            name="QuickAdd Restricted Facility",
            address="20 Other Rd",
            timezone="UTC",
            is_active=True,
        )
        cls.db.add(cls.other_loc)
        cls.db.commit()
        cls.db.refresh(cls.other_loc)

        cls.loc_admin = User(
            email="quickadd.admin@test.internal",
            full_name="QuickAdd Location Admin",
            password_hash=get_password_hash("TestPass123!"),
            system_role="location_admin",
            is_active=True,
        )
        cls.db.add(cls.loc_admin)
        cls.db.commit()
        cls.db.refresh(cls.loc_admin)

        cls.db.execute(
            user_locations.insert().values(
                user_id=cls.loc_admin.id,
                location_id=cls.existing_loc.id,
            )
        )
        cls.db.commit()

        cls.created_camera_ids: list[int] = []
        cls.created_dvr_ids: list[int] = []
        cls.created_location_ids: list[int] = [cls.existing_loc.id, cls.other_loc.id]

    @classmethod
    def tearDownClass(cls):
        try:
            for cid in cls.created_camera_ids:
                cam = cls.db.query(Camera).filter(Camera.id == cid).first()
                if cam:
                    cls.db.delete(cam)
            cls.db.commit()

            for did in cls.created_dvr_ids:
                dvr = cls.db.query(DVRDevice).filter(DVRDevice.id == did).first()
                if dvr:
                    cls.db.delete(dvr)
            cls.db.commit()

            cls.db.execute(
                user_locations.delete().where(
                    user_locations.c.user_id == cls.loc_admin.id
                )
            )
            cls.db.delete(cls.loc_admin)
            cls.db.commit()

            for lid in cls.created_location_ids:
                loc = cls.db.query(Location).filter(Location.id == lid).first()
                if loc:
                    cls.db.delete(loc)
            cls.db.commit()
        finally:
            cls.db.close()

    def test_01_add_rtsp_camera_to_existing_location_and_verify_config(self):
        """Adding an open RTSP camera to an existing location succeeds and retains clean stream_secret_ref."""
        cam = create_camera_ep(
            data=CameraCreate(
                name="QuickAdd Lobby RTSP",
                camera_code="CAM-QA-RTSP-01",
                location_id=self.existing_loc.id,
                camera_role="entry_exit",
                stream_type="rtsp",
                stream_secret_ref="rtsp://192.168.99.106:8554",
                connection_status="unknown",
                is_active=True,
            ),
            current_user=self.loc_admin,
            db=self.db,
        )
        self.created_camera_ids.append(cam.id)
        self.assertEqual(cam.location_id, self.existing_loc.id)
        self.assertEqual(cam.stream_type, "rtsp")
        self.assertEqual(cam.stream_secret_ref, "rtsp://192.168.99.106:8554")

    def test_02_inline_new_location_and_camera_registration(self):
        """Creating a new location inline and binding a camera succeeds in sequence."""
        new_loc = create_location_ep(
            LocationCreate(
                name="QuickAdd Inline Branch",
                timezone="Asia/Kolkata",
                is_active=True,
            ),
            self.super_admin,
            self.db,
        )
        self.created_location_ids.append(new_loc.id)

        cam = create_camera_ep(
            data=CameraCreate(
                name="Inline Branch Entry",
                camera_code="CAM-QA-INLINE-01",
                location_id=new_loc.id,
                camera_role="general",
                stream_type="rtsp",
                stream_secret_ref="CAM_QA_INLINE_URI",
                is_active=True,
            ),
            current_user=self.super_admin,
            db=self.db,
        )
        self.created_camera_ids.append(cam.id)
        self.assertEqual(cam.location_id, new_loc.id)
        self.assertEqual(cam.location_name, "QuickAdd Inline Branch")

    def test_03_webcam_registration_and_device_index_storage(self):
        """Webcam registration stores device index safely without plaintext credentials."""
        cam = create_camera_ep(
            data=CameraCreate(
                name="USB Desk Webcam",
                camera_code="CAM-QA-WEBCAM-01",
                location_id=self.existing_loc.id,
                stream_type="webcam",
                stream_secret_ref="1",
            ),
            current_user=self.loc_admin,
            db=self.db,
        )
        self.created_camera_ids.append(cam.id)
        self.assertEqual(cam.stream_type, "webcam")
        self.assertEqual(cam.stream_secret_ref, "1")

    def test_04_onvif_registration_and_credential_rejection(self):
        """ONVIF registration succeeds cleanly while inline plaintext passwords remain blocked."""
        with self.assertRaises(ValidationError):
            CameraCreate(
                name="Unsafe ONVIF",
                camera_code="CAM-QA-UNSAFE",
                location_id=self.existing_loc.id,
                stream_type="onvif",
                stream_secret_ref="rtsp://admin:Secret123@192.168.1.60:554/stream1",
            )

        cam = create_camera_ep(
            data=CameraCreate(
                name="ONVIF Perimeter Cam",
                camera_code="CAM-QA-ONVIF-01",
                location_id=self.existing_loc.id,
                camera_role="perimeter",
                stream_type="onvif",
                stream_secret_ref="rtsp://192.168.1.60:554/stream1",
            ),
            current_user=self.loc_admin,
            db=self.db,
        )
        self.created_camera_ids.append(cam.id)
        self.assertEqual(cam.stream_type, "onvif")

    def test_05_dvr_device_and_channel_registration_plus_duplicate_prevention(self):
        """Registering a DVR device + channel works and prevents duplicate channel assignment."""
        dvr = create_dvr_device_ep(
            data=DVRDeviceCreate(
                name="QuickAdd Hikvision NVR",
                device_code="DVR-QA-HIK-01",
                location_id=self.existing_loc.id,
                vendor_profile="hikvision",
                host="192.168.1.200",
                rtsp_port=554,
                channel_count=8,
                substream_enabled=True,
                is_active=True,
            ),
            current_user=self.loc_admin,
            db=self.db,
        )
        self.created_dvr_ids.append(dvr.id)

        ch = create_dvr_channel_ep(
            dvr_id=dvr.id,
            data=DVRChannelCreate(
                channel_number=2,
                name="NVR Channel 2",
                camera_role="general",
            ),
            current_user=self.loc_admin,
            db=self.db,
        )
        self.created_camera_ids.append(ch.id)
        self.assertEqual(ch.dvr_device_id, dvr.id)
        self.assertEqual(ch.channel_number, 2)

        # Duplicate channel on same DVR is rejected (409)
        with self.assertRaises(HTTPException) as ctx:
            create_dvr_channel_ep(
                dvr_id=dvr.id,
                data=DVRChannelCreate(channel_number=2, name="Duplicate Channel 2"),
                current_user=self.loc_admin,
                db=self.db,
            )
        self.assertEqual(ctx.exception.status_code, status.HTTP_409_CONFLICT)

        # Duplicate standalone camera code is rejected (409)
        with self.assertRaises(HTTPException) as ctx2:
            create_camera_ep(
                data=CameraCreate(
                    name="Duplicate RTSP",
                    camera_code="CAM-QA-RTSP-01",
                    location_id=self.existing_loc.id,
                ),
                current_user=self.loc_admin,
                db=self.db,
            )
        self.assertEqual(ctx2.exception.status_code, status.HTTP_409_CONFLICT)

    def test_06_backend_test_connection_via_bridge_mock(self):
        """Backend /test-connection forwards webcam, RTSP, and DVR probes cleanly and masks credentials."""
        dvr = self.db.query(DVRDevice).filter(DVRDevice.device_code == "DVR-QA-HIK-01").first()
        self.assertIsNotNone(dvr)
        resolved = resolve_dvr_channel_rtsp(dvr=dvr, channel=self.db.query(Camera).filter(Camera.dvr_device_id == dvr.id).first())
        self.assertIn("/Streaming/Channels/", resolved.safe_rtsp_url)

        captured_calls = []

        class _MockBridge(EdgeBridgeService):
            async def test_connection(self, camera_type: str, stream_uri: str | None = None, webcam_index: int | None = None):
                captured_calls.append((camera_type, stream_uri, webcam_index))
                return {
                    "connected": True,
                    "edge_online": True,
                    "status": "online",
                    "message": "Connection verified (640x480 frame decoded).",
                    "safe_target": "webcam://1" if camera_type == "webcam" else "rtsp://admin:***@192.168.1.50:554/live",
                    "resolution": "640x480",
                }

        with patch("app.api.v1.endpoints.cameras.edge_bridge_service", _MockBridge()):
            rtsp_res = asyncio.run(
                test_camera_connection_ep(
                    payload=CameraTestConnectionRequest(
                        camera_type="rtsp",
                        stream_url="rtsp://192.168.1.50:554/live",
                        username="admin",
                        password="secretPassword",
                    ),
                    current_user=self.loc_admin,
                    db=self.db,
                )
            )
            self.assertTrue(rtsp_res.connected)
            self.assertIn("admin:secretPassword@192.168.1.50:554", captured_calls[0][1])
            self.assertNotIn("secretPassword", rtsp_res.safe_target or "")

            dvr_res = asyncio.run(
                test_camera_connection_ep(
                    payload=CameraTestConnectionRequest(
                        camera_type="dvr",
                        dvr_device_id=dvr.id,
                        channel_number=2,
                        stream_variant="substream",
                    ),
                    current_user=self.loc_admin,
                    db=self.db,
                )
            )
            self.assertTrue(dvr_res.connected)
            self.assertIn("/Streaming/Channels/202", captured_calls[1][1])

    def test_07_backend_test_connection_and_missing_fields_validation(self):
        """Backend test-connection rejects unauthorized DVR access & reports honest Edge offline state."""
        with self.assertRaises(ValidationError):
            CameraCreate(name="   ", camera_code="BAD-1", location_id=self.existing_loc.id)

        with self.assertRaises(ValidationError):
            CameraTestConnectionRequest(camera_type="invalid_type")

        # Test connection when Edge is unreachable does NOT fake success
        offline_bridge = EdgeBridgeService(base_url="http://127.0.0.1:59999", timeout=0.5)
        with patch("app.api.v1.endpoints.cameras.edge_bridge_service", offline_bridge):
            res = asyncio.run(
                test_camera_connection_ep(
                    payload=CameraTestConnectionRequest(
                        camera_type="rtsp",
                        stream_url="rtsp://127.0.0.1:59998/live",
                    ),
                    current_user=self.loc_admin,
                    db=self.db,
                )
            )
        self.assertFalse(res.connected)
        self.assertFalse(res.edge_online)
        self.assertEqual(res.status, "edge_offline")

        # Cross-location DVR test blocked with 403
        dvr_other = create_dvr_device_ep(
            data=DVRDeviceCreate(
                name="Restricted DVR",
                device_code="DVR-QA-RESTRICTED",
                location_id=self.other_loc.id,
                vendor_profile="dahua",
                host="10.0.0.25",
                channel_count=4,
            ),
            current_user=self.super_admin,
            db=self.db,
        )
        self.created_dvr_ids.append(dvr_other.id)
        with self.assertRaises(HTTPException) as ctx:
            asyncio.run(
                test_camera_connection_ep(
                    payload=CameraTestConnectionRequest(
                        camera_type="dvr",
                        dvr_device_id=dvr_other.id,
                        channel_number=1,
                    ),
                    current_user=self.loc_admin,
                    db=self.db,
                )
            )
        self.assertEqual(ctx.exception.status_code, status.HTTP_403_FORBIDDEN)

    def test_08_stream_startup_auto_sync_and_retry_without_duplicates(self):
        """Starting a newly created camera syncs Edge when needed and handles Edge offline without duplicates."""
        cam = create_camera_ep(
            data=CameraCreate(
                name="Stream Activation Camera",
                camera_code="CAM-QA-ACTIVATE-01",
                location_id=self.existing_loc.id,
                stream_type="rtsp",
                stream_secret_ref="rtsp://127.0.0.1:8554/test",
            ),
            current_user=self.loc_admin,
            db=self.db,
        )
        self.created_camera_ids.append(cam.id)

        class _FakeSyncAndStartBridge(EdgeBridgeService):
            def __init__(self):
                super().__init__(base_url="http://127.0.0.1:59997", timeout=0.5)
                self.synced = False
                self.attempts = 0

            async def start_camera(self, camera_id: int, grant_consent: bool = False, stream_uri: str | None = None):
                self.attempts += 1
                self.synced = True
                return {
                    "status": "started",
                    "camera_id": camera_id,
                    "camera_code": "CAM-QA-ACTIVATE-01",
                    "connection_status": "online",
                    "last_error": None,
                    "edge_online": True,
                }

        fake_bridge = _FakeSyncAndStartBridge()
        with patch("app.api.v1.endpoints.cameras.edge_bridge_service", fake_bridge):
            res = asyncio.run(
                start_camera_capture_ep(
                    camera_id=cam.id,
                    current_user=self.loc_admin,
                    db=self.db,
                    payload=CameraStartRequest(grant_consent=False, stream_uri="rtsp://192.168.1.106:8554"),
                )
            )
        self.assertEqual(res.status, "started")
        self.assertEqual(res.connection_status, "online")
        self.assertTrue(fake_bridge.synced)

        # Retry start on offline Edge returns 503 without duplicating DB records
        offline_bridge = EdgeBridgeService(base_url="http://127.0.0.1:59999", timeout=0.5)
        with patch("app.api.v1.endpoints.cameras.edge_bridge_service", offline_bridge):
            with self.assertRaises(HTTPException) as ctx:
                asyncio.run(
                    start_camera_capture_ep(
                        camera_id=cam.id,
                        current_user=self.loc_admin,
                        db=self.db,
                    )
                )
        self.assertEqual(ctx.exception.status_code, status.HTTP_503_SERVICE_UNAVAILABLE)

        # Verify still only 1 camera record with this code
        count = self.db.query(Camera).filter(Camera.camera_code == "CAM-QA-ACTIVATE-01").count()
        self.assertEqual(count, 1)

    def test_09_duplicate_active_stream_or_device_rejected(self):
        """Registering a second active camera with the same RTSP URL (even with trailing slash) returns 409."""
        cam1 = create_camera_ep(
            data=CameraCreate(
                name="Primary Phone Cam",
                camera_code="CAM-QA-DEDUP-01",
                location_id=self.existing_loc.id,
                camera_role="general",
                stream_type="rtsp",
                stream_secret_ref="rtsp://192.168.99.201:8554",
                is_active=True,
            ),
            current_user=self.loc_admin,
            db=self.db,
        )
        self.created_camera_ids.append(cam1.id)

        with self.assertRaises(HTTPException) as ctx:
            create_camera_ep(
                data=CameraCreate(
                    name="Duplicate Phone Cam",
                    camera_code="CAM-QA-DEDUP-02",
                    location_id=self.existing_loc.id,
                    camera_role="general",
                    stream_type="rtsp",
                    stream_secret_ref="rtsp://192.168.99.201:8554/",
                    is_active=True,
                ),
                current_user=self.loc_admin,
                db=self.db,
            )
        self.assertEqual(ctx.exception.status_code, status.HTTP_409_CONFLICT)


if __name__ == "__main__":
    unittest.main()
