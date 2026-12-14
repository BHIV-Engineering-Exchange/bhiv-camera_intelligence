# Orientation-Independent Person Detection and Employee Re-Identification Report

**Date:** 2026-12-09  
**Deliverable:** Implementation & verification of orientation-independent person detection, ByteTrack stability, track-persistent face recognition, lightweight probabilistic person Re-Identification (ReID), multi-angle face enrollment, and live dashboard overlay deduplication.

---

## 1. Root Causes Identified (Phase 1 Audit)

Live PostgreSQL inspection (`detection_events`), runtime Edge telemetry, and frontend overlay code inspection identified four root causes behind the overlapping `"Unknown Person"` boxes and lost identities:

1. **Temporal Overlay Stacking (`DetectionOverlay.tsx` + `CameraTile.tsx`):**
   - `LivePipelineWorker` emits a `DetectionEvent` per tracked person on every processed frame.
   - `DetectionOverlay.tsx` rendered all recent events within a `1500 ms` burst window without grouping by `frame_seq` or deduplicating by `tracker_id`. As a person moved slightly across 3–5 frames within 1.5s, multiple shifted bounding boxes for the same `cam1_trk_91` rendered stacked on top of one another.
2. **Loose YOLO NMS & Unfiltered Nested/Tiny False Detections (`detector.py`):**
   - `PersonDetector.detect_and_track()` did not pass `iou` (defaulting to Ultralytics `0.70`) and applied no minimum spatial size or containment filtering. Live database rows confirmed tiny spurious edge boxes (`43x119` px `cam1_trk_109`) and nested torso sub-boxes (`62x51` px `cam1_trk_111` completely inside `[62, 149, 568, 478]` `cam1_trk_91`) being emitted concurrently and tracked as separate `"Unknown Person"` entities.
3. **Aggressive New-Track Spawning & No Track-Level Identity Retention (`tracker.py`, `pipeline_worker.py`):**
   - Although `TrackHistory` defined `recognized_employee_id`, `LivePipelineWorker` never read or populated it. Whenever a recognized employee turned sideways or away from the camera, the very next frame discarded their verified identity and emitted `"unknown_person"`.
   - Meanwhile, default `bytetrack.yaml` (`track_buffer=30`, `new_track_thresh=0.25`) allocated noisy tracks on momentary artifacts.
4. **Identical Overlay Labels for Detection vs. Face Mismatch (`DetectionOverlay.tsx`, `pipeline_worker.py`):**
   - Every non-recognized person event rendered `"Unknown Person"`, conflating `"Person Detected (No Visible Face)"` (e.g., back/side/occluded views) with `"Face Detected But Unmatched"`.

---

## 2. Architecture Changes Implemented

Preserved the existing Camera Intelligence architecture (`YOLO11s`, `ByteTrack`, `RetinaFace`, `AuraFace`, `CameraStreamManager`, `EdgeIngestionService`, DVR/RTSP/ONVIF/webcam support, `camera_id` isolation, and `DetectionEventCreate` event contracts):

1. **Orientation-Independent YOLO11s & Artifact Suppression (`ai_engine/pipeline/detector.py`, `ai_engine/config.py`):**
   - Set balanced `PERSON_CONFIDENCE_THRESHOLD = 0.35` and explicit `PERSON_NMS_IOU_THRESHOLD = 0.50` (`iou=0.50`) so full/partial/side/back humans are retained while duplicate overlapping detections on the same body are suppressed.
   - Added minimum plausible person dimensions (`24x28` px) and `_filter_detections()` containment check: suppresses low-confidence nested sub-boxes (`containment >= 0.85` and `area <= 0.25 * parent_area`) and guarantees unique `tracker_id` per frame.
2. **Tuned ByteTrack Tracking (`ai_engine/pipeline/bytetrack_tuned.yaml`):**
   - Configured `track_high_thresh: 0.30`, `track_low_thresh: 0.10`, `new_track_thresh: 0.35`, `track_buffer: 45`, `match_thresh: 0.85`, `fuse_score: True` alongside per-`camera_id` `_trackers_by_camera` state isolation.
   - On live `CAM-WEBCAM-01` after restart, multi-box/track drift (`cam1_trk_91, 109, 110, 111`) collapsed to a single stable `cam1_trk_1` across consecutive frames (`frame_seq = 156..160`).
