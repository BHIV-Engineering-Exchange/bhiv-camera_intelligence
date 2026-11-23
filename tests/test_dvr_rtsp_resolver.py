"""
Dedicated Test Suite for DVR/NVR Vendor-Specific RTSP Configuration and URL Resolution
Task 5 Verification

Covers:
1. Valid DVR RTSP configuration.
2. Host and RTSP port resolution.
3. Vendor profile selection (Hikvision, Dahua, Uniview, Hanwha, ONVIF, custom_rtsp).
4. Mainstream resolution.
5. Substream resolution.
6. Substream disabled validation.
7. Correct channel-number substitution.
8. Different channel-number mapping conventions.
9. Custom RTSP template validation.
10. Unsupported vendor configuration.
11. Missing RTSP path template.
12. Missing credential reference.
13. Invalid credential resolution.
14. Credential redaction in logs and errors.
15. No credentials in API responses.
16. Invalid host and port validation.
17. Inactive DVR rejection.
18. Inactive channel rejection.
19. Channel-to-DVR ownership validation.
20. Existing standalone IP camera configuration remains unchanged.
"""

import os
import sys
import unittest
from pathlib import Path
from fastapi import HTTPException

# Ensure paths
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
from app.schemas.dvr_device import DVRChannelRTSPConfigResponse, validate_rtsp_template
from app.services.rtsp_resolver import (
    RTSPResolver,
    resolve_dvr_channel_rtsp,
    EnvCredentialResolver,
    ResolvedRTSPStream,
    RTSPConfigurationError,
    TemplateValidationError,
    CredentialResolutionError,
    sanitize_rtsp_url,
)
from app.api.v1.endpoints.dvr_devices import get_dvr_channel_rtsp_config as get_dvr_channel_rtsp_config_ep
from app.services.camera_service import create_camera, get_camera_by_id


