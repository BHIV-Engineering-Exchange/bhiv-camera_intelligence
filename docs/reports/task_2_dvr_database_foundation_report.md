# Task 2 — DVR/NVR Database Foundation Implementation Report

**Project:** Camera Intelligence  
**Scope:** SQLAlchemy Database Models, Alembic Migration, Database Constraints, and Automated Test Suite  
**Status:** Successfully Implemented & Verified  
**Date:** November 20, 2026  

---

## 1. Executive Summary

In accordance with the findings of the architectural audit ([`dvr_nvr_compatibility_architecture_audit.md`](file:///c:/Users/user10/Desktop/Camera_Intelligence/camera_intelligence/docs/reports/dvr_nvr_compatibility_architecture_audit.md)) and the selection of **Option B (Additive Database Schema Foundation)**, this task implemented the physical DVR/NVR storage architecture.

The foundation creates an additive parent entity `dvr_devices` and extends the existing `cameras` table with two nullable foreign/relationship columns (`dvr_device_id` and `channel_number`). Complete backward compatibility is strictly maintained: standalone IP cameras retain `NULL` in both columns with zero functional changes, while multi-channel DVR setups are strictly validated via check constraints, partial unique indexing, and `RESTRICT` deletion rules.

All 10 database-level test scenarios passed with 100% success, and Alembic upgrade/downgrade/upgrade cycles were verified with zero schema drift (`alembic check` reported `"No new upgrade operations detected"`).

---

## 2. Files Created & Modified

### Files Created
1. [`server/app/models/dvr_device.py`](file:///c:/Users/user10/Desktop/Camera_Intelligence/camera_intelligence/server/app/models/dvr_device.py): Declarative SQLAlchemy model for physical DVR/NVR hardware devices.
2. [`server/migrations/versions/0154343f75f2_add_dvr_devices_and_camera_dvr_fields.py`](file:///c:/Users/user10/Desktop/Camera_Intelligence/camera_intelligence/server/migrations/versions/0154343f75f2_add_dvr_devices_and_camera_dvr_fields.py): Additive Alembic migration with bidirectional `upgrade()` and `downgrade()` routines.
3. [`tests/test_dvr_database_foundation.py`](file:///c:/Users/user10/Desktop/Camera_Intelligence/camera_intelligence/tests/test_dvr_database_foundation.py): Automated 10-scenario database verification test suite.

### Files Modified
1. [`server/app/models/camera.py`](file:///c:/Users/user10/Desktop/Camera_Intelligence/camera_intelligence/server/app/models/camera.py): Added nullable `dvr_device_id` and `channel_number` attributes, `ck_camera_channel_number_positive`, `ck_camera_dvr_channel_pair`, partial unique index `uq_camera_dvr_channel`, and `dvr_device` relationship.
2. [`server/app/models/location.py`](file:///c:/Users/user10/Desktop/Camera_Intelligence/camera_intelligence/server/app/models/location.py): Added `dvr_devices` relationship to enable location-scoped device queries.
3. [`server/app/models/__init__.py`](file:///c:/Users/user10/Desktop/Camera_Intelligence/camera_intelligence/server/app/models/__init__.py): Registered `DVRDevice` model and added to `__all__`.
4. [`server/migrations/env.py`](file:///c:/Users/user10/Desktop/Camera_Intelligence/camera_intelligence/server/migrations/env.py): Imported `DVRDevice` into migration environment metadata.

---

## 3. Database Schema Modifications

### Migration Revision ID: `0154343f75f2`
- **Revises:** `573e887c33ec` (`create_initial_v1_schema`)
- **Title:** `add_dvr_devices_and_camera_dvr_fields`

### New Table: `dvr_devices`
| Column Name | Type | Nullable | Default | Constraints / Foreign Keys |
| :--- | :--- | :--- | :--- | :--- |
| `id` | `INTEGER` | `False` | Autoincrement | Primary Key (`ix_dvr_devices_id`) |
| `location_id` | `INTEGER` | `False` | None | Foreign Key -> `locations.id` (`ondelete="RESTRICT"`, indexed) |
| `device_code` | `VARCHAR(100)` | `False` | None | Unique Index (`ix_dvr_devices_device_code`) |
| `name` | `VARCHAR(150)` | `False` | None | |
| `vendor_profile`| `VARCHAR(50)` | `False` | `'hikvision'` | `ck_dvr_device_vendor_profile` |
| `host` | `VARCHAR(255)` | `False` | None | Host IP or FQDN |
| `rtsp_port` | `INTEGER` | `False` | `554` | `ck_dvr_device_rtsp_port` |
| `http_port` | `INTEGER` | `True` | `NULL` | `ck_dvr_device_http_port` |
| `credential_secret_ref` | `VARCHAR(255)` | `True` | `NULL` | Secure vault/env pointer |
| `channel_count` | `INTEGER` | `False` | None | `ck_dvr_device_channel_count` |
| `substream_enabled` | `BOOLEAN` | `False` | `True` | Enables downscaled AI streaming |
| `is_active` | `BOOLEAN` | `False` | `True` | Soft-deactivation flag |
| `created_at` | `TIMESTAMPTZ` | `False` | `now()` | Audit timestamp |
| `updated_at` | `TIMESTAMPTZ` | `False` | `now()` | Auto-updating timestamp |

### Extended Columns in `cameras`
| Column Name | Type | Nullable | Default | Constraints / Foreign Keys |
| :--- | :--- | :--- | :--- | :--- |
| `dvr_device_id` | `INTEGER` | `True` | `NULL` | Foreign Key -> `dvr_devices.id` (`ondelete="RESTRICT"`, indexed) |
| `channel_number`| `INTEGER` | `True` | `NULL` | `ck_camera_channel_number_positive` |

---

## 4. Constraints and Indexes Created

### 1. `dvr_devices` Constraints
- **`ck_dvr_device_channel_count`**: `CHECK (channel_count >= 1 AND channel_count <= 128)`
- **`ck_dvr_device_rtsp_port`**: `CHECK (rtsp_port >= 1 AND rtsp_port <= 65535)`
- **`ck_dvr_device_http_port`**: `CHECK (http_port IS NULL OR (http_port >= 1 AND http_port <= 65535))`
- **`ck_dvr_device_vendor_profile`**: `CHECK (vendor_profile IN ('hikvision', 'dahua', 'uniview', 'hanwha', 'custom_rtsp', 'onvif'))`
- **`fk_dvr_devices_location_id`**: Foreign key to `locations.id` with `RESTRICT` deletion.

### 2. `cameras` Constraints & Indexes
- **`ck_camera_channel_number_positive`**: `CHECK (channel_number IS NULL OR channel_number > 0)`
- **`ck_camera_dvr_channel_pair`**: `CHECK (((dvr_device_id IS NULL AND channel_number IS NULL) OR (dvr_device_id IS NOT NULL AND channel_number IS NOT NULL)))`
  - Enforces that standalone IP cameras have both fields `NULL`, while DVR channel cameras must provide both `dvr_device_id` and `channel_number`.
- **`uq_camera_dvr_channel`** (Partial Unique Index):  
  `CREATE UNIQUE INDEX uq_camera_dvr_channel ON cameras (dvr_device_id, channel_number) WHERE dvr_device_id IS NOT NULL`
  - Guarantees that Channel 1 on DVR A cannot be assigned to more than one camera record, while allowing DVR B to independently assign Channel 1.
- **`fk_cameras_dvr_device_id`**: Foreign key to `dvr_devices.id` with `RESTRICT` deletion.

---

## 5. Automated Verification Results

### Dedicated Test Suite: `tests/test_dvr_database_foundation.py`

| # | Test Scenario | Verified Behavior | Result |
| :-: | :--- | :--- | :-: |
| 1 | `test_01_create_dvr_device` | Creates `DVRDevice` with full attributes, defaults, and location relationship. | **PASS** |
| 2 | `test_02_multiple_channels_belong_to_one_dvr` | Associates 4 camera channels to 1 DVR device; validates `dvr.cameras` and `cam.dvr_device`. | **PASS** |
| 3 | `test_03_duplicate_channel_number_rejected` | Rejects duplicate `channel_number=1` on the same DVR device via partial unique index. | **PASS** |
| 4 | `test_04_different_dvrs_same_channel_number` | Allows different DVR devices (DVR A, DVR B) to use the same channel number (`1`). | **PASS** |
| 5 | `test_05_standalone_ip_camera_null_dvr_fields` | Verifies standalone IP camera works with `dvr_device_id=None` and `channel_number=None`. | **PASS** |
| 6 | `test_06_dvr_channel_camera_requires_both_fields` | Verifies check constraint rejects `dvr_device_id` without `channel_number` and vice-versa. | **PASS** |
| 7 | `test_07_invalid_channel_number_rejected` | Rejects channel numbers `0` and negative values (`-1`). | **PASS** |
| 8 | `test_08_invalid_channel_counts_and_constraints_rejected` | Rejects channel counts `0` and `129`, unsupported vendor profiles, and invalid ports. | **PASS** |
| 9 | `test_09_existing_camera_foreign_key_relationships_intact` | Verifies DVR channel camera links cleanly to `WorkstationZone`, `DetectionEvent`, and `Alert`. | **PASS** |
| 10 | `test_10_dvr_deletion_restricted_when_cameras_exist` | Confirms `ondelete="RESTRICT"` prevents accidental deletion of DVR with child cameras. | **PASS** |

### Migration Verification Results
- **Upgrade:** `alembic upgrade head` executed cleanly (`573e887c33ec -> 0154343f75f2`).
- **Downgrade:** `alembic downgrade 573e887c33ec` reversed all additions and constraints without error.
- **Re-Upgrade:** `alembic upgrade head` re-applied all additions successfully.
- **Schema Parity:** `alembic check` output:
  ```text
  No new upgrade operations detected.
  ```

### Regression Verification Suite
Executed 98 unit and integration tests across management, zone, camera, workstation session lifecycle, event ingestion, and DVR test suites:
```text
Ran 98 tests in 1.024s. OK.
```

---

## 6. Backward Compatibility & Unresolved Issues

- **Standalone IP Cameras:** Confirmed 100% backward compatible. Existing queries, inserts, and updates without DVR fields behave identically.
- **Foreign Keys & Integrity:** Historical detection events, workstation sessions, and alerts remain fully protected.
- **Unresolved Issues:** None. Database foundation is complete, verified, and ready for subsequent API layer development.
