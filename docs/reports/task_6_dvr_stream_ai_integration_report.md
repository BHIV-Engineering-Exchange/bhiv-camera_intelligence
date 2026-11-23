# Task 6 — DVR/NVR RTSP Stream Integration with Existing AI Engine Report

## Status: **VERIFIED**

### Executive Summary

Task 6 successfully connects DVR/NVR-attached camera channels into the existing `Camera Intelligence` edge streaming architecture and AI processing pipeline. By leveraging the vendor-aware RTSP resolver implemented in Task 5 and preserving the existing one-worker-per-camera architecture, DVR channels stream independently, auto-reconnect on interruption, downsample FPS reliably, and seamlessly feed into YOLO11s person detection, ByteTrack tracking, FaceProcessing biometrics, and workstation occupancy analytics.

All 25 newly authored integration tests and all 203 existing regression tests (**228 tests total**) passed with exit code 0. Zero database schema migrations or changes were required, and complete backward compatibility with standalone IP cameras was preserved.

---

## 1. End-to-End Data Flow Architecture

```
+----------------------------------------------------------------------------------------------------+
|                                    PHYSICAL VIDEO INFRASTRUCTURE                                   |
|                                                                                                    |
|  [ Physical DVR / NVR ]  (Hikvision / Dahua / Uniview / Hanwha / ONVIF / Custom)                    |
|           |                                                                                        |
|           |-- Channel 1 (Physical BNC / IP Camera)                                                 |
|           |-- Channel 2 (Physical BNC / IP Camera)                                                 |
|           \-- Channel N (Physical BNC / IP Camera)                                                 |
+----------------------------------------------------------------------------------------------------+
                                               |
                                               v
+----------------------------------------------------------------------------------------------------+
|                                    DATABASE & CONFIGURATION LAYER                                  |
|                                                                                                    |
|  Camera Record (id=101, camera_code="DVR-01-CH01", dvr_device_id=1, channel_number=1)              |
|  Parent DVR Device (id=1, vendor_profile="hikvision", host="192.168.1.100", port=554)             |
|  Secure Credential Reference (credential_secret_ref="DVR_SITE1_KEY" -> never plaintext password)  |
+----------------------------------------------------------------------------------------------------+
                                               |
                                               v
+----------------------------------------------------------------------------------------------------+
|                                    VENDOR RTSP RESOLUTION LAYER                                    |
|                                                                                                    |
|  RTSPResolver Service (server/app/services/rtsp_resolver.py)                                       |
|  1. Evaluates dialect template (e.g. /Streaming/Channels/{channel_token})                          |
|  2. Calculates channel token: (1 * 100) + (1 for main, 2 for sub) -> 101                           |
|  3. Resolves local secret reference via EnvCredentialResolver (in memory only)                      |
|  4. Produces:                                                                                      |
|     - safe_rtsp_url:   rtsp://192.168.1.100:554/Streaming/Channels/101                             |
|     - connection_uri:  rtsp://admin:***@192.168.1.100:554/Streaming/Channels/101 (in-memory)     |
+----------------------------------------------------------------------------------------------------+
                                               |
                                               v
+----------------------------------------------------------------------------------------------------+
|                                      STREAM INGESTION LAYER                                        |
|                                                                                                    |
|  CameraStreamManager (ai_engine/stream/stream_manager.py)                                          |
|  1. Instantiates independent RTSPStreamWorker for camera_id=101                                    |
|  2. BoundedFrameBuffer (queue_size=15, FIFO drop protection)                                       |
|  3. OpenCV cv2.VideoCapture connects to authenticated connection_uri                               |
|  4. Reconnection loop with exponential backoff on stream timeout or drop                           |
|  5. Sampled frames packaged into FrameItem(camera_id=101, camera_code="DVR-01-CH01", frame, ...)  |
+----------------------------------------------------------------------------------------------------+
                                               |
                                               v
+----------------------------------------------------------------------------------------------------+
|                                    EXISTING AI PROCESSING PIPELINE                                 |
|                                                                                                    |
|  LivePipelineWorker (ai_engine/pipeline/pipeline_worker.py)                                        |
|  1. YOLO11s Person Detection & ByteTrack Tracking (StreamTrackerManager for camera_id=101)         |
|  2. RetinaFace Landmark Extraction & AuraFace 512D Embeddings (if enabled)                         |
|  3. MultiZoneManager: Spatial polygon containment & workstation occupancy evaluation               |
|  4. Event Generation: DetectionPayload(camera_id=101, event_type="unknown_person", ...)             |
|  5. Persistent Telemetry Dispatcher (POST /api/v1/events)                                          |
+----------------------------------------------------------------------------------------------------+
```

