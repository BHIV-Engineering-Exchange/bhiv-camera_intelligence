"""
Comprehensive Automated Test Suite for DVR/NVR Database Foundation
Task 2 Verification

Covers:
1. DVRDevice model creation with full field validation.
2. Multiple camera channels belonging to one DVR device.
3. Duplicate channel numbers for the same DVR device are rejected by partial unique index.
4. Different DVR devices can reuse the same channel number (e.g. Channel 1).
5. Standalone IP cameras continue working with NULL DVR relationship fields.
6. A DVR channel camera requires both relationship fields (either both NULL or both populated).
7. Invalid channel numbers (0, negative) are rejected by check constraint.
8. Invalid channel counts (0, >128), invalid vendor profiles, and invalid ports are rejected.
9. Existing camera foreign key relationships (locations, workstation zones, events, alerts) remain intact.
10. Deletion policy restricts DVR deletion when active camera records exist.
"""

import sys
import unittest
from datetime import datetime, timezone
from pathlib import Path
from sqlalchemy.exc import IntegrityError

# Add server directory to sys.path
PROJECT_ROOT = Path(__file__).resolve().parents[1]
SERVER_ROOT = PROJECT_ROOT / "server"

if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))
if str(SERVER_ROOT) not in sys.path:
    sys.path.insert(0, str(SERVER_ROOT))

from app.database.session import SessionLocal
from app.models.location import Location
from app.models.dvr_device import DVRDevice
from app.models.camera import Camera
from app.models.workstation_zone import WorkstationZone
from app.models.detection_event import DetectionEvent
from app.models.alert import Alert


