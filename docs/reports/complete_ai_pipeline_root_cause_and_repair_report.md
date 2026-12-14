# Complete Camera Intelligence AI Pipeline Audit, Root-Cause Identification, and Repair Report

**Date:** 2026-12-09  
**Scope:** End-to-end audit, root-cause identification, targeted repairs, real-image & live-webcam verification, CPU performance benchmarking, and honest feature-by-feature status assessment of the Camera Intelligence AI pipeline.

---

## 1. Executive Summary

The Camera Intelligence stack (PostgreSQL on `127.0.0.1:5433`, FastAPI backend on `127.0.0.1:8000`, Edge Ingestion Service + Frame Server on `127.0.0.1:8001`, and Vite/React frontend on `http://localhost:5173`) was audited live against running processes, runtime logs, source code, and actual dataset imagery.

Core live capture and inference models (`YOLO11s`, `ByteTrack`, `RetinaFace ResNet34`, and `AuraFace v1 ONNX`) initialize cleanly on CPU (`CPUExecutionProvider`, `cuda_available=False`), and live laptop webcam `CAM-WEBCAM-01` (device index `0`) streams frames continuously at ~`29.6` FPS capture / ~`4.8` FPS sampled. However, end-to-end recognition, multi-camera tracking, live overlay geometry, and camera-stop status reporting were impaired by four concrete defects:

1. **Synthetic Employee Face Enrollment (Critical):** `FaceEnrollmentModal.tsx` generated fake deterministic sinusoidal vectors (`generateCalibratedUnitVector`) instead of extracting real AuraFace embeddings from uploaded portraits, and the FastAPI backend had no image-to-embedding extraction bridge. Consequently, enrolled database vectors had zero biometric correspondence to actual human faces.
2. **Shared ByteTrack State Across Cameras:** `PersonDetector.detect_and_track()` called `self.model.track(..., persist=True)` on a single shared `YOLO` instance with no per-`camera_id` tracker isolation, causing ByteTrack track state to be shared/corrupted across multiple concurrent cameras.
3. **Hardcoded `1920x1080` Overlay Scaling & Stale Bounding-Box Accumulation:** `LivePipelineWorker` omitted `frame_width` and `frame_height` in `metadata_json`, while `DetectionOverlay.tsx` scaled pixel bounding boxes assuming `1920x1080` regardless of actual webcam resolution (e.g., `640x480`) and drew up to 10 historical boxes simultaneously.
4. **Camera Stop Heartbeat HTTP 422 Error:** `CameraHeartbeatClient` normalized `"connecting" -> "offline"` but sent `"stopped"` unchanged when a camera stopped, failing FastAPI `CameraHeartbeat` regex validation (`^(online|offline|degraded|unknown)$`).

All four confirmed defects have been repaired while preserving virtualenv isolation (`server/.venv` vs `ai_engine/.venv`), DVR/NVR/RTSP/ONVIF/file/webcam compatibility, webcam consent/auto-start controls, and existing API contracts. Meanwhile, several higher-level capabilities (`after_hours_*`, `guest_entry`/`guest_exit`, and `/attendance` / `/analytics` / `/events` / `/ai-engine` / `/settings` frontend views) are **not implemented end-to-end** and are explicitly documented below without overstating readiness.

---

## 2. Original Root Causes