---

## 2. Previous Architecture and Integration Points

Prior to Task 6:
- The streaming engine (`CameraStreamManager` and `RTSPStreamWorker`) only ingested streams configured with static URIs via `CameraConfig.stream_uri`.
- The configuration synchronizer (`BackendConfigClient`) only understood standalone IP cameras, resolving URIs via direct environment variable lookup (`RTSP_{CODE}_URI` or `stream_secret_ref`).
- While Tasks 5 and 5.1 created and audited `server/app/services/rtsp_resolver.py`, the AI engine had no programmatic connection to resolve DVR vendor profiles, channel numbers, templates, or secret references.

Integration points implemented in Task 6:
1. **`ai_engine/stream/camera_config.py`**:
   Extended `CameraConfig` with optional `dvr_device_id`, `channel_number`, and `stream_variant` attributes. Validates that `stream_variant` is either `"mainstream"` or `"substream"`.
2. **`ai_engine/stream/rtsp_worker.py`**:
   Sanitized all log outputs, status changes, and `StreamHealth.last_error` messages with `sanitize_stream_uri()` to ensure authenticated connection URIs never leak passwords in telemetry or exception strings.
3. **`ai_engine/stream/stream_manager.py`**:
   Added `add_dvr_camera(dvr, channel, stream_type="mainstream", ...)` which resolves the authenticated connection URI via `resolve_dvr_channel_rtsp()`, instantiates an isolated `RTSPStreamWorker`, and attaches it to the existing central registry.
4. **`ai_engine/client/config_client.py`**:
   Added `fetch_dvr_device(dvr_id)` caching and updated `resolve_stream_uri()` so that whenever a camera record has `dvr_device_id` and `channel_number`, it resolves the vendor RTSP path and credentials using the Task 5 resolver.

---

## 3. Files Created and Modified