class TestDVRDatabaseFoundation(unittest.TestCase):
    @classmethod
    def _cleanup_test_data(cls, db):
        """Clean up test records created for DVR testing."""
        loc = db.query(Location).filter(Location.name == "DVR Test Facility HQ").first()
        if loc:
            # Delete dependent alerts, events, zones, cameras, and dvr_devices
            db.query(Alert).filter(Alert.location_id == loc.id).delete(synchronize_session=False)
            db.query(DetectionEvent).filter(DetectionEvent.location_id == loc.id).delete(synchronize_session=False)
            db.query(WorkstationZone).filter(WorkstationZone.location_id == loc.id).delete(synchronize_session=False)
            db.query(Camera).filter(Camera.location_id == loc.id).delete(synchronize_session=False)
            db.query(DVRDevice).filter(DVRDevice.location_id == loc.id).delete(synchronize_session=False)
            db.query(Location).filter(Location.id == loc.id).delete(synchronize_session=False)
            db.commit()

    @classmethod
    def setUpClass(cls):
        cls.db = SessionLocal()
        cls._cleanup_test_data(cls.db)

        # Create master test location
        cls.location = Location(
            name="DVR Test Facility HQ",
            address="500 CCTV Parkway, Suite 100",
            timezone="UTC",
            is_active=True,
        )
        cls.db.add(cls.location)
        cls.db.commit()
        cls.db.refresh(cls.location)

    @classmethod
    def tearDownClass(cls):
        cls._cleanup_test_data(cls.db)
        cls.db.close()

    def setUp(self):
        self.db.rollback()

    def test_01_create_dvr_device(self):
        """1. Verify DVRDevice can be created with all valid attributes and constraints."""
        dvr = DVRDevice(
            location_id=self.location.id,
            device_code="TEST-DVR-01",
            name="Warehouse Central NVR",
            vendor_profile="hikvision",
            host="192.168.1.100",
            rtsp_port=554,
            http_port=80,
            credential_secret_ref="vault:dvr_warehouse_pass",
            channel_count=16,
            substream_enabled=True,
            is_active=True,
        )
        self.db.add(dvr)
        self.db.commit()
        self.db.refresh(dvr)

        self.assertIsNotNone(dvr.id)
        self.assertEqual(dvr.device_code, "TEST-DVR-01")
        self.assertEqual(dvr.vendor_profile, "hikvision")
        self.assertEqual(dvr.channel_count, 16)
        self.assertEqual(dvr.rtsp_port, 554)
        self.assertEqual(dvr.http_port, 80)
        self.assertTrue(dvr.substream_enabled)
        self.assertTrue(dvr.is_active)
        self.assertIsNotNone(dvr.created_at)
        self.assertIsNotNone(dvr.updated_at)
        self.assertEqual(dvr.location.name, "DVR Test Facility HQ")

    def test_02_multiple_channels_belong_to_one_dvr(self):
        """2. Verify multiple channels can belong to one DVR device and bidirectional relationship functions."""
        dvr = DVRDevice(
            location_id=self.location.id,
            device_code="TEST-DVR-MULTI-CH",
            name="Multi-Channel Test DVR",
            vendor_profile="dahua",
            host="192.168.1.101",
            channel_count=4,
        )
        self.db.add(dvr)
        self.db.commit()
        self.db.refresh(dvr)

        cameras = [
            Camera(
                camera_code=f"TEST-DVR-CH0{ch}",
                name=f"Camera Channel {ch}",
                location_id=self.location.id,
                dvr_device_id=dvr.id,
                channel_number=ch,
                camera_role="general",
                stream_type="rtsp",
                connection_status="online",
            )
            for ch in range(1, 5)
        ]
        self.db.add_all(cameras)
        self.db.commit()

        # Refresh DVR and inspect relationship
        self.db.refresh(dvr)
        self.assertEqual(len(dvr.cameras), 4)
        assigned_channels = {c.channel_number for c in dvr.cameras}
        self.assertEqual(assigned_channels, {1, 2, 3, 4})

        # Verify back_populates from Camera to DVRDevice
        for cam in dvr.cameras:
            self.assertEqual(cam.dvr_device.id, dvr.id)
            self.assertEqual(cam.dvr_device.device_code, "TEST-DVR-MULTI-CH")

    def test_03_duplicate_channel_number_rejected(self):
        """3. Verify duplicate channel numbers for the same DVR are rejected by partial unique index."""
        dvr = DVRDevice(
            location_id=self.location.id,
            device_code="TEST-DVR-DUP-CH",
            name="Duplicate Test DVR",
            vendor_profile="uniview",
            host="192.168.1.102",
            channel_count=8,
        )
        self.db.add(dvr)
        self.db.commit()
        self.db.refresh(dvr)

        cam1 = Camera(
            camera_code="TEST-DUP-CH-A",
            name="Channel 1 Primary",
            location_id=self.location.id,
            dvr_device_id=dvr.id,
            channel_number=1,
        )
        self.db.add(cam1)
        self.db.commit()

        # Attempt to insert another camera on the same DVR with channel_number=1
        cam2 = Camera(
            camera_code="TEST-DUP-CH-B",
            name="Channel 1 Duplicate",
            location_id=self.location.id,
            dvr_device_id=dvr.id,
            channel_number=1,
        )
        self.db.add(cam2)
        with self.assertRaises(IntegrityError):
            self.db.commit()
        self.db.rollback()

    def test_04_different_dvrs_same_channel_number(self):
        """4. Verify different DVR devices can use the same channel number without conflict."""
        dvr_a = DVRDevice(
            location_id=self.location.id,
            device_code="TEST-DVR-DIFF-A",
            name="DVR Building A",
            vendor_profile="hikvision",
            host="192.168.1.103",
            channel_count=4,
        )
        dvr_b = DVRDevice(
            location_id=self.location.id,
            device_code="TEST-DVR-DIFF-B",
            name="DVR Building B",
            vendor_profile="hanwha",
            host="192.168.1.104",
            channel_count=4,
        )
        self.db.add_all([dvr_a, dvr_b])
        self.db.commit()
        self.db.refresh(dvr_a)
        self.db.refresh(dvr_b)

        cam_a1 = Camera(
            camera_code="TEST-CAM-A1",
            name="Building A Channel 1",
            location_id=self.location.id,
            dvr_device_id=dvr_a.id,
            channel_number=1,
        )
        cam_b1 = Camera(
            camera_code="TEST-CAM-B1",
            name="Building B Channel 1",
            location_id=self.location.id,
            dvr_device_id=dvr_b.id,
            channel_number=1,
        )
        self.db.add_all([cam_a1, cam_b1])
        self.db.commit()  # Should succeed without conflict

        self.db.refresh(cam_a1)
        self.db.refresh(cam_b1)
        self.assertEqual(cam_a1.channel_number, 1)
        self.assertEqual(cam_b1.channel_number, 1)
        self.assertNotEqual(cam_a1.dvr_device_id, cam_b1.dvr_device_id)

    def test_05_standalone_ip_camera_null_dvr_fields(self):
        """5. Verify standalone IP cameras continue working with NULL DVR relationship fields."""
        standalone_cam = Camera(
            camera_code="TEST-STANDALONE-IP-01",
            name="Front Gate IP Cam",
            location_id=self.location.id,
            dvr_device_id=None,
            channel_number=None,
            camera_role="entry_exit",
            stream_type="rtsp",
            stream_secret_ref="vault:front_gate_rtsp",
        )
        self.db.add(standalone_cam)
        self.db.commit()
        self.db.refresh(standalone_cam)

        self.assertIsNotNone(standalone_cam.id)
        self.assertIsNone(standalone_cam.dvr_device_id)
        self.assertIsNone(standalone_cam.channel_number)
        self.assertIsNone(standalone_cam.dvr_device)
        self.assertEqual(standalone_cam.camera_role, "entry_exit")

    def test_06_dvr_channel_camera_requires_both_fields(self):
        """6. Verify check constraint enforces that dvr_device_id and channel_number are either both NULL or both populated."""
        dvr = DVRDevice(
            location_id=self.location.id,
            device_code="TEST-DVR-PAIR-REQ",
            name="Pair Requirement DVR",
            vendor_profile="custom_rtsp",
            host="192.168.1.105",
            channel_count=4,
        )
        self.db.add(dvr)
        self.db.commit()
        self.db.refresh(dvr)

        # Case A: dvr_device_id is provided, but channel_number is NULL
        invalid_cam_a = Camera(
            camera_code="TEST-CAM-PAIR-FAIL-A",
            name="Incomplete DVR Cam A",
            location_id=self.location.id,
            dvr_device_id=dvr.id,
            channel_number=None,
        )
        self.db.add(invalid_cam_a)
        with self.assertRaises(IntegrityError):
            self.db.commit()
        self.db.rollback()

        # Case B: channel_number is provided, but dvr_device_id is NULL
        invalid_cam_b = Camera(
            camera_code="TEST-CAM-PAIR-FAIL-B",
            name="Incomplete DVR Cam B",
            location_id=self.location.id,
            dvr_device_id=None,
            channel_number=1,
        )
        self.db.add(invalid_cam_b)
        with self.assertRaises(IntegrityError):
            self.db.commit()
        self.db.rollback()

    def test_07_invalid_channel_number_rejected(self):
        """7. Verify non-positive channel numbers (0 or negative) are rejected by check constraint."""
        dvr = DVRDevice(
            location_id=self.location.id,
            device_code="TEST-DVR-CHAN-NUM",
            name="Channel Number Range DVR",
            vendor_profile="onvif",
            host="192.168.1.106",
            channel_count=4,
        )
        self.db.add(dvr)
        self.db.commit()
        self.db.refresh(dvr)

        # Test channel_number = 0
        cam_zero = Camera(
            camera_code="TEST-CAM-CH-ZERO",
            name="Channel Zero Camera",
            location_id=self.location.id,
            dvr_device_id=dvr.id,
            channel_number=0,
        )
        self.db.add(cam_zero)
        with self.assertRaises(IntegrityError):
            self.db.commit()
        self.db.rollback()

        # Test channel_number = -1
        cam_neg = Camera(
            camera_code="TEST-CAM-CH-NEG",
            name="Negative Channel Camera",
            location_id=self.location.id,
            dvr_device_id=dvr.id,
            channel_number=-1,
        )
        self.db.add(cam_neg)
        with self.assertRaises(IntegrityError):
            self.db.commit()
        self.db.rollback()

    def test_08_invalid_channel_counts_and_constraints_rejected(self):
        """8. Verify invalid channel counts, vendor profiles, and ports are rejected on DVRDevice."""
        # Case A: channel_count = 0
        dvr_zero = DVRDevice(
            location_id=self.location.id,
            device_code="TEST-DVR-ZERO-CH",
            name="Zero Channel DVR",
            vendor_profile="hikvision",
            host="192.168.1.107",
            channel_count=0,
        )
        self.db.add(dvr_zero)
        with self.assertRaises(IntegrityError):
            self.db.commit()
        self.db.rollback()

        # Case B: channel_count > 128
        dvr_oversized = DVRDevice(
            location_id=self.location.id,
            device_code="TEST-DVR-OVERSIZED",
            name="Oversized Channel DVR",
            vendor_profile="hikvision",
            host="192.168.1.108",
            channel_count=129,
        )
        self.db.add(dvr_oversized)
        with self.assertRaises(IntegrityError):
            self.db.commit()
        self.db.rollback()

        # Case C: invalid vendor_profile
        dvr_bad_vendor = DVRDevice(
            location_id=self.location.id,
            device_code="TEST-DVR-BAD-VENDOR",
            name="Bad Vendor DVR",
            vendor_profile="unsupported_vendor_xyz",
            host="192.168.1.109",
            channel_count=8,
        )
        self.db.add(dvr_bad_vendor)
        with self.assertRaises(IntegrityError):
            self.db.commit()
        self.db.rollback()

        # Case D: invalid rtsp_port (e.g. 70000 > 65535)
        dvr_bad_port = DVRDevice(
            location_id=self.location.id,
            device_code="TEST-DVR-BAD-PORT",
            name="Bad Port DVR",
            vendor_profile="dahua",
            host="192.168.1.110",
            rtsp_port=70000,
            channel_count=8,
        )
        self.db.add(dvr_bad_port)
        with self.assertRaises(IntegrityError):
            self.db.commit()
        self.db.rollback()

    def test_09_existing_camera_foreign_key_relationships_intact(self):
        """9. Verify existing camera relationships (zones, detection events, alerts) remain completely intact."""
        dvr = DVRDevice(
            location_id=self.location.id,
            device_code="TEST-DVR-REL-INTACT",
            name="Relationships Test DVR",
            vendor_profile="hikvision",
            host="192.168.1.111",
            channel_count=4,
        )
        self.db.add(dvr)
        self.db.commit()
        self.db.refresh(dvr)

        cam = Camera(
            camera_code="TEST-CAM-REL-INTACT",
            name="Active Analytics Channel",
            location_id=self.location.id,
            dvr_device_id=dvr.id,
            channel_number=1,
            camera_role="workstation",
            stream_type="rtsp",
        )
        self.db.add(cam)
        self.db.commit()
        self.db.refresh(cam)

        # 1. Attach WorkstationZone
        zone = WorkstationZone(
            location_id=self.location.id,
            camera_id=cam.id,
            zone_code="TEST-ZONE-DVR-01",
            name="Desk 1 DVR Monitored",
            polygon_points=[[0.1, 0.1], [0.5, 0.1], [0.5, 0.5], [0.1, 0.5]],
            inactivity_threshold_seconds=600,
            is_active=True,
        )
        self.db.add(zone)
        self.db.commit()
        self.db.refresh(zone)

        # 2. Attach DetectionEvent
        now = datetime.now(timezone.utc)
        event = DetectionEvent(
            location_id=self.location.id,
            camera_id=cam.id,
            workstation_zone_id=zone.id,
            event_type="workstation_active",
            occurred_at=now,
            confidence=0.95,
            metadata_json={"occupants": 1, "source": "dvr_channel_test"},
        )
        self.db.add(event)
        self.db.commit()
        self.db.refresh(event)

        # 3. Attach Alert
        alert = Alert(
            location_id=self.location.id,
            camera_id=cam.id,
            workstation_zone_id=zone.id,
            detection_event_id=event.id,
            alert_type="employee_inactivity",
            severity="medium",
            status="open",
            title="Inactivity Alert on DVR Channel",
            triggered_at=now,
        )
        self.db.add(alert)
        self.db.commit()
        self.db.refresh(alert)

        # Verify all foreign keys and associations read cleanly
        self.assertEqual(len(cam.workstation_zones), 1)
        self.assertEqual(cam.workstation_zones[0].zone_code, "TEST-ZONE-DVR-01")
        self.assertEqual(len(cam.detection_events), 1)
        self.assertEqual(cam.detection_events[0].id, event.id)
        self.assertEqual(len(cam.alerts), 1)
        self.assertEqual(cam.alerts[0].id, alert.id)

    def test_10_dvr_deletion_restricted_when_cameras_exist(self):
        """10. Verify ondelete='RESTRICT' prevents accidental deletion of a DVRDevice with active camera channels."""
        dvr = DVRDevice(
            location_id=self.location.id,
            device_code="TEST-DVR-RESTRICT-DEL",
            name="Restrict Delete DVR",
            vendor_profile="dahua",
            host="192.168.1.112",
            channel_count=4,
        )
        self.db.add(dvr)
        self.db.commit()
        self.db.refresh(dvr)

        cam = Camera(
            camera_code="TEST-CAM-RESTRICT-DEL",
            name="Protected Channel",
            location_id=self.location.id,
            dvr_device_id=dvr.id,
            channel_number=1,
        )
        self.db.add(cam)
        self.db.commit()

        # Attempt to delete DVR device while camera still references it
        self.db.delete(dvr)
        with self.assertRaises(IntegrityError):
            self.db.commit()
        self.db.rollback()

        # Confirm both records are still present and intact
        dvr_check = self.db.query(DVRDevice).filter(DVRDevice.device_code == "TEST-DVR-RESTRICT-DEL").first()
        cam_check = self.db.query(Camera).filter(Camera.camera_code == "TEST-CAM-RESTRICT-DEL").first()
        self.assertIsNotNone(dvr_check)
        self.assertIsNotNone(cam_check)
        self.assertEqual(cam_check.dvr_device_id, dvr_check.id)


if __name__ == "__main__":
    unittest.main()