| ID | Component & Location | Root Cause | Runtime Evidence & Effect |
| :--- | :--- | :--- | :--- |
| **RC-1** | `client/src/components/enrollment/FaceEnrollmentModal.tsx` (`handleSubmit`) & `server/app/api/v1/endpoints/face_enrollments.py` | Enrollment UI computed synthetic sinusoidal vectors via `generateCalibratedUnitVector(seedString)`; backend only accepted raw 512-float JSON vectors and lacked an Edge image-extraction bridge. | Any uploaded portrait (even non-identical or synthetic images) produced vectors unrelated to AuraFace, preventing real employee recognition even after DB-to-Edge sync worked. |
| **RC-2** | `ai_engine/pipeline/detector.py` (`PersonDetector.detect_and_track`) & `ai_engine/pipeline/pipeline_worker.py` (`process_frame`) | `self.model.track(..., persist=True)` shared one `model.predictor.trackers` instance across all cameras without keying by `camera_id`. | Concurrent cameras processed by `LivePipelineWorker` shared one ByteTrack tracker, causing cross-camera track ID pollution/resets. |
| **RC-3** | `client/src/components/live/DetectionOverlay.tsx` & `ai_engine/pipeline/pipeline_worker.py` (`process_frame`) | `pipeline_worker.py` omitted source `frame_width` and `frame_height` metadata; `DetectionOverlay.tsx` scaled boxes by `1000/1920` and `562.5/1080` and rendered all buffered `events` simultaneously. | `640x480` webcam detections were shrunken into the top-left quadrant and stale boxes remained overlaid after people moved or exited. |
| **RC-4** | `ai_engine/client/heartbeat_client.py` (`_send_single_heartbeat`, `send_batch_heartbeat`) | `CameraStatus.STOPPED` (`"stopped"`) was not mapped to `"offline"` before posting to `/api/v1/cameras/{id}/heartbeat`. | Observed in backend runtime log: `POST /api/v1/cameras/1/heartbeat HTTP/1.1 422 Unprocessable Entity` whenever a camera stopped. |
| **RC-5** | `ai_engine/service.py` + `ai_engine/stream/edge_frame_server.py` (encountered & resolved during integration) | `EdgeIngestionService.__init__()` passed `face_pipeline=self.face_pipeline` (`None`) before `initialize()` constructed `FaceProcessingPipeline()`, leaving `EdgeFrameServer` with `None` if accessed directly without a lazy getter. | Would cause HTTP 503 on `/internal/face/extract-embedding` on live Edge startup; resolved via `face_pipeline_getter=lambda: self.face_pipeline`. |

*Note on startup transient log:* On Edge startup (`task-841.log`), if `runs/telemetry_queue.db` still contains un-drained events from a prior run, `PersistentTelemetryDispatcher` starts draining before `sync_configuration()` authenticates and may log a transient HTTP 401 on those queued startup items until JWT login completes ~0.5s later.

---

## 3. Component-by-Component AI Pipeline Audit Findings

### A. Person Detection (`YOLO11s`)
- **Model & Device:** `ai_engine/models/detection/yolo11s.pt` loaded via `ultralytics.YOLO` on `device=cpu` (`torch.cuda.is_available() == False`).
- **Configuration & Filtering:** `PersonDetector` (`ai_engine/pipeline/detector.py`) strictly filters `classes=[0]` (`PERSON_CLASS_ID`) with default confidence threshold `0.5` in service config (`0.35` configurable). Preprocessing delegates to Ultralytics internal letterbox resizing (`640`), keeping bounding boxes mapped back to original pixel dimensions `[x1, y1, x2, y2]`.
- **Verification Result:** Operational. Detects real people accurately in `1920x1080` and `640x480` imagery with bounded coordinates and confidence telemetry.

### B. Object Tracking (`ByteTrack`)
- **Implementation:** Ultralytics `bytetrack.yaml` paired with `StreamTrackerManager` (`ai_engine/pipeline/tracker.py`), producing stream-scoped ephemeral identifiers `cam{camera_id}_trk_{raw_track_id}`.
- **Defect & Fix:** Previously `PersonDetector.detect_and_track()` did not isolate ByteTrack predictor tracker state per `camera_id`. Repaired by saving/restoring `model.predictor.trackers` per `camera_id` under `threading.RLock()` and updating `LivePipelineWorker` (with `inspect.signature` backward compatibility for mock/custom detectors that omit `camera_id`).
- **Verification Result:** Operational. Track IDs remain stable across consecutive frames on the same camera and isolated when interleaved with another camera ID.