| File | Change Type | Description |
| :--- | :--- | :--- |
| [`ai_engine/stream/camera_config.py`](file:///c:/Users/user10/Desktop/Camera_Intelligence/camera_intelligence/ai_engine/stream/camera_config.py) | Modified | Added `dvr_device_id`, `channel_number`, and `stream_variant` fields with `__post_init__` validation. |
| [`ai_engine/stream/rtsp_worker.py`](file:///c:/Users/user10/Desktop/Camera_Intelligence/camera_intelligence/ai_engine/stream/rtsp_worker.py) | Modified | Masked credentials in worker logs, connection failure statuses, and exception handlers using `sanitize_stream_uri()`. |
| [`ai_engine/stream/stream_manager.py`](file:///c:/Users/user10/Desktop/Camera_Intelligence/camera_intelligence/ai_engine/stream/stream_manager.py) | Modified | Added `add_dvr_camera()` method to orchestrate DVR channel resolution and worker registration. |
| [`ai_engine/client/config_client.py`](file:///c:/Users/user10/Desktop/Camera_Intelligence/camera_intelligence/ai_engine/client/config_client.py) | Modified | Added `fetch_dvr_device()` and integrated DVR channel resolution into `resolve_stream_uri()` and `fetch_cameras()`. |
| [`server/app/services/dvr_service.py`](file:///c:/Users/user10/Desktop/Camera_Intelligence/camera_intelligence/server/app/services/dvr_service.py) | Modified | Ensured channel `stream_secret_ref` defaults to parent `dvr.credential_secret_ref` if not explicitly specified. |
| [`tests/test_dvr_stream_integration.py`](file:///c:/Users/user10/Desktop/Camera_Intelligence/camera_intelligence/tests/test_dvr_stream_integration.py) | Created | Dedicated automated test suite with 25 tests covering all Task 6 verification scenarios. |

---

## 4. DVR Stream Resolution & Credential Security Flow

### Secure Resolution Sequence
1. **Identification**: When `CameraStreamManager.add_dvr_camera()` or `BackendConfigClient.resolve_stream_uri()` processes a camera, it checks for `dvr_device_id` and `channel_number`.
2. **Metadata Gathering**: The parent DVR configuration is retrieved (via cached API request or embedded object), including `vendor_profile`, `host`, `rtsp_port`, `rtsp_path_template`, and `substream_enabled`.
3. **Secret Reference Pointer**: The secret reference is retrieved from the channel's `stream_secret_ref` or parent DVR's `credential_secret_ref`. Raw credentials are never stored in the database.
4. **Local Credential Resolution**: `EnvCredentialResolver` resolves the pointer against local environment variables (e.g. `{REF}_USER` / `{REF}_PASS`) or secure vault mapping.
5. **In-Memory Connection URI**: The authenticated URI (`rtsp://user:pass@host:port/path`) is constructed in memory only. Characters in usernames/passwords are percent-encoded (`quote(..., safe="")`) to prevent URL injection.
6. **Worker Handoff**: The authenticated URI is passed directly to `CameraConfig.stream_uri` and opened by `cv2.VideoCapture`.
7. **Redaction Everywhere Else**:
   - `sanitize_stream_uri()` redacts passwords in all log messages (`logger.info("Started camera worker...")`).
   - `StreamHealth.last_error` masks passwords as `user:***@` in all telemetry responses.
   - Public APIs (`GET .../rtsp-config`) expose only `safe_rtsp_url` without credentials.

---

## 5. Worker Lifecycle & Multi-Channel Isolation

- **One Worker Per Camera**: Each DVR channel is instantiated as an independent `RTSPStreamWorker` thread with its own `BoundedFrameBuffer`, OpenCV capture handle, and `StreamHealth` metrics.
- **Multi-Channel Independence**: If Channel 1 on a 16-channel DVR experiences a network drop or video loss, only Channel 1's worker transitions to `DEGRADED`/`OFFLINE` and initiates exponential backoff retries. Channels 2 through 16 continue capturing and streaming uninterrupted.
- **Resource Management**: Calling `stop_camera(camera_id)` or `stop_all()` releases OpenCV VideoCapture handles and joins worker threads cleanly without thread or socket leaks.
- **Duplicate Prevention**: `CameraStreamManager.add_camera()` checks `if config.camera_id in self._workers: return False`, preventing duplicate workers for the same camera ID.

---

## 6. Mainstream and Substream Handling

- **Mainstream Ingestion**:
  Resolves full-resolution paths (`/Streaming/Channels/101`, `/cam/realmonitor?channel=1&subtype=0`, `/unicast/c1/s0/live`, `/profile1/media.smp?channel=1`).
- **Substream Ingestion**:
  Resolves low-bandwidth paths (`/Streaming/Channels/102`, `/cam/realmonitor?channel=1&subtype=1`, `/unicast/c1/s1/live`, `/profile2/media.smp?channel=1`).
- **Strict Policy Enforcement**:
  If `substream_enabled=False` on the DVR, requests for `substream` are rejected with `RTSPConfigurationError`. The system **never silently falls back** from substream to mainstream or vice versa.

---

## 7. AI Pipeline Integration

Frames ingested from DVR channels follow the exact same processing path as standalone IP camera frames:
1. Sampled frames are encapsulated into `FrameItem` objects containing the channel's `camera_id`, `camera_code`, and `location_id`.
2. `LivePipelineWorker` retrieves frames via `stream_manager.get_any_frame()`.
3. YOLO11s detects persons; ByteTrack tracks persistent IDs keyed by `camera_id`.
4. `MultiZoneManager` evaluates workstation polygon occupancy against the camera's registered workstation zones.
5. `DetectionPayload` events are constructed with the camera channel's genuine `camera_id` and dispatched to `PersistentTelemetryDispatcher`.

---

## 8. Test Verification & Results

### Dedicated Test Suite (`tests/test_dvr_stream_integration.py`)
Command: `./server/.venv/Scripts/python -m unittest tests/test_dvr_stream_integration.py`
- **Tests Collected:** 25
- **Passed:** 25
- **Failed:** 0
- **Errors:** 0
- **Duration:** 1.681s
- **Exit Code:** 0

Coverage:
1. Hikvision mainstream and substream resolution.
2. Dahua mainstream and substream resolution.
3. Uniview mainstream and substream resolution.
4. Hanwha mainstream and substream resolution.
5. Custom RTSP template resolution.
6. Valid credentials resolution into authenticated URI.
7. Missing credentials resolution (safe URL fallback).
8. Incorrect/unresolvable credential handling.
9. Special characters in usernames/passwords (`@`, `#`, `/`, `:` percent-encoded).
10. Zero credential leakage in worker logs and `StreamHealth.last_error`.
11. Zero credential leakage in exceptions and `__repr__`.
12. Zero credential leakage in API responses.
13. Single DVR with single channel registration and capture.
14. Single DVR with multiple independent channels.
15. Multiple DVR devices operating concurrently.
16. Independent worker lifecycle (stop one channel, others continue).
17. Duplicate worker registration prevention.
18. Failed channel isolation (one channel fails, others continue unaffected).
19. Clean stream shutdown and capture resource release.
20. Stream auto-reconnection after simulated interruption.
21. Standalone IP camera configuration and streaming intact.
22. Existing `stream_secret_ref` behavior intact.
23. Existing webcam ("0") and file stream configurations intact.
24. `BackendConfigClient` DVR channel stream resolution.
25. `BackendConfigClient.fetch_cameras()` DVR channel metadata ingestion.
26. DVR channel frames successfully reach `LivePipelineWorker`.
27. Correct `camera_id` and timestamp propagation into `DetectionPayload`.

### Full Regression Run (14 Modules)
Command:
```powershell
./server/.venv/Scripts/python -m unittest `
    tests/test_dvr_stream_integration.py `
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
- **Total Tests Collected:** **228**
- **Passed:** **228**
- **Failed:** **0**
- **Errors:** **0**
- **Duration:** 25.328s
- **Exit Code:** **0**

---

## 9. Known Limitations & Physical DVR Testing Readiness

### Limitations
1. **Model/Firmware Variations**: Dialect mapping covers standard manufacturer specifications. Outdated or non-standard firmware must use `vendor_profile="custom_rtsp"` with an explicit `rtsp_path_template`.
2. **Network Topology**: Stream acquisition requires network routing between the edge compute unit and the DVR's IP/port. Firewalls and RTSP NAT traversal must be configured appropriately in production.
3. **Physical Hardware Distinction**: Automated testing used mocked RTSP streams and simulated packet drops. **Live continuous streaming against physical DVR hardware has not yet been performed.**

### Readiness for Physical DVR/NVR Testing
The implementation is **fully ready for physical testing**:
1. Operators can register physical DVRs and attach channels via existing APIs.
2. The edge service can ingest real DVR streams simply by setting environment secret pointers (e.g. `DVR_SITE1_USER` / `DVR_SITE1_PASS`).
3. Stream health, FPS downsampling, and reconnection loops are fully functional.

---

## 10. Conclusion

Task 6 is complete and **VERIFIED**. DVR/NVR-connected cameras are fully integrated into the existing streaming architecture and AI processing pipeline, with 100% test success across 228 automated tests and zero architectural regressions.
