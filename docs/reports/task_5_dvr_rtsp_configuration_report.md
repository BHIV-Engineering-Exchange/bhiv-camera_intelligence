# Task 5 — DVR/NVR Vendor-Specific RTSP Configuration and URL Resolution Report

## Executive Summary

Task 5 delivers a vendor-aware, secure RTSP configuration and URL resolution system for DVR/NVR-connected cameras within the `Camera Intelligence` platform. The service dynamically resolves physical RTSP streaming paths across major security video dialects (Hikvision, Dahua, Uniview, Hanwha, ONVIF, and custom RTSP) while strictly preserving credential secrecy and maintaining 100% backward compatibility with standalone IP cameras and the existing edge AI pipeline.

All 21 dedicated verification scenarios and all 182 existing regression tests (203 tests total) passed with exit code 0. Zero database schema drift was detected (`No new upgrade operations detected`).

---

## 1. RTSP Resolver Architecture

The RTSP resolution layer is implemented in [`server/app/services/rtsp_resolver.py`](file:///c:/Users/user10/Desktop/Camera_Intelligence/camera_intelligence/server/app/services/rtsp_resolver.py). It operates as a modular, standalone service decoupled from direct database or network dependencies.

```
                      +---------------------------------------+
                      |       Caller (REST API / Worker)     |
                      +---------------------------------------+
                                          |
                                          v
+-----------------------------------------------------------------------------------+
|                            RTSPResolver Service                                   |
|                                                                                   |
|  1. Validate Status & Ownership (dvr.is_active, channel.is_active, dvr_id match)  |
|  2. Validate Network Params (host, port: 1-65535, stream_type)                     |
|  3. Validate Substream Policy (substream_enabled check)                           |
|  4. Dialect Engine (Hikvision / Dahua / Uniview / Hanwha / ONVIF / Custom)        |
|  5. Placeholder Token Mapping ({channel}, {channel_token}, {subtype}, etc.)      |
|  6. Template Sanitization & Path Synthesis                                        |
+-----------------------------------------------------------------------------------+
             |                                                  |
             v                                                  v
+-----------------------------+               +-------------------------------------+
|  EnvCredentialResolver      |               |         ResolvedRTSPStream          |
|                             |               |                                     |
| - Secret pointer lookup     |               | - safe_rtsp_url (No credentials)    |
| - Vault / Env resolution    |               | - connection_uri (In-memory auth)   |
| - Redaction & sanitization  |               | - __repr__ masks passwords (***)    |
+-----------------------------+               +-------------------------------------+
```

### Key Components

1. **`RTSPResolver`**: Core engine that accepts DVR metadata and channel settings, performs validation, and formats the RTSP URL based on vendor dialect templates.
2. **`CredentialResolver` (Interface) & `EnvCredentialResolver`**: Resolves credential references without storing plaintext passwords in the database. Supports `{REF}_USER`/`{REF}_PASS` env vars, colon-separated strings, JSON dictionaries, or custom lookup callables.
3. **`ResolvedRTSPStream` (Dataclass)**: Encapsulates both public safe URL configurations and internal connection URIs. Overrides `__repr__` and `__str__` to automatically mask credentials with `***` across all logging or tracebacks.
4. **Custom Exceptions**:
   - `RTSPResolverError`: Root exception.
   - `RTSPConfigurationError`: Invalid host, port out of range, inactive DVR/channel, disabled substream, or ownership mismatches.
   - `TemplateValidationError`: Malformed templates, directory traversal (`..`), protocol schemes (`rtsp://`), or disallowed placeholders.
   - `CredentialResolutionError`: Unresolvable or malformed secret references. Exception messages never expose secret contents.

---

## 2. Supported Vendor Profiles & Path Templates

| Vendor Profile | Verified Default RTSP Path Template | Token Resolution Rules | Template Override Allowed? | Verified Status |
| :--- | :--- | :--- | :--- | :--- |
| **`hikvision`** | `/Streaming/Channels/{channel_token}` | `channel_token = (channel_number * 100) + (1 if mainstream else 2)`<br>e.g., Ch 1 Main = `101`, Ch 1 Sub = `102`, Ch 16 Main = `1601` | Yes | Verified Standard Dialect |
| **`dahua`** | `/cam/realmonitor?channel={channel}&subtype={subtype}` | `channel = channel_number`<br>`subtype = 0` (main) or `1` (sub) | Yes | Verified Standard Dialect |
| **`uniview`** | `/unicast/c{channel}/s{stream_id}/live` | `channel = channel_number`<br>`stream_id = 0` (main) or `1` (sub) | Yes | Verified Standard Dialect |
| **`hanwha`** | `/profile{stream_id}/media.smp?channel={channel}` | `channel = channel_number`<br>`stream_id = 1` (main) or `2` (sub) | Yes | Verified Standard Dialect |
| **`onvif`** | `/onvif-media/media.amp?profile=profile_{channel}_{stream_type}` | `channel = channel_number`<br>`stream_type = mainstream` or `substream` | Yes | ONVIF Standard Profile Dialect |
| **`custom_rtsp`** | Requires explicit `rtsp_path_template` | Formatted against provided template using allowed placeholders | Required | Device-Specific (Requires Template) |

### Explicit Device-Specific Overrides
Any DVR device—regardless of vendor—can define an optional `rtsp_path_template` on the `dvr_devices` table. If specified, the custom template overrides the vendor default while still benefiting from vendor-aware token substitutions.

---

## 3. Mainstream and Substream Selection

The resolver strictly enforces stream selection policy:
- **`mainstream`**: Generates full-resolution streaming paths intended for detailed analysis, recording, and snapshots.
- **`substream`**: Generates lower-bandwidth streaming paths intended for continuous background AI ingestion.
- **Disabled Substream Enforcement**: If a caller requests `stream_type=substream` on a DVR where `substream_enabled=False`, the system immediately rejects the request with an `RTSPConfigurationError` (HTTP 400 Bad Request). **The system never silently falls back to mainstream.**

---

## 4. Channel Numbering Conventions

Different manufacturers treat DVR channel indexing differently:
- **Hikvision**: Channels map to an encoded 3- or 4-digit token: `(channel * 100) + stream_suffix`. Channel 1 is `101`/`102`, channel 16 is `1601`/`1602`.
- **Dahua**: Human-readable channel number passed as query parameter `channel={channel}`, starting at 1.
- **Uniview**: Passed as path parameter `c{channel}`, starting at 1.
- **Hanwha**: Passed as query parameter `channel={channel}` with profile prefix `profile1`/`profile2`.

The resolver supports all these mapping conventions cleanly using placeholder substitutions:
- `{channel}` / `{channel_number}`: Human-readable 1-based integer.
- `{channel_token}`: Hikvision-style calculated token.
- `{subtype}`: 0 for mainstream, 1 for substream.
- `{stream_id}`: Dialect stream identifier (0/1 for Uniview, 1/2 for Hanwha).
- `{stream_type}`: `"mainstream"` or `"substream"`.

---

## 5. Secure Credential Resolution & Redaction

Security requirements were implemented with zero tolerance for credential leakage:

1. **Database Purity**: No raw passwords or usernames are stored in the database. The `dvr_devices.credential_secret_ref` stores reference keys (e.g., `DVR_HQ_SECRET_REF` or `vault:dvr_core_auth`).
2. **API Separation**: Public API responses (`DVRChannelRTSPConfigResponse`) only return `safe_rtsp_url` (e.g. `rtsp://192.168.1.50:554/Streaming/Channels/101`) and a boolean flag `has_credential_configured: bool`. Raw credentials, secret references, and authenticated URLs are excluded.
3. **In-Memory Connection URI**: Authenticated connection URIs (`rtsp://user:pass@host:port/path`) are constructed solely in memory within `ResolvedRTSPStream.connection_uri` for direct consumption by stream ingestion adapters.
4. **Sanitized Diagnostic Output**: `ResolvedRTSPStream.__repr__` and `__str__` mask all credentials using `sanitize_rtsp_url()`. Any accidental logging of the object renders `rtsp://user:***@host:port/path`.
5. **Sanitized Exception Messages**: When secret resolution fails, exception messages report only the reference pointer name, never credential fragments or vault internals.

---

## 6. Backend API Integration

### Endpoint Specification

`GET /api/v1/dvr-devices/{dvr_id}/channels/{channel_id}/rtsp-config`

#### Query Parameters
- `stream_type`: `mainstream` (default) or `substream` (regex: `^(mainstream|substream)$`).

#### Authorization & Scoping
- Requires `viewer` role or higher.
- Requires location access to the DVR's assigned location (`has_location_access`).
- Validates that the requested camera channel actually belongs to the specified DVR device (`channel.dvr_device_id == dvr.id`).
- Validates operational status (`dvr.is_active` and `camera.is_active`).

#### Response Schema (`DVRChannelRTSPConfigResponse`)

```json
{
  "dvr_id": 1,
  "channel_id": 10,
  "camera_code": "CAM-HQ-01",
  "channel_number": 1,
  "stream_type": "mainstream",
  "vendor_profile": "hikvision",
  "host": "192.168.1.50",
  "rtsp_port": 554,
  "rtsp_path": "/Streaming/Channels/101",
  "safe_rtsp_url": "rtsp://192.168.1.50:554/Streaming/Channels/101",
  "substream_available": true,
  "has_credential_configured": true,
  "is_active": true
}
```

---

## 7. Preservation of Existing IP Camera Functionality

Standalone IP cameras remain completely unaffected:
- Existing `cameras` table schema allows `dvr_device_id` and `channel_number` to remain `NULL`.
- Standalone IP cameras continue using direct `stream_secret_ref` and `stream_type="rtsp"`.
- Edge client configuration synchronization (`ai_engine/client/config_client.py`) and worker ingestion (`ai_engine/stream/rtsp_worker.py`) continue to operate with standalone cameras without regression.

---

## 8. Files Created and Modified

| File | Type | Change Description |
| :--- | :--- | :--- |
| [`server/app/models/dvr_device.py`](file:///c:/Users/user10/Desktop/Camera_Intelligence/camera_intelligence/server/app/models/dvr_device.py) | Modified | Added `rtsp_path_template` nullable column (VARCHAR 255). |
| [`server/migrations/versions/34469f4e817c_add_rtsp_path_template_to_dvr_devices.py`](file:///c:/Users/user10/Desktop/Camera_Intelligence/camera_intelligence/server/migrations/versions/34469f4e817c_add_rtsp_path_template_to_dvr_devices.py) | Created | Alembic migration for adding `rtsp_path_template` column. |
| [`server/app/schemas/dvr_device.py`](file:///c:/Users/user10/Desktop/Camera_Intelligence/camera_intelligence/server/app/schemas/dvr_device.py) | Modified | Added `validate_rtsp_template`, template fields on `DVRDeviceBase`/`Update`/`Response`, and `DVRChannelRTSPConfigResponse`. |
| [`server/app/services/dvr_service.py`](file:///c:/Users/user10/Desktop/Camera_Intelligence/camera_intelligence/server/app/services/dvr_service.py) | Modified | Updated `create_dvr_device`, `update_dvr_device`, and `format_dvr_device` to support `rtsp_path_template`. |
| [`server/app/services/rtsp_resolver.py`](file:///c:/Users/user10/Desktop/Camera_Intelligence/camera_intelligence/server/app/services/rtsp_resolver.py) | Created | New dedicated RTSP resolver, credential resolvers, URL sanitizers, and exceptions. |
| [`server/app/api/v1/endpoints/dvr_devices.py`](file:///c:/Users/user10/Desktop/Camera_Intelligence/camera_intelligence/server/app/api/v1/endpoints/dvr_devices.py) | Modified | Added `GET /{dvr_id}/channels/{channel_id}/rtsp-config` endpoint with location check and resolver integration. |
| [`tests/test_dvr_rtsp_resolver.py`](file:///c:/Users/user10/Desktop/Camera_Intelligence/camera_intelligence/tests/test_dvr_rtsp_resolver.py) | Created | 21 dedicated verification tests covering all Task 5 scenarios. |
| [`tests/test_dvr_device_apis.py`](file:///c:/Users/user10/Desktop/Camera_Intelligence/camera_intelligence/tests/test_dvr_device_apis.py) | Modified | Added CRUD and Pydantic validation tests for `rtsp_path_template`. |

---

## 9. Verification & Regression Test Results

### Dedicated Test Suite: `tests/test_dvr_rtsp_resolver.py`
Command: `./server/.venv/Scripts/python -m unittest tests/test_dvr_rtsp_resolver.py`
- **Tests Collected:** 21
- **Passed:** 21
- **Failed:** 0
- **Errors:** 0
- **Duration:** 0.302s
- **Exit Code:** 0

Coverage includes:
1. Valid DVR RTSP configuration resolution.
2. Host and RTSP port resolution.
3. Vendor profile selection (`hikvision`, `dahua`, `uniview`, `hanwha`, `onvif`, `custom_rtsp`).
4. Mainstream URL resolution across all dialect formats.
5. Substream URL resolution across all dialect formats.
6. Substream disabled validation (strict rejection without silent fallback).
7. Correct channel-number substitution across multi-digit channel counts.
8. Different channel-number mapping conventions (`101`/`102` vs `subtype=0`/`1` vs `c1/s0`).
9. Custom RTSP template validation (valid syntax accepted; traversal, protocol schemes, and invalid placeholders rejected).
10. Unsupported vendor profile rejection.
11. Missing RTSP path template rejection on `custom_rtsp`.
12. Missing credential reference handling (clean safe URL, `has_credential_configured=False`).
13. Invalid credential resolution error handling without leaking secrets.
14. Credential redaction in logs, repr, and error representations (`user:***@`).
15. Strict credential absence in public API responses.
16. Invalid host (blank, protocol scheme in host) and port (out of range, zero) validation.
17. Inactive DVR device rejection.
18. Inactive camera channel rejection.
19. Channel-to-DVR ownership verification (foreign channel rejection).
20. Existing standalone IP camera configuration and API compatibility.
21. REST API endpoint location authorization (HTTP 403), not found (HTTP 404), and validation (HTTP 400).

### Full Regression Suite: 13 Modules
Command:
```powershell
./server/.venv/Scripts/python -m unittest `
    tests/test_dvr_rtsp_resolver.py `
    tests/test_dvr_channel_apis.py `
    tests/test_dvr_device_apis.py `
    tests/test_dvr_database_foundation.py `
    tests/test_camera_apis.py `
    tests/test_management_apis.py `
    tests/test_event_apis.py `
    tests/test_live_monitoring_integration.py `
    tests/test_workstation_inactivity.py `
    tests/test_workstation_session_lifecycle.py `
    tests/test_edge_service_dispatcher.py `
    tests/test_edge_video_bridge.py `
    tests/test_stream_manager_pipeline.py
```
- **Total Tests Collected:** 203
- **Passed:** 203
- **Failed:** 0
- **Errors:** 0
- **Duration:** 25.644s
- **Exit Code:** 0

---

## 10. Known Limitations & Physical DVR Validation Steps

### Known Limitations
1. **Model/Firmware Variations**: While Hikvision, Dahua, Uniview, and Hanwha standard dialects are implemented per manufacturer documentation, individual legacy firmware versions or multi-sensor cameras may use non-standard profile names (e.g. `ch01/0`). Such units should be configured using `vendor_profile="custom_rtsp"` with an explicit `rtsp_path_template`.
2. **Network Transport**: The resolver computes syntactically correct stream URIs. Network-level reachability (firewalls, NAT, RTSP over TCP vs UDP) depends on the physical edge deployment environment.
3. **Physical Hardware Distinction**: **All automated tests in Task 5 were executed using mocked credentials and unit/integration test fixtures.** No live RTSP streaming was initiated, and compatibility has not yet been physically verified against live DVR hardware.

### Steps Needed to Validate Against Physical DVR Hardware
When a physical DVR/NVR unit is made available on the testbed network:
1. Register the device via `POST /api/v1/dvr-devices` with its actual IP, RTSP port (typically 554), and credential secret reference (e.g. `DVR_SITE_LAB_REF`).
2. Attach physical channels via `POST /api/v1/dvr-devices/{id}/channels`.
3. Invoke `GET /api/v1/dvr-devices/{id}/channels/{channel_id}/rtsp-config` to verify the generated `safe_rtsp_url`.
4. Test stream packet negotiation via a single-frame probe command (e.g., `ffmpeg -rtsp_transport tcp -i "<connection_uri>" -vframes 1 -f null -`).
5. Verify mainstream vs substream resolution with both video feeds in the lab environment.

---

## 11. Conclusion

Task 5 is complete. The system now possesses a robust, secure, and vendor-aware RTSP resolution subsystem ready for edge ingestion integration in subsequent phases, with 100% of existing regression tests passing.