3. **Probabilistic Person Re-Identification (`ai_engine/pipeline/reid_pipeline.py`):**
   - Implemented `PersonReIDPipeline` using a multi-part spatial CNN architecture (**MobileNetV3-Small** `.features`) capturing **2304D** L2-normalized appearance features (`global + head/shoulders + upper torso + lower body`) plus **1152D upper-body features** (`head/shoulders + torso`) when lower body is occluded (`h/w < 1.35`).
   - Kept appearance profiles strictly **in-memory and separate** from `employee_face_embeddings` PostgreSQL biometric storage (`sync_active_employees` prunes removed employees).
   - Enforces conservative threshold (`REID_MATCH_THRESHOLD = 0.76`, `0.80` for upper-only occluded crops) **plus** a second-best separation margin guard (`REID_MIN_MARGIN = 0.05`) so similar-clothing employees classify as `"ambiguous"` (`matched_employee_id = None`) rather than false-matching.
   - Explicitly tags ReID associations with `identity_status = "reid_matched"`, `identity_method = "reid_probabilistic"`, `is_probabilistic = True`, and `biometric_verified = False`.
4. **Track-Scoped Face Identity Persistence & Multi-Angle Face Recognition (`ai_engine/pipeline/tracker.py`, `face_pipeline.py`, `pipeline_worker.py`):**
   - Updated `TrackHistory` (`set_identity`, `clear_identity`, `recognition_source`, `face_mismatch_streak`).
   - When `RetinaFace + AuraFace` confirms an employee (`classification == "recognized"`), `LivePipelineWorker` binds the identity to that active ByteTrack track and EMA-updates the employee's appearance profile in `PersonReIDPipeline`.
   - When a person turns sideways or away (no visible face) on the same continuous track within `TRACK_FACE_RETENTION_SECONDS` (`30s`), identity is preserved as `track_face_retained` (`employee_recognized`) rather than falsely emitting `"unknown_person"`. Only `>= 2` consecutive clear (`face_conf >= 0.85`) non-matching faces invalidate a track's face identity.
   - Added minimum inter-ocular landmark distance guard (`>= 8.0` px) in `align_face_112x112()` and multi-angle template support (`dict[str, list[np.ndarray]]`) in `FaceProcessingPipeline.set_enrolled_templates()`.
5. **Multi-Angle Genuine Face Enrollment & `employee_name` Sync (`server/app/api/v1/endpoints/face_enrollments.py`, `schemas/face_enrollment.py`, `face_enrollment_service.py`, `config_client.py`, `FaceEnrollmentModal.tsx`):**
   - `POST /api/v1/employees/{id}/face-enrollments/upload` now accepts `1 to 5` consented portrait images (`files` or `file`), extracts genuine 512D AuraFace embeddings via Edge `/internal/face/extract-embedding`, computes an L2-normalized multi-angle centroid, persists cleanly to PostgreSQL, and syncs `employee_name` in `/api/v1/face-enrollments/edge-sync`.
   - Updated `FaceEnrollmentModal.tsx` and `faceEnrollmentService.ts` to support multi-angle portrait selection (`1–5` photos).
6. **Live Overlay Deduplication & Identity Source Badges (`client/src/components/live/DetectionOverlay.tsx`, `CameraTile.tsx`):**
   - Renders strictly **one box per tracked person** on screen by filtering to the maximum non-stale `frame_seq` (with fallback `tracker_id` deduplication) and dynamically scaling `viewBox` (`preserveAspectRatio="xMidYMid meet"`).
   - Displays concise track ID (`#trk_1`), employee name + `[Track]` or `[ReID]` distinction, and `"Person (No Face)"` vs. `"Unknown Person"` badges.

---

## 3. ReID Model Evaluation & Selection