class TestDVRRTSPResolver(unittest.TestCase):
    @classmethod
    def _cleanup_test_data(cls, db):
        db.rollback()
        loc_names = ["RTSP Resolver Facility A", "RTSP Resolver Facility B"]
        locs = db.query(Location).filter(Location.name.in_(loc_names)).all()
        loc_ids = [l.id for l in locs]
        if loc_ids:
            db.query(Camera).filter(Camera.location_id.in_(loc_ids)).delete(synchronize_session=False)
            db.query(DVRDevice).filter(DVRDevice.location_id.in_(loc_ids)).delete(synchronize_session=False)
            db.commit()

            test_user_emails = [
                "admin.rtspa@test.internal",
                "viewer.rtspa@test.internal",
                "viewer.rtspb@test.internal",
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
        assert cls.super_admin is not None, "Super admin user missing from DB!"

        # 2. Locations
        cls.loc_a = Location(
            name="RTSP Resolver Facility A",
            address="100 Stream Ave, Tech Park",
            timezone="UTC",
            is_active=True,
        )
        cls.loc_b = Location(
            name="RTSP Resolver Facility B",
            address="200 Stream Ave, Tech Park",
            timezone="UTC",
            is_active=True,
        )
        cls.db.add_all([cls.loc_a, cls.loc_b])
        cls.db.commit()
        cls.db.refresh(cls.loc_a)
        cls.db.refresh(cls.loc_b)

        # 3. Users
        hashed_pw = get_password_hash("SecretPass123!")
        cls.loc_admin_a = User(
            email="admin.rtspa@test.internal",
            password_hash=hashed_pw,
            full_name="Location Admin A",
            system_role="location_admin",
            is_active=True,
        )
        cls.viewer_a = User(
            email="viewer.rtspa@test.internal",
            password_hash=hashed_pw,
            full_name="Viewer A",
            system_role="viewer",
            is_active=True,
        )
        cls.viewer_b = User(
            email="viewer.rtspb@test.internal",
            password_hash=hashed_pw,
            full_name="Viewer B",
            system_role="viewer",
            is_active=True,
        )
        cls.db.add_all([cls.loc_admin_a, cls.viewer_a, cls.viewer_b])
        cls.db.commit()
        cls.db.refresh(cls.loc_admin_a)
        cls.db.refresh(cls.viewer_a)
        cls.viewer_b = cls.db.query(User).filter(User.email == "viewer.rtspb@test.internal").first()

        # Location mappings
        cls.db.execute(user_locations.insert().values(user_id=cls.loc_admin_a.id, location_id=cls.loc_a.id))
        cls.db.execute(user_locations.insert().values(user_id=cls.viewer_a.id, location_id=cls.loc_a.id))
        cls.db.execute(user_locations.insert().values(user_id=cls.viewer_b.id, location_id=cls.loc_b.id))
        cls.db.commit()

        # 4. Mock test credentials in environment
        os.environ["DVR_HIK_VAULT_REF_USER"] = "hik_admin"
        os.environ["DVR_HIK_VAULT_REF_PASS"] = "HikPass!99"
        os.environ["DVR_JSON_REF"] = '{"username": "dahua_user", "password": "DahuaPassword456"}'
        os.environ["DVR_COLON_REF"] = "uniview_op:UniSecret789"

    @classmethod
    def tearDownClass(cls):
        # Clean up test env vars
        os.environ.pop("DVR_HIK_VAULT_REF_USER", None)
        os.environ.pop("DVR_HIK_VAULT_REF_PASS", None)
        os.environ.pop("DVR_JSON_REF", None)
        os.environ.pop("DVR_COLON_REF", None)

        cls._cleanup_test_data(cls.db)
        cls.db.close()

    # -------------------------------------------------------------------------
    # Scenario 1: Valid DVR RTSP Configuration
    # -------------------------------------------------------------------------
    def test_01_valid_dvr_rtsp_configuration(self):
        dvr = {
            "id": 1,
            "device_code": "DVR-TEST-01",
            "vendor_profile": "hikvision",
            "host": "192.168.1.50",
            "rtsp_port": 554,
            "channel_count": 16,
            "substream_enabled": True,
            "is_active": True,
            "credential_secret_ref": None,
        }
        channel = {
            "id": 10,
            "camera_code": "CAM-TEST-01",
            "channel_number": 1,
            "dvr_device_id": 1,
            "is_active": True,
        }

        resolved = resolve_dvr_channel_rtsp(dvr=dvr, channel=channel, stream_type="mainstream")
        self.assertIsInstance(resolved, ResolvedRTSPStream)
        self.assertEqual(resolved.safe_rtsp_url, "rtsp://192.168.1.50:554/Streaming/Channels/101")
        self.assertEqual(resolved.stream_type, "mainstream")
        self.assertEqual(resolved.vendor_profile, "hikvision")
        self.assertFalse(resolved.has_credential_configured)
        self.assertTrue(resolved.substream_available)

    # -------------------------------------------------------------------------
    # Scenario 2: Host and RTSP Port Resolution
    # -------------------------------------------------------------------------
    def test_02_host_and_rtsp_port_resolution(self):
        dvr = {
            "id": 2,
            "device_code": "DVR-HOST-PORT",
            "vendor_profile": "dahua",
            "host": "dvr.hq.internal.net",
            "rtsp_port": 8554,
            "channel_count": 8,
            "substream_enabled": True,
            "is_active": True,
            "credential_secret_ref": None,
        }
        channel = {
            "id": 20,
            "camera_code": "CAM-HP-01",
            "channel_number": 3,
            "dvr_device_id": 2,
            "is_active": True,
        }

        resolved = resolve_dvr_channel_rtsp(dvr=dvr, channel=channel, stream_type="mainstream")
        self.assertEqual(resolved.host, "dvr.hq.internal.net")
        self.assertEqual(resolved.rtsp_port, 8554)
        self.assertEqual(resolved.safe_rtsp_url, "rtsp://dvr.hq.internal.net:8554/cam/realmonitor?channel=3&subtype=0")

    # -------------------------------------------------------------------------
    # Scenario 3: Vendor Profile Selection
    # -------------------------------------------------------------------------
    def test_03_vendor_profile_selection(self):
        profiles = ["hikvision", "dahua", "uniview", "hanwha", "onvif"]
        for prof in profiles:
            dvr = {
                "id": 3,
                "device_code": f"DVR-{prof.upper()}",
                "vendor_profile": prof,
                "host": "10.0.0.100",
                "rtsp_port": 554,
                "channel_count": 4,
                "substream_enabled": True,
                "is_active": True,
                "credential_secret_ref": None,
            }
            channel = {
                "id": 30,
                "camera_code": f"CAM-{prof.upper()}",
                "channel_number": 2,
                "dvr_device_id": 3,
                "is_active": True,
            }
            resolved = resolve_dvr_channel_rtsp(dvr=dvr, channel=channel, stream_type="mainstream")
            self.assertEqual(resolved.vendor_profile, prof)
            self.assertTrue(resolved.safe_rtsp_url.startswith("rtsp://10.0.0.100:554/"))

    # -------------------------------------------------------------------------
    # Scenario 4: Mainstream Resolution
    # -------------------------------------------------------------------------
    def test_04_mainstream_resolution(self):
        # Hikvision Ch 1 Main = 101
        hik = resolve_dvr_channel_rtsp(
            dvr={"id": 1, "vendor_profile": "hikvision", "host": "10.1.1.1", "rtsp_port": 554, "channel_count": 8, "substream_enabled": True, "is_active": True},
            channel={"id": 1, "camera_code": "C1", "channel_number": 1, "dvr_device_id": 1, "is_active": True},
            stream_type="mainstream",
        )
        self.assertEqual(hik.rtsp_path, "/Streaming/Channels/101")

        # Dahua Ch 1 Main = subtype=0
        dah = resolve_dvr_channel_rtsp(
            dvr={"id": 1, "vendor_profile": "dahua", "host": "10.1.1.1", "rtsp_port": 554, "channel_count": 8, "substream_enabled": True, "is_active": True},
            channel={"id": 1, "camera_code": "C1", "channel_number": 1, "dvr_device_id": 1, "is_active": True},
            stream_type="mainstream",
        )
        self.assertEqual(dah.rtsp_path, "/cam/realmonitor?channel=1&subtype=0")

        # Uniview Ch 1 Main = s0
        uni = resolve_dvr_channel_rtsp(
            dvr={"id": 1, "vendor_profile": "uniview", "host": "10.1.1.1", "rtsp_port": 554, "channel_count": 8, "substream_enabled": True, "is_active": True},
            channel={"id": 1, "camera_code": "C1", "channel_number": 1, "dvr_device_id": 1, "is_active": True},
            stream_type="mainstream",
        )
        self.assertEqual(uni.rtsp_path, "/unicast/c1/s0/live")

        # Hanwha Ch 1 Main = profile1
        han = resolve_dvr_channel_rtsp(
            dvr={"id": 1, "vendor_profile": "hanwha", "host": "10.1.1.1", "rtsp_port": 554, "channel_count": 8, "substream_enabled": True, "is_active": True},
            channel={"id": 1, "camera_code": "C1", "channel_number": 1, "dvr_device_id": 1, "is_active": True},
            stream_type="mainstream",
        )
        self.assertEqual(han.rtsp_path, "/profile1/media.smp?channel=1")

    # -------------------------------------------------------------------------
    # Scenario 5: Substream Resolution
    # -------------------------------------------------------------------------
    def test_05_substream_resolution(self):
        # Hikvision Ch 1 Sub = 102
        hik = resolve_dvr_channel_rtsp(
            dvr={"id": 1, "vendor_profile": "hikvision", "host": "10.1.1.1", "rtsp_port": 554, "channel_count": 8, "substream_enabled": True, "is_active": True},
            channel={"id": 1, "camera_code": "C1", "channel_number": 1, "dvr_device_id": 1, "is_active": True},
            stream_type="substream",
        )
        self.assertEqual(hik.rtsp_path, "/Streaming/Channels/102")

        # Dahua Ch 1 Sub = subtype=1
        dah = resolve_dvr_channel_rtsp(
            dvr={"id": 1, "vendor_profile": "dahua", "host": "10.1.1.1", "rtsp_port": 554, "channel_count": 8, "substream_enabled": True, "is_active": True},
            channel={"id": 1, "camera_code": "C1", "channel_number": 1, "dvr_device_id": 1, "is_active": True},
            stream_type="substream",
        )
        self.assertEqual(dah.rtsp_path, "/cam/realmonitor?channel=1&subtype=1")

        # Uniview Ch 1 Sub = s1
        uni = resolve_dvr_channel_rtsp(
            dvr={"id": 1, "vendor_profile": "uniview", "host": "10.1.1.1", "rtsp_port": 554, "channel_count": 8, "substream_enabled": True, "is_active": True},
            channel={"id": 1, "camera_code": "C1", "channel_number": 1, "dvr_device_id": 1, "is_active": True},
            stream_type="substream",
        )
        self.assertEqual(uni.rtsp_path, "/unicast/c1/s1/live")

        # Hanwha Ch 1 Sub = profile2
        han = resolve_dvr_channel_rtsp(
            dvr={"id": 1, "vendor_profile": "hanwha", "host": "10.1.1.1", "rtsp_port": 554, "channel_count": 8, "substream_enabled": True, "is_active": True},
            channel={"id": 1, "camera_code": "C1", "channel_number": 1, "dvr_device_id": 1, "is_active": True},
            stream_type="substream",
        )
        self.assertEqual(han.rtsp_path, "/profile2/media.smp?channel=1")

    # -------------------------------------------------------------------------
    # Scenario 6: Substream Disabled Validation
    # -------------------------------------------------------------------------
    def test_06_substream_disabled_validation(self):
        dvr = {
            "id": 6,
            "device_code": "DVR-NO-SUB",
            "vendor_profile": "hikvision",
            "host": "192.168.1.10",
            "rtsp_port": 554,
            "channel_count": 8,
            "substream_enabled": False,  # Disabled
            "is_active": True,
        }
        channel = {
            "id": 60,
            "camera_code": "CAM-60",
            "channel_number": 1,
            "dvr_device_id": 6,
            "is_active": True,
        }

        # Mainstream works
        main_res = resolve_dvr_channel_rtsp(dvr=dvr, channel=channel, stream_type="mainstream")
        self.assertEqual(main_res.stream_type, "mainstream")

        # Substream must be rejected with RTSPConfigurationError
        with self.assertRaises(RTSPConfigurationError) as ctx:
            resolve_dvr_channel_rtsp(dvr=dvr, channel=channel, stream_type="substream")
        self.assertIn("Substream ingestion is disabled", str(ctx.exception))

    # -------------------------------------------------------------------------
    # Scenario 7: Correct Channel Number Substitution
    # -------------------------------------------------------------------------
    def test_07_correct_channel_number_substitution(self):
        channels_to_test = [1, 4, 8, 16, 32]
        for ch_num in channels_to_test:
            dvr = {
                "id": 7,
                "vendor_profile": "dahua",
                "host": "10.0.0.1",
                "rtsp_port": 554,
                "channel_count": 32,
                "substream_enabled": True,
                "is_active": True,
            }
            ch = {
                "id": 700 + ch_num,
                "camera_code": f"CAM-CH-{ch_num}",
                "channel_number": ch_num,
                "dvr_device_id": 7,
                "is_active": True,
            }
            res = resolve_dvr_channel_rtsp(dvr=dvr, channel=ch, stream_type="mainstream")
            self.assertEqual(res.channel_number, ch_num)
            self.assertIn(f"channel={ch_num}", res.rtsp_path)

    # -------------------------------------------------------------------------
    # Scenario 8: Different Channel Number Mapping Conventions
    # -------------------------------------------------------------------------
    def test_08_different_channel_number_mapping_conventions(self):
        # Hikvision Channel 16 -> 1601 (Main), 1602 (Sub)
        hik_main = resolve_dvr_channel_rtsp(
            dvr={"id": 8, "vendor_profile": "hikvision", "host": "10.0.0.1", "rtsp_port": 554, "channel_count": 32, "substream_enabled": True, "is_active": True},
            channel={"id": 81, "camera_code": "C16", "channel_number": 16, "dvr_device_id": 8, "is_active": True},
            stream_type="mainstream",
        )
        self.assertEqual(hik_main.rtsp_path, "/Streaming/Channels/1601")

        hik_sub = resolve_dvr_channel_rtsp(
            dvr={"id": 8, "vendor_profile": "hikvision", "host": "10.0.0.1", "rtsp_port": 554, "channel_count": 32, "substream_enabled": True, "is_active": True},
            channel={"id": 81, "camera_code": "C16", "channel_number": 16, "dvr_device_id": 8, "is_active": True},
            stream_type="substream",
        )
        self.assertEqual(hik_sub.rtsp_path, "/Streaming/Channels/1602")

        # Dahua uses explicit query args channel=16&subtype=0
        dah_main = resolve_dvr_channel_rtsp(
            dvr={"id": 8, "vendor_profile": "dahua", "host": "10.0.0.1", "rtsp_port": 554, "channel_count": 32, "substream_enabled": True, "is_active": True},
            channel={"id": 81, "camera_code": "C16", "channel_number": 16, "dvr_device_id": 8, "is_active": True},
            stream_type="mainstream",
        )
        self.assertEqual(dah_main.rtsp_path, "/cam/realmonitor?channel=16&subtype=0")

    # -------------------------------------------------------------------------
    # Scenario 9: Custom RTSP Template Validation
    # -------------------------------------------------------------------------
    def test_09_custom_rtsp_template_validation(self):
        # Valid custom template
        valid_template = "/h264/ch{channel_number}/{stream_type}/stream.sdp"
        validate_rtsp_template(valid_template)

        dvr = {
            "id": 9,
            "device_code": "DVR-CUSTOM",
            "vendor_profile": "custom_rtsp",
            "rtsp_path_template": valid_template,
            "host": "192.168.10.5",
            "rtsp_port": 554,
            "channel_count": 8,
            "substream_enabled": True,
            "is_active": True,
        }
        ch = {
            "id": 90,
            "camera_code": "CAM-C9",
            "channel_number": 4,
            "dvr_device_id": 9,
            "is_active": True,
        }
        res = resolve_dvr_channel_rtsp(dvr=dvr, channel=ch, stream_type="mainstream")
        self.assertEqual(res.rtsp_path, "/h264/ch4/mainstream/stream.sdp")
        self.assertEqual(res.safe_rtsp_url, "rtsp://192.168.10.5:554/h264/ch4/mainstream/stream.sdp")

        # Invalid: Missing leading slash
        with self.assertRaises(ValueError):
            validate_rtsp_template("stream/ch{channel}")

        # Invalid: Scheme in template
        with self.assertRaises(ValueError):
            validate_rtsp_template("rtsp://localhost:554/ch{channel}")

        # Invalid: Traversal
        with self.assertRaises(ValueError):
            validate_rtsp_template("/streams/../../etc/passwd/{channel}")

        # Invalid: Disallowed placeholder
        with self.assertRaises(ValueError):
            validate_rtsp_template("/streams/{forbidden_placeholder}")

    # -------------------------------------------------------------------------
    # Scenario 10: Unsupported Vendor Configuration
    # -------------------------------------------------------------------------
    def test_10_unsupported_vendor_configuration(self):
        dvr = {
            "id": 10,
            "vendor_profile": "unsupported_brand",
            "host": "10.0.0.1",
            "rtsp_port": 554,
            "channel_count": 4,
            "substream_enabled": True,
            "is_active": True,
        }
        ch = {
            "id": 100,
            "camera_code": "CAM-UNSUP",
            "channel_number": 1,
            "dvr_device_id": 10,
            "is_active": True,
        }
        with self.assertRaises(RTSPConfigurationError) as ctx:
            resolve_dvr_channel_rtsp(dvr=dvr, channel=ch)
        self.assertIn("Unsupported vendor profile", str(ctx.exception))

    # -------------------------------------------------------------------------
    # Scenario 11: Missing RTSP Path Template
    # -------------------------------------------------------------------------
    def test_11_missing_rtsp_path_template(self):
        dvr = {
            "id": 11,
            "vendor_profile": "custom_rtsp",
            "rtsp_path_template": None,  # Required for custom_rtsp
            "host": "10.0.0.1",
            "rtsp_port": 554,
            "channel_count": 4,
            "substream_enabled": True,
            "is_active": True,
        }
        ch = {
            "id": 110,
            "camera_code": "CAM-NO-TEMPLATE",
            "channel_number": 1,
            "dvr_device_id": 11,
            "is_active": True,
        }
        with self.assertRaises(RTSPConfigurationError) as ctx:
            resolve_dvr_channel_rtsp(dvr=dvr, channel=ch)
        self.assertIn("requires an explicit rtsp_path_template", str(ctx.exception))

    # -------------------------------------------------------------------------
    # Scenario 12: Missing Credential Reference
    # -------------------------------------------------------------------------
    def test_12_missing_credential_reference(self):
        dvr = {
            "id": 12,
            "vendor_profile": "hikvision",
            "host": "10.0.0.1",
            "rtsp_port": 554,
            "channel_count": 4,
            "substream_enabled": True,
            "is_active": True,
            "credential_secret_ref": None,  # No credentials configured
        }
        ch = {
            "id": 120,
            "camera_code": "CAM-NO-CRED",
            "channel_number": 1,
            "dvr_device_id": 12,
            "is_active": True,
        }
        res = resolve_dvr_channel_rtsp(dvr=dvr, channel=ch)
        self.assertFalse(res.has_credential_configured)
        self.assertEqual(res.safe_rtsp_url, "rtsp://10.0.0.1:554/Streaming/Channels/101")
        self.assertEqual(res.connection_uri, "rtsp://10.0.0.1:554/Streaming/Channels/101")

    # -------------------------------------------------------------------------
    # Scenario 13: Invalid Credential Resolution
    # -------------------------------------------------------------------------
    def test_13_invalid_credential_resolution(self):
        dvr = {
            "id": 13,
            "vendor_profile": "hikvision",
            "host": "10.0.0.1",
            "rtsp_port": 554,
            "channel_count": 4,
            "substream_enabled": True,
            "is_active": True,
            "credential_secret_ref": "NONEXISTENT_SECRET_POINTER",
        }
        ch = {
            "id": 130,
            "camera_code": "CAM-BAD-REF",
            "channel_number": 1,
            "dvr_device_id": 13,
            "is_active": True,
        }
        with self.assertRaises(CredentialResolutionError) as ctx:
            resolve_dvr_channel_rtsp(dvr=dvr, channel=ch)
        self.assertIn("Failed to resolve credential secret reference", str(ctx.exception))
        self.assertIn("NONEXISTENT_SECRET_POINTER", str(ctx.exception))

    # -------------------------------------------------------------------------
    # Scenario 14: Credential Redaction in Logs and Errors
    # -------------------------------------------------------------------------
    def test_14_credential_redaction_in_logs_and_errors(self):
        # 1. Verify EnvCredentialResolver resolves pair
        dvr = {
            "id": 14,
            "vendor_profile": "hikvision",
            "host": "192.168.1.55",
            "rtsp_port": 554,
            "channel_count": 4,
            "substream_enabled": True,
            "is_active": True,
            "credential_secret_ref": "DVR_HIK_VAULT_REF",
        }
        ch = {
            "id": 140,
            "camera_code": "CAM-REDACT",
            "channel_number": 1,
            "dvr_device_id": 14,
            "is_active": True,
        }
        res = resolve_dvr_channel_rtsp(dvr=dvr, channel=ch)
        self.assertTrue(res.has_credential_configured)

        # Connection URI in memory has credentials (URL-encoded)
        self.assertIn("HikPass", res.connection_uri)
        self.assertIn("hik_admin", res.connection_uri)

        # String representation MUST redact password
        repr_str = repr(res)
        self.assertNotIn("HikPass", repr_str)
        self.assertNotIn("HikPass%2199", repr_str)
        self.assertIn("hik_admin:***@", repr_str)

        # sanitize_rtsp_url directly
        sanitized = sanitize_rtsp_url("rtsp://admin:VerySecretPassword123@10.0.0.1:554/stream")
        self.assertEqual(sanitized, "rtsp://admin:***@10.0.0.1:554/stream")

    # -------------------------------------------------------------------------
    # Scenario 15: No Credentials in API Responses
    # -------------------------------------------------------------------------
    def test_15_no_credentials_in_api_responses(self):
        # Create physical DVR in DB for API test
        dvr_db = DVRDevice(
            name="API Test DVR",
            device_code="DVR-API-RESP-01",
            location_id=self.loc_a.id,
            vendor_profile="hikvision",
            host="192.168.1.80",
            rtsp_port=554,
            credential_secret_ref="DVR_HIK_VAULT_REF",
            channel_count=4,
            substream_enabled=True,
            is_active=True,
        )
        self.db.add(dvr_db)
        self.db.commit()
        self.db.refresh(dvr_db)

        cam_db = Camera(
            name="API Test Channel",
            camera_code="CAM-API-RESP-01",
            location_id=self.loc_a.id,
            dvr_device_id=dvr_db.id,
            channel_number=1,
            camera_role="general",
            stream_type="rtsp",
            connection_status="online",
            is_active=True,
        )
        self.db.add(cam_db)
        self.db.commit()
        self.db.refresh(cam_db)

        # Call endpoint directly with viewer authorized for location A
        resp = get_dvr_channel_rtsp_config_ep(
            dvr_id=dvr_db.id,
            channel_id=cam_db.id,
            current_user=self.viewer_a,
            db=self.db,
            stream_type="mainstream",
        )

        self.assertIsInstance(resp, DVRChannelRTSPConfigResponse)
        # Check safe URL has no credentials
        self.assertEqual(resp.safe_rtsp_url, "rtsp://192.168.1.80:554/Streaming/Channels/101")
        self.assertNotIn("@", resp.safe_rtsp_url)
        self.assertNotIn("HikPass!99", resp.safe_rtsp_url)
        self.assertNotIn("hik_admin", resp.safe_rtsp_url)

        # Check dump contains no secret or connection_uri fields
        dump = resp.model_dump()
        self.assertNotIn("connection_uri", dump)
        self.assertNotIn("password", dump)
        self.assertNotIn("secret", dump)
        self.assertTrue(dump["has_credential_configured"])

    def test_15b_api_endpoint_location_authorization_and_validation(self):
        # 1. 403 Forbidden for unauthorized user
        dvr_db = self.db.query(DVRDevice).filter(DVRDevice.device_code == "DVR-API-RESP-01").first()
        cam_db = self.db.query(Camera).filter(Camera.camera_code == "CAM-API-RESP-01").first()

        with self.assertRaises(HTTPException) as ctx:
            get_dvr_channel_rtsp_config_ep(
                dvr_id=dvr_db.id,
                channel_id=cam_db.id,
                current_user=self.viewer_b,  # Only authorized for loc_b
                db=self.db,
            )
        self.assertEqual(ctx.exception.status_code, 403)

        # 2. 404 Not Found for non-existent DVR
        with self.assertRaises(HTTPException) as ctx:
            get_dvr_channel_rtsp_config_ep(
                dvr_id=999999,
                channel_id=cam_db.id,
                current_user=self.viewer_a,
                db=self.db,
            )
        self.assertEqual(ctx.exception.status_code, 404)

        # 3. 404 Not Found for non-existent channel
        with self.assertRaises(HTTPException) as ctx:
            get_dvr_channel_rtsp_config_ep(
                dvr_id=dvr_db.id,
                channel_id=999999,
                current_user=self.viewer_a,
                db=self.db,
            )
        self.assertEqual(ctx.exception.status_code, 404)

        # 4. 400 Bad Request if channel belongs to another DVR
        dvr_other = DVRDevice(
            name="Other DVR",
            device_code="DVR-OTHER-01",
            location_id=self.loc_a.id,
            vendor_profile="dahua",
            host="192.168.1.99",
            rtsp_port=554,
            channel_count=4,
            substream_enabled=True,
            is_active=True,
        )
        self.db.add(dvr_other)
        self.db.commit()
        self.db.refresh(dvr_other)

        with self.assertRaises(HTTPException) as ctx:
            get_dvr_channel_rtsp_config_ep(
                dvr_id=dvr_other.id,
                channel_id=cam_db.id,  # cam_db belongs to dvr_db, not dvr_other
                current_user=self.viewer_a,
                db=self.db,
            )
        self.assertEqual(ctx.exception.status_code, 400)
        self.assertIn("does not belong to DVR device", ctx.exception.detail)

        # 5. 400 Bad Request when substream requested on DVR with substream_enabled=False
        dvr_db.substream_enabled = False
        self.db.commit()
        with self.assertRaises(HTTPException) as ctx:
            get_dvr_channel_rtsp_config_ep(
                dvr_id=dvr_db.id,
                channel_id=cam_db.id,
                current_user=self.viewer_a,
                db=self.db,
                stream_type="substream",
            )
        self.assertEqual(ctx.exception.status_code, 400)
        self.assertIn("Substream ingestion is disabled", ctx.exception.detail)
        dvr_db.substream_enabled = True
        self.db.commit()

    # -------------------------------------------------------------------------
    # Scenario 16: Invalid Host and Port Validation
    # -------------------------------------------------------------------------
    def test_16_invalid_host_and_port_validation(self):
        # 1. Blank host
        with self.assertRaises(RTSPConfigurationError):
            resolve_dvr_channel_rtsp(
                dvr={"id": 1, "vendor_profile": "hikvision", "host": "  ", "rtsp_port": 554, "channel_count": 4, "is_active": True},
                channel={"id": 1, "camera_code": "C1", "channel_number": 1, "dvr_device_id": 1, "is_active": True},
            )

        # 2. Host with scheme
        with self.assertRaises(RTSPConfigurationError):
            resolve_dvr_channel_rtsp(
                dvr={"id": 1, "vendor_profile": "hikvision", "host": "rtsp://10.0.0.1", "rtsp_port": 554, "channel_count": 4, "is_active": True},
                channel={"id": 1, "camera_code": "C1", "channel_number": 1, "dvr_device_id": 1, "is_active": True},
            )

        # 3. Port out of range (> 65535)
        with self.assertRaises(RTSPConfigurationError):
            resolve_dvr_channel_rtsp(
                dvr={"id": 1, "vendor_profile": "hikvision", "host": "10.0.0.1", "rtsp_port": 70000, "channel_count": 4, "is_active": True},
                channel={"id": 1, "camera_code": "C1", "channel_number": 1, "dvr_device_id": 1, "is_active": True},
            )

        # 4. Port zero
        with self.assertRaises(RTSPConfigurationError):
            resolve_dvr_channel_rtsp(
                dvr={"id": 1, "vendor_profile": "hikvision", "host": "10.0.0.1", "rtsp_port": 0, "channel_count": 4, "is_active": True},
                channel={"id": 1, "camera_code": "C1", "channel_number": 1, "dvr_device_id": 1, "is_active": True},
            )

    # -------------------------------------------------------------------------
    # Scenario 17: Inactive DVR Rejection
    # -------------------------------------------------------------------------
    def test_17_inactive_dvr_rejection(self):
        dvr = {
            "id": 17,
            "device_code": "DVR-INACTIVE",
            "vendor_profile": "hikvision",
            "host": "10.0.0.1",
            "rtsp_port": 554,
            "channel_count": 4,
            "is_active": False,  # Inactive
        }
        channel = {
            "id": 170,
            "camera_code": "CAM-170",
            "channel_number": 1,
            "dvr_device_id": 17,
            "is_active": True,
        }
        with self.assertRaises(RTSPConfigurationError) as ctx:
            resolve_dvr_channel_rtsp(dvr=dvr, channel=channel)
        self.assertIn("is inactive", str(ctx.exception))

    # -------------------------------------------------------------------------
    # Scenario 18: Inactive Channel Rejection
    # -------------------------------------------------------------------------
    def test_18_inactive_channel_rejection(self):
        dvr = {
            "id": 18,
            "device_code": "DVR-ACTIVE",
            "vendor_profile": "hikvision",
            "host": "10.0.0.1",
            "rtsp_port": 554,
            "channel_count": 4,
            "is_active": True,
        }
        channel = {
            "id": 180,
            "camera_code": "CAM-INACTIVE",
            "channel_number": 1,
            "dvr_device_id": 18,
            "is_active": False,  # Inactive
        }
        with self.assertRaises(RTSPConfigurationError) as ctx:
            resolve_dvr_channel_rtsp(dvr=dvr, channel=channel)
        self.assertIn("is inactive", str(ctx.exception))

    # -------------------------------------------------------------------------
    # Scenario 19: Channel-to-DVR Ownership Validation
    # -------------------------------------------------------------------------
    def test_19_channel_to_dvr_ownership_validation(self):
        dvr = {
            "id": 19,
            "device_code": "DVR-PRIMARY",
            "vendor_profile": "hikvision",
            "host": "10.0.0.1",
            "rtsp_port": 554,
            "channel_count": 4,
            "is_active": True,
        }
        channel_wrong_parent = {
            "id": 190,
            "camera_code": "CAM-ORPHAN",
            "channel_number": 1,
            "dvr_device_id": 999,  # Mismatched DVR ID
            "is_active": True,
        }
        with self.assertRaises(RTSPConfigurationError) as ctx:
            resolve_dvr_channel_rtsp(dvr=dvr, channel=channel_wrong_parent)
        self.assertIn("does not belong to DVR device", str(ctx.exception))

    # -------------------------------------------------------------------------
    # Scenario 20: Existing Standalone IP Camera Configuration Remains Unchanged
    # -------------------------------------------------------------------------
    def test_20_existing_standalone_ip_camera_configuration_remains_unchanged(self):
        # Create a traditional standalone IP camera without DVR
        cam_data = {
            "name": "Standalone Corridor Cam",
            "camera_code": "CAM-STANDALONE-TEST",
            "location_id": self.loc_a.id,
            "camera_role": "general",
            "stream_type": "rtsp",
            "stream_secret_ref": "CAM_CORRIDOR_SECRET",
            "connection_status": "online",
            "is_active": True,
        }
        from app.schemas.camera import CameraCreate
        schema = CameraCreate(**cam_data)
        camera = create_camera(db=self.db, data=schema, current_user=self.loc_admin_a)

        self.assertIsNotNone(camera.id)
        self.assertIsNone(camera.dvr_device_id)
        self.assertIsNone(camera.channel_number)
        self.assertEqual(camera.stream_type, "rtsp")
        self.assertEqual(camera.stream_secret_ref, "CAM_CORRIDOR_SECRET")

        # Verify retrieved camera matches exactly
        retrieved = get_camera_by_id(db=self.db, camera_id=camera.id)
        self.assertIsNotNone(retrieved)
        self.assertIsNone(retrieved.dvr_device_id)
        self.assertEqual(retrieved.camera_code, "CAM-STANDALONE-TEST")


if __name__ == "__main__":
    unittest.main()
