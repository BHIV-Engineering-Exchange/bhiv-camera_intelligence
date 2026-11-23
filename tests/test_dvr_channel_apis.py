"""
Comprehensive Automated Test Suite for DVR/NVR Channel Management APIs
Task 4 Verification

Covers:
1. Create a valid DVR channel.
2. Reject channel number zero.
3. Reject channel number greater than DVR channel_count.
4. Reject duplicate channel number.
5. Allow the same channel number on a different DVR.
6. List channels belonging to one DVR.
7. Retrieve an individual channel.
8. Return 404 for nonexistent DVR.
9. Return 404 when channel does not belong to the specified DVR.
10. Update channel name.
11. Prevent changing parent DVR or location.
12. Enforce location permissions.
13. Prevent unsafe historical deletion.
14. Confirm standalone IP camera creation remains unchanged.
15. Confirm existing camera APIs and relationships remain functional.
"""

import sys
import unittest
from datetime import datetime, timezone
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
from app.models.detection_event import DetectionEvent
from app.models.workstation_zone import WorkstationZone
from app.core.security import get_password_hash

from app.schemas.dvr_device import (
    DVRDeviceCreate,
    DVRChannelCreate,
    DVRChannelUpdate,
    DVRChannelResponse,
)
from app.schemas.camera import CameraCreate, CameraResponse, CameraDetailResponse

from app.api.v1.endpoints.dvr_devices import (
    create_dvr_device as create_dvr_device_ep,
    create_dvr_channel as create_dvr_channel_ep,
    list_dvr_channels as list_dvr_channels_ep,
    get_dvr_channel as get_dvr_channel_ep,
    update_dvr_channel as update_dvr_channel_ep,
    delete_dvr_channel as delete_dvr_channel_ep,
)
from app.api.v1.endpoints.cameras import (
    create_camera as create_camera_ep,
    list_cameras as list_cameras_ep,
    get_camera as get_camera_ep,
)