| Candidate Evaluated | Parameters / Weight Size | Extra Dependencies Required | Measured CPU Speed | Compatibility & Decision |
| :--- | :---: | :---: | :---: | :--- |
| **Color Histogram (HSV)** | 0M / 0 MB | None | ~1 ms | **Rejected:** Fails when two employees wear similar shirt colors; highly sensitive to illumination shifts. |
| **OSNet (`torchreid`)** | ~0.2–2.2M | `torchreid`, external weights | N/A | **Rejected:** `torchreid` not installed in `ai_engine\.venv` (constraint: avoid external bloat unless evaluated/needed). |
| **ResNet50 (`torchvision`)** | ~23.5M / ~98 MB | None (cached download) | Too heavy on CPU | **Rejected:** ~4x–5x slower on CPU alongside YOLO+RetinaFace+AuraFace. |
| **MobileNetV3-Small Multi-Part Spatial (`torchvision`, selected)** | **0.93M / ~9.8 MB** | **None** (`torchvision 0.29.2` installed) | **41.22 ms / crop** | **Selected:** Multi-part stripe pooling (`global + head + torso + lower`) captures anatomical structure cleanly with `0.0000` FMR on benchmark. |

---

## 4. Changed & Added Files

### Modified Files
- [config.py](file:///C:/Users/DELL/Desktop/New%20folder/bhiv-camera_intelligence/ai_engine/config.py) — Tuned `PERSON_CONFIDENCE_THRESHOLD` (`0.35`), added `PERSON_NMS_IOU_THRESHOLD` (`0.50`), min size bounds, ReID thresholds, and `TRACK_FACE_RETENTION_SECONDS`.
- [detector.py](file:///C:/Users/DELL/Desktop/New%20folder/bhiv-camera_intelligence/ai_engine/pipeline/detector.py) — Added `iou=0.50`, min box dimensions, `_filter_detections()` nested-artifact suppression, per-frame unique `tracker_id` guard, and `bytetrack_tuned.yaml` default.
- [tracker.py](file:///C:/Users/DELL/Desktop/New%20folder/bhiv-camera_intelligence/ai_engine/pipeline/tracker.py) — Extended `TrackHistory` with `set_identity()`, `clear_identity()`, `recognition_source`, `recognized_employee_name`, and `face_mismatch_streak`.
- [face_pipeline.py](file:///C:/Users/DELL/Desktop/New%20folder/bhiv-camera_intelligence/ai_engine/pipeline/face_pipeline.py) — Added multi-angle template support per employee and `< 8.0` px inter-ocular landmark quality rejection in `align_face_112x112()`.
- [pipeline_worker.py](file:///C:/Users/DELL/Desktop/New%20folder/bhiv-camera_intelligence/ai_engine/pipeline/pipeline_worker.py) — Integrated `frame_seq`, `TrackHistory` face identity persistence, `PersonReIDPipeline` appearance profile learning & fallback, `employee_names` map, and distinct `identity_status` metadata.
- [config_client.py](file:///C:/Users/DELL/Desktop/New%20folder/bhiv-camera_intelligence/ai_engine/client/config_client.py) — Parsed `employee_name` from `edge-sync` payload into `last_employee_names`.
- [service.py](file:///C:/Users/DELL/Desktop/New%20folder/bhiv-camera_intelligence/ai_engine/service.py) — Initialized `PersonReIDPipeline`, passed into `LivePipelineWorker`, synced `employee_names`, and pruned inactive ReID profiles via `sync_active_employees()`.
- [face_enrollment.py](file:///C:/Users/DELL/Desktop/New%20folder/bhiv-camera_intelligence/server/app/schemas/face_enrollment.py) & [face_enrollment_service.py](file:///C:/Users/DELL/Desktop/New%20folder/bhiv-camera_intelligence/server/app/services/face_enrollment_service.py) — Added `employee_name` to `EdgeFaceTemplateItem` in `/edge-sync`.
- [face_enrollments.py](file:///C:/Users/DELL/Desktop/New%20folder/bhiv-camera_intelligence/server/app/api/v1/endpoints/face_enrollments.py) — Upgraded `/upload` to support 1–5 consented portrait images fused across angles into an L2-normalized AuraFace primary template.
- [faceEnrollmentService.ts](file:///C:/Users/DELL/Desktop/New%20folder/bhiv-camera_intelligence/client/src/services/faceEnrollmentService.ts) & [FaceEnrollmentModal.tsx](file:///C:/Users/DELL/Desktop/New%20folder/bhiv-camera_intelligence/client/src/components/enrollment/FaceEnrollmentModal.tsx) — Updated UI and client service for multi-angle (`1–5` image) selection and upload.
- [DetectionOverlay.tsx](file:///C:/Users/DELL/Desktop/New%20folder/bhiv-camera_intelligence/client/src/components/live/DetectionOverlay.tsx) & [CameraTile.tsx](file:///C:/Users/DELL/Desktop/New%20folder/bhiv-camera_intelligence/client/src/components/live/CameraTile.tsx) — Enforced `frame_seq` + `tracker_id` deduplication, distinct face/track/ReID/no-face labels, and 2.5s event polling (`size=25`).

### Added Files
- [bytetrack_tuned.yaml](file:///C:/Users/DELL/Desktop/New%20folder/bhiv-camera_intelligence/ai_engine/pipeline/bytetrack_tuned.yaml) — Tuned ByteTrack thresholds (`track_buffer=45`, `new_track_thresh=0.35`, `match_thresh=0.85`).
- [reid_pipeline.py](file:///C:/Users/DELL/Desktop/New%20folder/bhiv-camera_intelligence/ai_engine/pipeline/reid_pipeline.py) — `PersonReIDPipeline` multi-part MobileNetV3-Small ReID module.
- [test_orientation_detection_and_reid.py](file:///C:/Users/DELL/Desktop/New%20folder/bhiv-camera_intelligence/tests/test_orientation_detection_and_reid.py) — Phase 8 automated multi-orientation, occlusion, track persistence, similar-clothing margin, cross-camera ReID, and multi-angle quality test suite.

---

## 5. Multi-Orientation, False-Match, and ReID Verification Results

### Automated Test Suites (Verified After Final Code Edits)
- **AI Engine Orientation, ReID & Pipeline Audit + Regression (`ai_engine\.venv`):** **76 / 76 PASSED** (`OK` in `100.46s`):
  - `test_orientation_detection_and_reid`: **6 / 6 passed**
  - `test_complete_ai_pipeline_audit`: **7 / 7 passed**
  - `test_webcam_auto_start`, `test_edge_template_sync_ai_engine`, `test_retinaface_face_pipeline`, `test_stream_manager_pipeline`, `test_dvr_stream_integration`, `test_edge_service_dispatcher`: **63 / 63 passed**
- **Backend Enrollment, Multi-Angle Upload, Sync & Event Lifecycle (`server\.venv`, `camera_intelligence_test`):** **86 / 86 PASSED** (`OK` in `24.49s`):
  - `test_complete_backend_enrollment_and_events_audit` (including `test_03_multi_angle_upload_and_employee_name_edge_sync` via live `127.0.0.1:8001` Edge Bridge): **3 / 3 passed**
  - `test_edge_template_sync_backend`, `test_face_enrollment_apis`, `test_event_apis`, `test_zone_and_schedule_apis`, `test_management_apis`: **83 / 83 passed**
- **Frontend Build & Lint (`client`):** `npm run build` (`tsc -b && vite build`) & `npm run lint` (`oxlint`, 59 files) passed with **0 errors and 0 warnings**.

### Front / Side / Back / Occlusion / Cross-Camera & False-Match Measurements
Measured directly on real `office_test.mp4` (`1920x1080`, 30 sampled frames spanning frontal, walking-side, back-facing, and seated desk-occluded subjects) and `ai_engine/datasets/face_recognition/`:

- **Multi-Orientation Detection & ByteTrack Stability (`office_test.mp4`, 30 frames):**
  - Detections collected: **`136` total boxes** (~4.5 persons/frame across seated/standing/walking orientations)
  - Unique ByteTrack IDs assigned across the 30-frame sequence: **`4` tracks** (`dup_tid_frames = 0`, zero duplicate simultaneous tracker IDs, zero nested `< 25%` sub-boxes)
- **ReID Gallery Accuracy & False-Match Rate (`office_test.mp4` tracks with `>= 5` appearances, `4` enrolled tracks tested across `96` later front/side/back/moving queries):**
  - True Positives (correct employee ReID match): **`68 / 96`** (**`70.83%`** rank-1 conservative match rate from single reference frame)
  - Conservative Unknown / Ambiguous Rejections (heavy turn/occlusion below `0.76` threshold): **`28 / 96`**
  - **False Matches (`fp_false_matches`):** **`0 / 96`** (**False-Match Rate = `0.0000` / 0.0%**)
- **Similar-Clothing Ambiguity Guard (`test_04_similar_clothing_false_match_guard_and_unknown_rejection`):**
  - When two employees in identical/near-identical dark attire yield top-1 vs. top-2 cosine difference `< 0.05` (`min_margin`), ReID strictly outputs `"ambiguous"` (`matched_employee_id = None`), avoiding false identity assignment.
  - Stranger images (`unknown_04.jpg`, `employee_002/face_01.jpg`, etc.) never falsely trigger `reid_matched` or `employee_recognized`.
- **Track Retention & Cross-Camera ReID:**
  - Verified on `LivePipelineWorker` that once an employee face is confirmed (`face_recognized`), turning sideways/away preserves employee association (`track_face_retained`), and observing the same person on a second camera (`camera_id=402`) with no visible face resolves via probabilistic ReID (`is_probabilistic=True`, `biometric_verified=False`).

---

## 6. Live Webcam Verification

Verified against actively running services (`.\run.ps1 backend`, `.\run.ps1 edge`, Docker `camera_intelligence_pg`):
- **Edge Health (`GET http://127.0.0.1:8001/internal/health`):** `status="healthy"`, `online_count=1`, `CAM-WEBCAM-01` `status="online"`, `fps_captured=29.65`, `fps_sampled=4.78`, `total_frames_read=7409`, `last_frame_age_seconds=0.02`.
- **Live Snapshot (`GET http://127.0.0.1:8001/internal/cameras/1/snapshot`):** HTTP `200`, `43,603` bytes JPEG.
- **Postgres Live Event Cleanliness (`detection_events`):** Latest consecutive frames (`frame_seq = 156..160`) emit **one single clean track `cam1_trk_1`** with `face_detected=true`, `identity_status="face_unrecognized"`, completely eliminating the previous duplicate `cam1_trk_109` / `110` / `111` noise. Production `employees` (`0`) and `employee_face_embeddings` (`0`) remain untouched.

---

## 7. Performance Benchmarks (CPU Runtime)

- **Hardware Confirmation:** `torch.cuda.is_available() == False`, `YOLO11s device = cpu`, `RetinaFace device = cpu`, `AuraFace providers = ['CPUExecutionProvider']`, `MobileNetV3-Small ReID device = cpu`.
- **Measured Latencies:**
  - `YOLO11s + ByteTrack` (`1920x1080`, `office_test.mp4` 30-frame mean): **`583.36 ms`**
  - `PersonReIDPipeline` (`MobileNetV3-Small` 256x128 crop mean): **`41.22 ms`** (skipped completely when `profile_count == 0`, 0 ms idle overhead)
  - `RetinaFace ResNet34` (person crop, measured earlier): **`459.06 ms`**
  - `AuraFace v1 ONNX` (112x112 aligned, measured earlier): **`354.18 ms`**
  - **Full End-to-End Pipeline (`640x480` person + RetinaFace + AuraFace + ReID profile extract):** **`1094.99 ms`** -> **`0.91 FPS`** on CPU (RSS memory: **`1006.4 MB`**).

---

## 8. Remaining Limitations

1. **Pure CPU Throughput (`~0.91 FPS` full pipeline):** Enabling a CUDA GPU would substantially increase end-to-end throughput (`>15–30 FPS`); on CPU, the bounded frame buffer drops intermediate frames to prevent capture stalling.
2. **In-Memory Appearance Gallery Across Edge Restarts:** By design (preserving existing PostgreSQL schema/migrations and keeping biometric templates separated from appearance vectors), ReID appearance profiles are built dynamically in Edge memory after an employee is recognized by face and cleared on service restart until re-observed.
3. **Clothing-Change Sensitivity:** While multi-part CNN pooling (`head + torso + lower`) reduces pure color sensitivity and `min_margin` prevents similar-attire false matches, long-term appearance ReID across major outfit changes (e.g., coat on/off or different day) drops below `0.76` cleanly to unknown rather than matching reliably without a face check.
4. **Live Webcam Employee Recognition Pending Operator Enrollment:** Production `camera_intelligence` still has `0` enrolled employees (`0` templates synced), so live webcam feed classifies faces as `face_unrecognized` until an admin enrolls employees via the UI/API.