### C. Face Detection (`RetinaFace ResNet34`)
- **Implementation:** `ai_engine/third_party/retinaface-pytorch` (`cfg_re34`) initialized in `ai_engine/pipeline/face_pipeline.py` on CPU; `RETINAFACE_AVAILABLE = True`.
- **Pipeline Behavior:** Extracts the top-confidence face bounding box and 5-point facial landmarks (`left_eye`, `right_eye`, `nose`, `left_mouth`, `right_mouth`) within each YOLO person crop (`>= 30x30` px), applying RetinaFace confidence threshold (`0.7`), bounds clamping, and NMS (`0.4`).
- **Limitation Observed on Dataset:** On `30/36` dataset images tested, RetinaFace returned `score >= 0.772` (typical frontal `0.903–0.999`) and `5` valid landmarks; `6/36` images (`employee_002/face_02`, `employee_003/face_03`, `unknown_01`, `unknown_07` in dataset) scored below threshold or lacked clear frontal faces (`score=0.0`). Because `LivePipelineWorker` passes one YOLO person crop per person detection, multiple people in a frame each get independent face detection; inside a single crop, RetinaFace selects the highest-scoring face.

### D. Face Alignment & Recognition (`112x112 Affine + AuraFace ONNX`)
- **Alignment:** `align_face_112x112()` uses `cv2.estimateAffinePartial2D` against canonical ArcFace `REFERENCE_5PTS` (`112x112`) and `cv2.warpAffine`.
- **Embedding:** `AuraFace v1 ONNX` loaded with `['CPUExecutionProvider']` produces genuine `512`-dimensional float32 L2-normalized vectors (`||v||_2 ≈ 1.0000`).
- **Thresholds & Verification:** `match_threshold = 0.60`, `ambiguous_threshold = 0.45`, thread-safe `_templates_lock`. Notice `verify_against_templates()` returns `(best_id, best_sim, classification)` where callers (`LivePipelineWorker`) must check `classification == "recognized"` before assigning `employee_id`. Non-matching faces classify as `"ambiguous"` (`[0.45, 0.60)`) or `"unknown"` (`< 0.45`) and emit `unknown_person` with `employee_id = None`.

### E. Employee Enrollment & Edge Synchronization
- **Before Repair:** `FaceEnrollmentModal.tsx` produced synthetic vectors client-side; no genuine face extraction existed during enrollment.
- **After Repair:**
  - `POST /internal/face/extract-embedding` on loopback `EdgeFrameServer` (`127.0.0.1:8001`) decodes image bytes in memory, runs RetinaFace + 5-point alignment + AuraFace ONNX, rejects non-face/unaligned portraits cleanly (`422`), and returns the genuine 512D unit vector and quality confidence without writing portraits or vectors to disk.
  - `POST /api/v1/employees/{employee_id}/face-enrollments/upload` (`multipart/form-data`, `require_location_admin`, location RBAC) calls `EdgeBridgeService.extract_face_embedding()`, validates & stores the template in PostgreSQL via `face_enrollment_service.enroll_face_template()`, transitions employee status to `"enrolled"`, and triggers `EdgeBridgeService.trigger_sync()` (`POST /internal/sync`) best-effort so the live Edge AI Engine updates immediately.
  - `FaceEnrollmentModal.tsx` now submits the selected image file to `faceEnrollmentService.enrollFaceFromImage(...)` instead of generating synthetic vectors.
- **Verification Check:** Live production DB (`camera_intelligence`) currently still holds `employees=0` and `employee_face_embeddings=0` as requested (no test employee left behind in production DB); all enrollment + sync verification ran against `camera_intelligence_test` and live Edge Bridge `127.0.0.1:8001`.