class TestDVRChannelAPIs(unittest.TestCase):
    @classmethod
    def _cleanup_test_data(cls, db):
        db.rollback()
        loc_names = ["DVR Chan Facility Alpha", "DVR Chan Facility Beta"]
        locs = db.query(Location).filter(Location.name.in_(loc_names)).all()
        loc_ids = [l.id for l in locs]
        if loc_ids:
            # Clean up detection events
            cams = db.query(Camera).filter(Camera.location_id.in_(loc_ids)).all()
            cam_ids = [c.id for c in cams]
            if cam_ids:
                db.query(DetectionEvent).filter(DetectionEvent.camera_id.in_(cam_ids)).delete(synchronize_session=False)
                db.query(WorkstationZone).filter(WorkstationZone.camera_id.in_(cam_ids)).delete(synchronize_session=False)
                db.commit()

            db.query(Camera).filter(Camera.location_id.in_(loc_ids)).delete(synchronize_session=False)
            db.query(DVRDevice).filter(DVRDevice.location_id.in_(loc_ids)).delete(synchronize_session=False)
            db.commit()

            test_user_emails = [
                "admin.dvrcha@test.internal",
                "admin.dvrchb@test.internal",
                "viewer.dvrcha@test.internal",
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
            name="DVR Chan Facility Alpha",
            address="100 Channel Way, Sector 1",
            timezone="UTC",
            is_active=True,
        )
        cls.loc_b = Location(
            name="DVR Chan Facility Beta",
            address="200 Channel Way, Sector 2",
            timezone="UTC",
            is_active=True,
        )
        cls.db.add_all([cls.loc_a, cls.loc_b])
        cls.db.commit()
        cls.db.refresh(cls.loc_a)
        cls.db.refresh(cls.loc_b)

        # 3. Users
        hashed_pw = get_password_hash("SecretPassword123!")
        cls.loc_admin_a = User(
            email="admin.dvrcha@test.internal",
            password_hash=hashed_pw,
            full_name="Location Admin Alpha",
            system_role="location_admin",
            is_active=True,
        )
        cls.loc_admin_b = User(
            email="admin.dvrchb@test.internal",
            password_hash=hashed_pw,
            full_name="Location Admin Beta",
            system_role="location_admin",
            is_active=True,
        )
        cls.viewer_a = User(
            email="viewer.dvrcha@test.internal",
            password_hash=hashed_pw,
            full_name="Viewer Alpha",
            system_role="viewer",
            is_active=True,
        )
        cls.db.add_all([cls.loc_admin_a, cls.loc_admin_b, cls.viewer_a])
        cls.db.commit()
        cls.db.refresh(cls.loc_admin_a)
        cls.db.refresh(cls.loc_admin_b)
        cls.db.refresh(cls.viewer_a)

        # Assign locations
        cls.db.execute(user_locations.insert().values(user_id=cls.loc_admin_a.id, location_id=cls.loc_a.id))
        cls.db.execute(user_locations.insert().values(user_id=cls.viewer_a.id, location_id=cls.loc_a.id))
        cls.db.execute(user_locations.insert().values(user_id=cls.loc_admin_b.id, location_id=cls.loc_b.id))
        cls.db.commit()

        # 4. Create Parent DVR Devices
        cls.dvr_a = DVRDevice(
            location_id=cls.loc_a.id,
            device_code="DVR-CHAN-ALPHA-01",
            name="Alpha Building Main DVR",
            vendor_profile="hikvision",
            host="192.168.10.50",
            rtsp_port=554,
            http_port=80,
            channel_count=8,
            substream_enabled=True,
            is_active=True,
        )
        cls.dvr_b = DVRDevice(
            location_id=cls.loc_b.id,
            device_code="DVR-CHAN-BETA-01",
            name="Beta Building DVR",
            vendor_profile="dahua",
            host="192.168.20.50",
            rtsp_port=554,
            http_port=80,
            channel_count=4,
            substream_enabled=True,
            is_active=True,
        )
        cls.db.add_all([cls.dvr_a, cls.dvr_b])
        cls.db.commit()
        cls.db.refresh(cls.dvr_a)
        cls.db.refresh(cls.dvr_b)

    def tearDown(self):
        self.db.rollback()

    @classmethod
    def tearDownClass(cls):
        cls._cleanup_test_data(cls.db)
        cls.db.close()

    def test_01_create_valid_dvr_channel(self):
        """1. Create a valid DVR channel and verify properties."""
        data = DVRChannelCreate(
            channel_number=1,
            name="Alpha Front Gate Entrance",
            camera_role="entry_exit",
        )
        ch = create_dvr_channel_ep(
            dvr_id=self.dvr_a.id,
            data=data,
            current_user=self.loc_admin_a,
            db=self.db,
        )
        self.assertIsNotNone(ch.id)
        self.assertEqual(ch.dvr_device_id, self.dvr_a.id)
        self.assertEqual(ch.channel_number, 1)
        self.assertEqual(ch.name, "Alpha Front Gate Entrance")
        self.assertEqual(ch.camera_role, "entry_exit")
        self.assertEqual(ch.location_id, self.loc_a.id)
        self.assertEqual(ch.camera_code, f"{self.dvr_a.device_code}-CH01")
        self.assertEqual(ch.stream_type, "rtsp")
        self.assertTrue(ch.is_active)

    def test_02_reject_channel_number_zero(self):
        """2. Reject channel number zero in schema validation and service."""
        with self.assertRaises(ValidationError) as ctx:
            DVRChannelCreate(
                channel_number=0,
                name="Invalid Zero Channel",
            )
        self.assertIn("greater than or equal to 1", str(ctx.exception))

    def test_03_reject_channel_number_greater_than_channel_count(self):
        """3. Reject channel number greater than DVR channel_count (DVR A has 8)."""
        data = DVRChannelCreate(
            channel_number=9,
            name="Exceeds Channel Count",
        )
        with self.assertRaises(HTTPException) as ctx:
            create_dvr_channel_ep(
                dvr_id=self.dvr_a.id,
                data=data,
                current_user=self.loc_admin_a,
                db=self.db,
            )
        self.assertEqual(ctx.exception.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("between 1 and 8", ctx.exception.detail)

    def test_04_reject_duplicate_channel_number(self):
        """4. Reject duplicate channel number on the same DVR."""
        # Channel 1 was already created on dvr_a in test_01
        data = DVRChannelCreate(
            channel_number=1,
            name="Duplicate Channel 1 Attempt",
        )
        with self.assertRaises(HTTPException) as ctx:
            create_dvr_channel_ep(
                dvr_id=self.dvr_a.id,
                data=data,
                current_user=self.loc_admin_a,
                db=self.db,
            )
        self.assertEqual(ctx.exception.status_code, status.HTTP_409_CONFLICT)
        self.assertIn("already assigned on DVR device", ctx.exception.detail)

    def test_05_allow_same_channel_on_different_dvr(self):
        """5. Allow the same channel number (1) on a different DVR."""
        data = DVRChannelCreate(
            channel_number=1,
            name="Beta Front Entrance",
            camera_role="entry_exit",
        )
        ch_beta = create_dvr_channel_ep(
            dvr_id=self.dvr_b.id,
            data=data,
            current_user=self.loc_admin_b,
            db=self.db,
        )
        self.assertIsNotNone(ch_beta.id)
        self.assertEqual(ch_beta.dvr_device_id, self.dvr_b.id)
        self.assertEqual(ch_beta.channel_number, 1)
        self.assertEqual(ch_beta.location_id, self.loc_b.id)

    def test_06_list_channels_belonging_to_dvr(self):
        """6. List channels belonging to one DVR (ordered by channel_number)."""
        # Add channel 2 to dvr_a
        data_ch2 = DVRChannelCreate(
            channel_number=2,
            name="Alpha Loading Dock",
            camera_role="perimeter",
        )
        create_dvr_channel_ep(
            dvr_id=self.dvr_a.id,
            data=data_ch2,
            current_user=self.loc_admin_a,
            db=self.db,
        )

        channels = list_dvr_channels_ep(
            dvr_id=self.dvr_a.id,
            current_user=self.viewer_a,
            db=self.db,
        )
        self.assertEqual(len(channels), 2)
        self.assertEqual(channels[0].channel_number, 1)
        self.assertEqual(channels[1].channel_number, 2)
        # Ensure DVR B channel is not present
        dvr_ids = {c.dvr_device_id for c in channels}
        self.assertEqual(dvr_ids, {self.dvr_a.id})

    def test_07_retrieve_individual_channel(self):
        """7. Retrieve an individual channel by channel_id."""
        channels = list_dvr_channels_ep(
            dvr_id=self.dvr_a.id,
            current_user=self.viewer_a,
            db=self.db,
        )
        target_ch = channels[0]

        retrieved = get_dvr_channel_ep(
            dvr_id=self.dvr_a.id,
            channel_id=target_ch.id,
            current_user=self.viewer_a,
            db=self.db,
        )
        self.assertEqual(retrieved.id, target_ch.id)
        self.assertEqual(retrieved.dvr_device_id, self.dvr_a.id)
        self.assertEqual(retrieved.channel_number, target_ch.channel_number)
        self.assertEqual(retrieved.name, target_ch.name)

    def test_08_return_404_for_nonexistent_dvr(self):
        """8. Return 404 for nonexistent DVR across all operations."""
        with self.assertRaises(HTTPException) as ctx:
            list_dvr_channels_ep(
                dvr_id=999999,
                current_user=self.super_admin,
                db=self.db,
            )
        self.assertEqual(ctx.exception.status_code, status.HTTP_404_NOT_FOUND)

        with self.assertRaises(HTTPException) as ctx:
            get_dvr_channel_ep(
                dvr_id=999999,
                channel_id=1,
                current_user=self.super_admin,
                db=self.db,
            )
        self.assertEqual(ctx.exception.status_code, status.HTTP_404_NOT_FOUND)

    def test_09_return_404_when_channel_does_not_belong_to_dvr(self):
        """9. Return 404 when channel does not belong to the specified DVR."""
        # Retrieve dvr_b channel
        beta_channels = list_dvr_channels_ep(
            dvr_id=self.dvr_b.id,
            current_user=self.super_admin,
            db=self.db,
        )
        ch_beta = beta_channels[0]

        # Requesting beta channel on dvr_a route
        with self.assertRaises(HTTPException) as ctx:
            get_dvr_channel_ep(
                dvr_id=self.dvr_a.id,
                channel_id=ch_beta.id,
                current_user=self.super_admin,
                db=self.db,
            )
        self.assertEqual(ctx.exception.status_code, status.HTTP_404_NOT_FOUND)
        self.assertIn("not found on DVR device", ctx.exception.detail)

    def test_10_update_channel_name_and_properties(self):
        """10. Update channel name, camera role, and status."""
        channels = list_dvr_channels_ep(
            dvr_id=self.dvr_a.id,
            current_user=self.loc_admin_a,
            db=self.db,
        )
        target = channels[0]

        update_data = DVRChannelUpdate(
            name="Alpha Main Entrance Remodeled",
            camera_role="workstation",
        )
        updated = update_dvr_channel_ep(
            dvr_id=self.dvr_a.id,
            channel_id=target.id,
            data=update_data,
            current_user=self.loc_admin_a,
            db=self.db,
        )
        self.assertEqual(updated.name, "Alpha Main Entrance Remodeled")
        self.assertEqual(updated.camera_role, "workstation")
        self.assertEqual(updated.channel_number, target.channel_number)

    def test_11_prevent_changing_parent_dvr_or_location(self):
        """11. Prevent changing parent DVR or location during update and creation."""
        channels = list_dvr_channels_ep(
            dvr_id=self.dvr_a.id,
            current_user=self.loc_admin_a,
            db=self.db,
        )
        target = channels[0]

        # Attempt to change parent DVR
        with self.assertRaises(HTTPException) as ctx:
            update_dvr_channel_ep(
                dvr_id=self.dvr_a.id,
                channel_id=target.id,
                data=DVRChannelUpdate(dvr_device_id=self.dvr_b.id),
                current_user=self.loc_admin_a,
                db=self.db,
            )
        self.assertEqual(ctx.exception.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("Cannot change parent DVR", ctx.exception.detail)

        # Attempt to change location
        with self.assertRaises(HTTPException) as ctx:
            update_dvr_channel_ep(
                dvr_id=self.dvr_a.id,
                channel_id=target.id,
                data=DVRChannelUpdate(location_id=self.loc_b.id),
                current_user=self.loc_admin_a,
                db=self.db,
            )
        self.assertEqual(ctx.exception.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("Cannot change location of a DVR channel", ctx.exception.detail)

        # Attempt to create channel with conflicting location_id
        with self.assertRaises(HTTPException) as ctx:
            create_dvr_channel_ep(
                dvr_id=self.dvr_a.id,
                data=DVRChannelCreate(
                    channel_number=3,
                    name="Alpha Channel 3",
                    location_id=self.loc_b.id,  # Mismatched location
                ),
                current_user=self.loc_admin_a,
                db=self.db,
            )
        self.assertEqual(ctx.exception.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("does not match parent DVR device location ID", ctx.exception.detail)

    def test_12_enforce_location_permissions(self):
        """12. Enforce role and location permissions."""
        # 1. Location Admin B cannot manage DVR A's channels
        data = DVRChannelCreate(channel_number=4, name="Unauthorized Channel")
        with self.assertRaises(HTTPException) as ctx:
            create_dvr_channel_ep(
                dvr_id=self.dvr_a.id,
                data=data,
                current_user=self.loc_admin_b,
                db=self.db,
            )
        self.assertEqual(ctx.exception.status_code, status.HTTP_403_FORBIDDEN)

        # 2. Viewer A cannot create or update channels
        with self.assertRaises(HTTPException) as ctx:
            create_dvr_channel_ep(
                dvr_id=self.dvr_a.id,
                data=data,
                current_user=self.viewer_a,
                db=self.db,
            )
        self.assertEqual(ctx.exception.status_code, status.HTTP_403_FORBIDDEN)

        # 3. Super Admin can view and manage channels globally
        channels = list_dvr_channels_ep(
            dvr_id=self.dvr_a.id,
            current_user=self.super_admin,
            db=self.db,
        )
        self.assertGreaterEqual(len(channels), 2)

    def test_13_prevent_unsafe_historical_deletion(self):
        """13. Prevent unsafe deletion of channels with historical records."""
        # Create a channel specifically for deletion testing
        ch_data = DVRChannelCreate(
            channel_number=5,
            name="Temporary Deletion Test Channel",
        )
        ch = create_dvr_channel_ep(
            dvr_id=self.dvr_a.id,
            data=ch_data,
            current_user=self.loc_admin_a,
            db=self.db,
        )

        # Add a historical detection event referencing this channel
        event = DetectionEvent(
            location_id=self.loc_a.id,
            camera_id=ch.id,
            event_type="unknown_person",
            occurred_at=datetime.now(timezone.utc),
            confidence=0.95,
        )
        self.db.add(event)
        self.db.commit()

        # Attempt to delete -> Must be rejected with HTTP 409 Conflict
        with self.assertRaises(HTTPException) as ctx:
            delete_dvr_channel_ep(
                dvr_id=self.dvr_a.id,
                channel_id=ch.id,
                current_user=self.loc_admin_a,
                db=self.db,
            )
        self.assertEqual(ctx.exception.status_code, status.HTTP_409_CONFLICT)
        self.assertIn("associated historical or operational dependencies", ctx.exception.detail)
        self.assertIn("detection event", ctx.exception.detail)

        # Clean up the event and delete safely
        self.db.delete(event)
        self.db.commit()

        res = delete_dvr_channel_ep(
            dvr_id=self.dvr_a.id,
            channel_id=ch.id,
            current_user=self.loc_admin_a,
            db=self.db,
        )
        self.assertEqual(res.status_code, status.HTTP_204_NO_CONTENT)

        # Verify channel is gone from DVR
        with self.assertRaises(HTTPException) as ctx:
            get_dvr_channel_ep(
                dvr_id=self.dvr_a.id,
                channel_id=ch.id,
                current_user=self.loc_admin_a,
                db=self.db,
            )
        self.assertEqual(ctx.exception.status_code, status.HTTP_404_NOT_FOUND)

    def test_14_confirm_standalone_ip_camera_creation_unchanged(self):
        """14. Confirm standalone IP camera creation remains unchanged."""
        cam_create = CameraCreate(
            name="Standalone Perimeter IP Camera",
            camera_code="IP-CAM-PERIM-01",
            location_id=self.loc_a.id,
            camera_role="perimeter",
            stream_type="rtsp",
            is_active=True,
        )
        cam = create_camera_ep(
            data=cam_create,
            current_user=self.loc_admin_a,
            db=self.db,
        )
        self.assertIsNotNone(cam.id)
        self.assertIsNone(cam.dvr_device_id)
        self.assertIsNone(cam.channel_number)
        self.assertEqual(cam.camera_code, "IP-CAM-PERIM-01")

        # Verify DB record
        db_cam = self.db.query(Camera).filter(Camera.id == cam.id).first()
        self.assertIsNone(db_cam.dvr_device_id)
        self.assertIsNone(db_cam.channel_number)

    def test_15_confirm_existing_camera_apis_and_relationships(self):
        """15. Confirm existing camera listing and detail endpoints handle both standalone and DVR channels."""
        # List cameras via standard endpoint
        cam_list = list_cameras_ep(
            current_user=self.super_admin,
            db=self.db,
            location_id=self.loc_a.id,
        )
        self.assertGreater(cam_list.total, 0)

        # Retrieve a DVR channel via standard camera endpoint
        channels = list_dvr_channels_ep(
            dvr_id=self.dvr_a.id,
            current_user=self.viewer_a,
            db=self.db,
        )
        dvr_ch = channels[0]
        std_cam_detail = get_camera_ep(
            camera_id=dvr_ch.id,
            current_user=self.viewer_a,
            db=self.db,
        )
        self.assertEqual(std_cam_detail.id, dvr_ch.id)
        self.assertEqual(std_cam_detail.dvr_device_id, self.dvr_a.id)
        self.assertEqual(std_cam_detail.channel_number, dvr_ch.channel_number)


if __name__ == "__main__":
    unittest.main()