### F. Other Existing Functionalities Audit
- **Workstation Zone Polygon Detection (`ai_engine/analytics/polygon.py`, `occupancy_tracker.py`):** Implemented and verified via unit tests (`PolygonZone.contains_person_base`, Ray-Casting). In live DB, `0` workstation zones are currently configured (`Synchronized 0 workstation zones`), so live zone occupancy stays idle until zones are configured.
- **Workstation Active/Idle Detection (`InactivityDetector`, `ZoneOccupancyTracker`):** Implemented and operational via Farneback Dense Optical Flow + luminance-compensated temporal differencing; tested across multi-occupant and lighting-flicker tests.
- **Employee Presence & Departure Events (`server/app/services/event_service.py::process_presence_on_event`):** Implemented and operational on backend/DB for recognized employees (`entry_exit` facility sessions and `workstation` zone sessions with active/idle accumulation and departure closure). Note: Depends on real recognized `employee_id` and configured zones/camera roles (`entry_exit` vs `workstation`).
- **Event Persistence & Live Telemetry (`BackendEventClient`, `PersistentTelemetryDispatcher`, `POST /api/v1/events`, `Overview.tsx`, `LiveEventPanel.tsx`):** Implemented and operational (live backend actively logging `201 Created` events to PostgreSQL and serving `DetectionOverlay` + `LiveEventPanel`). Note: `LivePipelineWorker` emits a `detection_event` on every sampled frame (~`0.6–4.8` FPS) when a person is visible, resulting in high DB row volume for `unknown_person`.
- **Attendance & Working-Hour Calculations (`App.tsx` route `/attendance`, `/analytics`):** **Partially implemented / UI not connected.** Backend stores `PresenceSession` (`started_at`, `ended_at`, `active_seconds`, `idle_seconds`), but there is no attendance/working-hours aggregation API or frontend page (`/attendance` and `/analytics` render `PlaceholderPage`).
- **Guest Entry & Exit Detection (`event_service.py::process_guest_on_event`):** **Partially implemented / Edge AI not connected.** Backend `GuestVisit` lifecycle works when `guest_entry`/`guest_exit` events with `guest_code` are posted, and `VALID_EVENT_TYPES` includes them, **but no Edge AI module generates `guest_entry` or `guest_exit` events.**
- **After-Hours Intrusion Detection (`LocationSchedule`, `event_service.py::trigger_automated_alert_on_event`):** **Partially implemented / Edge AI not connected.** Backend stores weekly `LocationSchedule` windows and generates `Alert` records if `after_hours_intrusion` / `after_hours_employee` events are posted, **but no Edge AI or backend schedule evaluator compares live event timestamps against `LocationSchedule` to emit after-hours events automatically.**
- **Dedicated Frontend Pages (`/events`, `/ai-engine`, `/settings`):** **Not implemented** (`PlaceholderPage` placeholders in `client/src/App.tsx`).

---

## 4. Changed & Added Files

### Modified Files
- [detector.py](file:///C:/Users/DELL/Desktop/New%20folder/bhiv-camera_intelligence/ai_engine/pipeline/detector.py) — Added per-`camera_id` ByteTrack tracker isolation (`_trackers_by_camera`, `_tracker_lock`, `reset_camera_tracker`) in `PersonDetector.detect_and_track()`.
- [pipeline_worker.py](file:///C:/Users/DELL/Desktop/New%20folder/bhiv-camera_intelligence/ai_engine/pipeline/pipeline_worker.py) — Passed `camera_id` into `detect_and_track` (with signature check for mock detectors) and added `frame_width` and `frame_height` to emitted event `metadata_json`.
- [heartbeat_client.py](file:///C:/Users/DELL/Desktop/New%20folder/bhiv-camera_intelligence/ai_engine/client/heartbeat_client.py) — Normalized `CameraStatus.STOPPED` (`"stopped"`) -> `"offline"` in `_send_single_heartbeat` and `send_batch_heartbeat`.
- [edge_frame_server.py](file:///C:/Users/DELL/Desktop/New%20folder/bhiv-camera_intelligence/ai_engine/stream/edge_frame_server.py) — Added `face_pipeline` / `face_pipeline_getter` support and `POST /internal/face/extract-embedding` loopback endpoint (RetinaFace + AuraFace in-memory extraction).
- [service.py](file:///C:/Users/DELL/Desktop/New%20folder/bhiv-camera_intelligence/ai_engine/service.py) — Passed `face_pipeline` and lazy `face_pipeline_getter=lambda: self.face_pipeline` into `EdgeFrameServer`.
- [edge_bridge_service.py](file:///C:/Users/DELL/Desktop/New%20folder/bhiv-camera_intelligence/server/app/services/edge_bridge_service.py) — Added `extract_face_embedding()` and `trigger_sync()` methods.
- [face_enrollments.py](file:///C:/Users/DELL/Desktop/New%20folder/bhiv-camera_intelligence/server/app/api/v1/endpoints/face_enrollments.py) — Added `POST /api/v1/employees/{employee_id}/face-enrollments/upload` (`multipart/form-data`, RBAC + location access enforced).
- [faceEnrollmentService.ts](file:///C:/Users/DELL/Desktop/New%20folder/bhiv-camera_intelligence/client/src/services/faceEnrollmentService.ts) — Added `enrollFaceFromImage()` multipart upload client method.
- [FaceEnrollmentModal.tsx](file:///C:/Users/DELL/Desktop/New%20folder/bhiv-camera_intelligence/client/src/components/enrollment/FaceEnrollmentModal.tsx) — Replaced `generateCalibratedUnitVector` synthetic vector generation with `faceEnrollmentService.enrollFaceFromImage()`.
- [DetectionOverlay.tsx](file:///C:/Users/DELL/Desktop/New%20folder/bhiv-camera_intelligence/client/src/components/live/DetectionOverlay.tsx) — Added dynamic `frame_width` / `frame_height` SVG `viewBox` (`preserveAspectRatio="xMidYMid meet"`) and stale-box filtering (latest 1.5s burst within 10s).

### Added Test Suites
- [test_complete_ai_pipeline_audit.py](file:///C:/Users/DELL/Desktop/New%20folder/bhiv-camera_intelligence/tests/test_complete_ai_pipeline_audit.py) — 7 AI Engine integration tests (real YOLO11s, ByteTrack per-camera isolation, RetinaFace 5-pt landmarks, AuraFace 512D L2 norm, Edge face extraction + cross-image recognition + unknown rejection, heartbeat stop mapping, live webcam snapshot & metadata).
- [test_complete_backend_enrollment_and_events_audit.py](file:///C:/Users/DELL/Desktop/New%20folder/bhiv-camera_intelligence/tests/test_complete_backend_enrollment_and_events_audit.py) — 2 Backend + Live Edge Bridge + Isolated PostgreSQL (`camera_intelligence_test`) integration tests.

---

## 5. Repairs Implemented Summary

1. **Genuine RetinaFace + AuraFace Enrollment Flow:** Replaced synthetic browser vectors with real portrait upload -> FastAPI `/face-enrollments/upload` -> Edge `/internal/face/extract-embedding` -> RetinaFace detection/5-pt alignment -> AuraFace 512D embedding -> PostgreSQL persistence -> best-effort immediate Edge `/internal/sync`.
2. **Per-Camera ByteTrack Isolation:** Maintained independent Ultralytics `BYTETracker` instances keyed by `camera_id` inside `PersonDetector` so multi-camera workers never share or corrupt track histories.
3. **Accurate Dynamic Bounding-Box Rendering:** Attached source frame dimensions in `LivePipelineWorker`, matched `<svg>` `viewBox` aspect ratio (`xMidYMid meet`) to `<img className="object-contain" />`, and evicted stale bounding boxes older than 10s / prior detection bursts.
4. **Clean Heartbeat Status Mapping:** Mapped `"stopped"` -> `"offline"` in `CameraHeartbeatClient`, eliminating HTTP 422 errors on stop transitions.

---

## 6. Test Results and Exact Test Counts

*Note on test isolation:* Legacy test files that connect directly to dev `SessionLocal()` (`test_camera_apis.py`, `test_dvr_device_apis.py`, `test_dvr_channel_apis.py`, `test_dvr_rtsp_resolver.py`, `test_workstation_session_lifecycle.py`) were **intentionally not executed** to protect production/dev PostgreSQL (`camera_intelligence`) records (`employees=0, employee_face_embeddings=0, cameras=1`, verified untouched). Presence session creation and closure were verified instead using `isolated_test_db` (`camera_intelligence_test`).

| Suite / Check | Environment | Executed | Passed | Failed / Error | Notes |
| :--- | :--- | :---: | :---: | :---: | :--- |
| `tests.test_complete_ai_pipeline_audit` | `ai_engine\.venv` | 7 | **7** | 0 | Ran after final edit; hits real weights, datasets, & live `127.0.0.1:8001` webcam |
| `tests.test_complete_backend_enrollment_and_events_audit` | `server\.venv` + `camera_intelligence_test` | 2 | **2** | 0 | Ran after final edit; calls live Edge Bridge `127.0.0.1:8001` |
| `test_edge_template_sync_backend`, `test_face_enrollment_apis`, `test_event_apis`, `test_zone_and_schedule_apis`, `test_management_apis` | `server\.venv` + `camera_intelligence_test` | 83 | **83** | 0 | Isolated test DB regression suites |
| `test_webcam_auto_start`, `test_edge_template_sync_ai_engine`, `test_retinaface_face_pipeline`, `test_stream_manager_pipeline`, `test_dvr_stream_integration`, `test_edge_service_dispatcher` | `ai_engine\.venv` | 63 | **63** | 0 | Streaming, DVR RTSP resolution/pipeline, webcam auto-start, dispatcher, RetinaFace |
| `tests.test_workstation_inactivity` | `ai_engine\.venv` | 20 | **19** | 1 Error | `test_01..19` passed; `test_20_presence_session_lifecycle_closure` errored in `ai_engine\.venv` due to missing `sqlalchemy` (`test_workstation_inactivity.py` imports `cv2` at top level so `server\.venv` cannot import it either). Equivalent DB lifecycle covered by `test_complete_backend_enrollment_and_events_audit::test_02`. |
| Frontend TypeScript + Vite build + `oxlint` | `client` (Node) | Build + 59 files | **Pass** | 0 errors, 0 warnings | Verified after final edit (`npm run build` 3.25s, `npm run lint` 181ms) |

---

## 7. Real-Image Verification Evidence

Measured directly with real `ai_engine/datasets/face_recognition/` imagery (separate enrollment and verification photos):

- **Enrollment vs. Same-Person Verification (`employee_001/face_01.jpg` enrolled -> `employee_001/face_02.jpg` verified):**
  - Cosine similarity: **`0.8566`** (exceeds recognition threshold `0.60`)
  - L2 norm of extracted 512D embedding: **`1.0000`**
  - RetinaFace detection confidence: **`0.999`**, `5` landmarks detected
  - Classification: **`recognized`** (via `/api/v1/employees/{id}/face-enrollments/upload` -> Edge `/internal/face/extract-embedding` -> PostgreSQL -> `edge-sync` -> `FaceProcessingPipeline`)
- **Cross-Person / Unknown Rejection (`employee_001` enrolled):**
  - `employee_002/face_01.jpg`: cosine similarity **`0.0667`**, classification **`unknown`** (`< 0.45`)
  - `employee_003/face_01.jpg`: cosine similarity **`-0.0589`**, classification **`unknown`** (`< 0.45`)
  - `verification/unknown/unknown_02.jpg`: cosine similarity **`0.1266`**, classification **`unknown`** (`< 0.45`)
- **Non-Face Rejection:** Blank/corrupted images sent to `/api/v1/employees/{id}/face-enrollments/upload` cleanly return HTTP `400` / `422` without persisting bad records.

---

## 8. Live Webcam Verification

Verified against the actively running services (`.\run.ps1 backend`, `.\run.ps1 edge`, `docker camera_intelligence_pg`, Vite client):

- **Backend Health (`.\run.ps1 backend-health`):** `/` online, `/health` healthy (`v1.0.0`), `/health/database` connected (`PostgreSQL`).
- **Edge Health (`GET http://127.0.0.1:8001/internal/health`):** `status="healthy"`, `camera_count=1`, `online_count=1`, `CAM-WEBCAM-01` `status="online"`, `fps_captured=29.61`, `fps_sampled=4.78`, `total_frames_read=4902`, `total_frames_sampled=743`, `total_reconnects=0`, `last_frame_age_seconds=0.0`, `last_error=null`.
- **Live Snapshot (`GET http://127.0.0.1:8001/internal/cameras/1/snapshot`):** HTTP `200`, `43,411` bytes JPEG (`x-frame-id=4925`, `x-frame-age-ms=134.8 ms`, `x-camera-status=online`).
- **Heartbeat & Event Logs (`task-869.log` / `task-870.log`):** Continuous `POST /api/v1/cameras/heartbeat/batch` and `POST /api/v1/cameras/1/heartbeat` returning `200 OK` (zero `422` errors); live `POST /api/v1/events` returning `201 Created`.

---

## 9. Performance Measurements (Actual CPU Runtime)

Confirmed execution hardware & providers:
- **`torch.cuda.is_available()`:** **`False`** (no CUDA acceleration active)
- **YOLO11s device:** **`cpu`**
- **RetinaFace PyTorch device:** **`cpu`**
- **AuraFace ONNX providers:** **`['CPUExecutionProvider']`**

Measured latencies (`640x480` & `1920x1080` real frames, warmup discarded, 5–10 iterations):

| Stage | Input | Mean Latency | Max Latency | Effective Throughput |
| :--- | :--- | :---: | :---: | :---: |
| **YOLO11s + ByteTrack** | `640x480` BGR | `516.29 ms` | `686.76 ms` | ~`1.94` FPS |
| **YOLO11s + ByteTrack** | `1920x1080` BGR | `512.25 ms` | `603.95 ms` | ~`1.95` FPS |
| **RetinaFace ResNet34** | Person crop (`428x161x3`) | `459.06 ms` | — | ~`2.18` FPS |
| **AuraFace v1 ONNX** | `112x112x3` aligned crop | `354.18 ms` | — | ~`2.82` FPS |
| **End-to-End Pipeline** (`YOLO11s + RetinaFace + AuraFace`) | `640x480` frame with 1 person | `1657.79 ms` | — | **`0.60` FPS** |

Process resource snapshot during live webcam capture & inference:
- **Edge Ingestion Service (`start_edge.py`, live run):** `RSS = 1105.4 MB`, CPU ~`200.5%` (multi-core CPU utilization across capture + inference threads). Standalone pipeline benchmark process RSS: `851.2 MB`.
- **FastAPI Backend (`uvicorn` worker + reloader):** Worker `RSS = 97.0 MB` (reloader `27.3 MB`), idle/light-load CPU `< 7%`.

---

## 10. Remaining Limitations

1. **CPU Inference Bottleneck (`0.60` FPS end-to-end):** Without a CUDA GPU, end-to-end person + face recognition takes ~`1.66s` per frame per person; the bounded FIFO `frame_buffer` prevents capture stalling by dropping excess sampled frames (`total_frames_dropped`), which limits rapid movement responsiveness.
2. **Enrolled Face Templates in Production DB:** Production PostgreSQL (`camera_intelligence`) currently has `0` employees and `0` enrolled templates. Until an operator enrolls real employees through the repaired UI/API (`POST /employees/{id}/face-enrollments/upload`), live cameras will detect `"unknown_person"` only.
3. **High Per-Frame Event Persistence Rate:** `LivePipelineWorker` posts a `DetectionEvent` on every processed frame while a person is in view (`unknown_person` DB rows accumulate at ~`0.6–4.8` events/sec per visible person). Adding event deduplication/throttling was outside minimal repair scope.
4. **Unconnected Analytics / Scheduling Features:** `guest_entry`/`guest_exit` generation, schedule-driven `after_hours_intrusion`/`after_hours_employee` evaluation, and frontend pages for Attendance, Analytics, Events Archive, AI Engine telemetry, and Settings remain incomplete or stubbed with `PlaceholderPage`.
5. **Cross-Venv Test (`test_workstation_inactivity::test_20`) & Legacy Dev-DB Tests:** `test_20` mixes top-level `import cv2` (`ai_engine\.venv`) with `import sqlalchemy` (`server\.venv`), and several older backend test modules still use dev `SessionLocal()`.

---

## 11. Feature-by-Feature Operational Status

| Feature / Subsystem | Status | Notes |
| :--- | :--- | :--- |
| **Webcam Capture & Auto-Start (`CAM-WEBCAM-01`)** | **Implemented and operational** | ~`29.6` FPS capture, consent/LIVE/Stop controls, valid `0` device index |
| **DVR / NVR / RTSP / IP Camera Config & Ingestion** | **Implemented and operational** | Validated via streaming/DVR integration tests (RTSP/ONVIF/file resolution preserved) |
| **Person Detection (`YOLO11s`)** | **Implemented and operational** | Verified on `640x480` & `1920x1080` frames on CPU |
| **Object Tracking (`ByteTrack`)** | **Implemented and operational** | Repaired per-`camera_id` state isolation verified across interleaved cameras |
| **Face Detection (`RetinaFace ResNet34`)** | **Implemented and operational** | `RETINAFACE_AVAILABLE = True`, 5-point landmarks validated on `30/36` dataset faces |
| **Face Alignment & Recognition (`AuraFace 512D`)** | **Implemented and operational** | Verified on separate enrollment (`face_01`) vs verification (`face_02`, sim `0.8566`) and unknown rejection (`< 0.13`) |
| **Genuine Employee Portrait Enrollment + Edge Sync** | **Implemented and operational** | Repaired end-to-end (`FaceEnrollmentModal` -> `/upload` -> `/internal/face/extract-embedding` -> PG -> `/edge-sync`) |
| **Live Bounding Box Overlay & Detection Events** | **Implemented and operational** | Repaired `frame_width`/`frame_height` scaling & freshness filter; `201 Created` verified |
| **Workstation Zone Occupancy & Optical Flow Inactivity** | **Implemented and operational** | Verified via unit/isolated-DB tests; requires admin-configured zones in DB to trigger live |
| **Employee Presence & Departure Sessions** | **Implemented and operational** | Backend `PresenceSession` creation/accumulation/closure verified in `camera_intelligence_test` |
| **Attendance & Working-Hour Calculations** | **Partially implemented** | `PresenceSession` data exists in DB, but aggregation APIs and `/attendance` UI (`PlaceholderPage`) are not implemented |
| **Guest Entry & Exit Detection** | **Partially implemented** | Backend `GuestVisit` lifecycle works on explicit event API calls, but Edge AI does not generate guest events |
| **After-Hours Intrusion & Schedule Alerts** | **Partially implemented** | `LocationSchedule` CRUD & alert generation on API exist, but no automated schedule evaluation emits `after_hours_*` events |
| **AI Engine / Events Archive / Settings Pages** | **Not implemented or not connected** | Mapped to `PlaceholderPage` in `client/src/App.tsx` |
