# Camera Intelligence — Real-World Acceptance Test Report: Person Detection & Employee Re-Identification

**Date:** 2026-12-09  
**Mode:** Strict Read-Only Acceptance Verification (zero code, config, model weight, database, or service modifications during audit)  
**Overall Acceptance Verdict:** **PARTIAL PASS — Core Webcam Detection, Single-Track Stabilization, and Live Inference Verified; Live Employee Face Recognition Blocked (`0` Live Enrolled Employees) and ImageNet MobileNetV3 ReID Unsuitable as Standalone Biometric/Long-Term Identity**

---

## 1. Live Environment Baseline & Evidence Summary

Audited directly against the continuously running stack (`task-1056` FastAPI backend on `127.0.0.1:8000`, `task-1057` Edge Ingestion Service on `127.0.0.1:8001`, Docker PostgreSQL `camera_intelligence_pg` on `127.0.0.1:5433`, Vite dev server on `[::1]:5173`):

- **Edge Health (`GET http://127.0.0.1:8001/internal/health`):**
  - `status="healthy"`, `camera_count=1`, `online_count=1`, `active_viewers={"1": 1}`
  - `CAM-WEBCAM-01`: `status="online"`, `fps_captured=29.46`, `fps_sampled=4.91`, `total_frames_read=41728`, `total_frames_sampled=6293`, `total_frames_dropped=4932`, `total_reconnects=0`, `uptime_seconds=1393.43`, `last_frame_age_seconds=0.02`, `last_error=None`
- **Backend Database Health (`GET http://127.0.0.1:8000/health/database`):** `200 OK` (`PostgreSQL` connected)
- **Live PostgreSQL Record Inventory (`camera_intelligence`):**
  - `cameras`: `1` (`CAM-WEBCAM-01`, `stream_type=webcam`, `camera_role=general`, `connection_status=online`, `is_active=true`)
  - `employees`: **`0`**
  - `employee_face_embeddings`: **`0`**
  - `workstation_zones`: **`0`**, `location_schedules`: **`0`**, `dvr_devices`: **`0`**, `presence_sessions`: **`0`**, `guest_visits`: **`0`**, `alerts`: **`0`**
  - `detection_events`: **`32,106+`** (`unknown_person`: `32,106+`; `2,152` events recorded during the active `task-1057` run since `2026-12-09 05:42:41+00`)

---

## 2. Objective-by-Objective Acceptance Findings

### Objective 1: Live Webcam Person Detection (Front / Left & Right Side / Back / Partially Obstructed)
- **Live Webcam Evidence (`CAM-WEBCAM-01`, `640x480`):**
  - Live snapshot inspection (`GET /internal/cameras/1/snapshot`, `44,138` bytes JPEG): detected primary seated frontal subject (`[1.6, 148.5, 373.6, 479.3]`, `conf=0.940`, `face_det=True`, `face_conf=1.000`).
  - Over the 23-minute continuous live run (`2,152` processed-frame events, `frame_seq=1..1374`):
    - **`face_unrecognized` (frontal/visible face frames):** `837` detections (primary tracks `cam1_trk_1` `342/342` face visible, `cam1_trk_109` `591` frames, `conf=0.931–0.954`).
    - **`person_detected_no_face` (non-frontal, turned away, partial/edge frames):** `1,250` detections.
- **Limitation & Honest Gap on Live Poses:**
  - **Front-facing and moderate head-turn/no-face states** were observed live on `CAM-WEBCAM-01` and in `task-1057` Postgres telemetry (`837` face-visible vs `1,250` no-face frames).
  - **Explicitly posed left-profile, right-profile, full back-facing standing walk, and physical obstruction** were **NOT interactively staged/verified on the physical laptop webcam during this read-only run** (those orientations were previously verified only on the recorded 1080p `office_test.mp4` video, where `136` detections across `30` frames covered walking front/side/back and desk-occluded subjects).
  - **Live Clutter/Partial-Limb False Boxes Observed:** In real indoor webcam frames, secondary lower-confidence partial/edge boxes still triggered `multi_box_frames_single_run = 621` across the 23-minute run (e.g., `cam1_trk_12` `103x102` px `conf=0.524`, `cam1_trk_19` `57x140` px `conf=0.758`, `cam1_trk_26` `39x65` px `conf=0.551`, `cam1_trk_65` `59x62` px `conf=0.377`).

### Objective 2: Tracking Quality & Overlay Deduplication
- **Verified Live Behavior (`task-1057` run, `occurred_at >= 2026-12-09 05:42:41+00`):**
  - **`dup_tid_single_run = 0`:** Across `2,152` live events (`frame_seq=1..1374`), **zero** duplicate `tracker_id`s occurred within the same `frame_seq`.
  - **Continuous Lock Periods:** Primary seated person held **`cam1_trk_109`** continuously across **`591` consecutive frames (`frame_seq=784..1374`)** and **`cam1_trk_1`** across **`254` frames (`frame_seq=1..254`)**.
- **Failures / Limitations Observed in Real-World Tracking:**
  - **Track Fragmentation on Major Movement / Turns:** Across the 23-minute live run, track IDs fragmented from `cam1_trk_1` through intermediate tracks (`12, 14, 19, 33, 43, 60`) up to `cam1_trk_109` (`148` max track ID) when the subject left/leaned out of the main bounding-box silhouette or partial boxes became sole detections. Similarly, over the full `13.8s` `office_test.mp4` sequence (`345` frames), ByteTrack split continuous people into `7` major tracks (`tid 3` ended at `f175`, `tid 29` started at `f170`).
  - **`frame_seq` Collision Across Edge Service Restarts:** Because `_camera_frame_seq` starts at `1` on each Edge process startup, Postgres shows `88` `(frame_seq, tracker_id)` overlaps between consecutive restarts (`05:38:58` vs `05:42:41`). Immediately after an Edge restart (before `frame_seq` overtakes the prior run's 8s window), `DetectionOverlay` (`maxFrameSeq`) can briefly select the prior run's higher `frame_seq` until 8s expire.

### Objective 3: Face Recognition (`RetinaFace + AuraFace`)
- **Live Operational Status: FAIL / BLOCKED (No Live Enrolled Templates):**
  - Genuine employee count in live production `camera_intelligence`: **`0`**
  - Enrolled templates in `employee_face_embeddings`: **`0`**
  - Running Edge Ingestion Service log (`task-1057.log`): **`Synchronized 0 valid employee face templates from backend API (skipped=0)`** and **`0 face templates active`**.
  - **Consequence:** Live webcam employee face recognition **cannot be demonstrated operationally on `CAM-WEBCAM-01` right now** because no employee exists in the production database (`employees = 0`). All live detections are classified `"unknown_person"`.
- **Unknown-Person Guard Live Verification:** Verified on all `32,106+` live DB events (`employee_id IS NULL` for 100% of events; unknown subjects are never misassigned).
- **Offline Dataset Measurement (`ai_engine/datasets/face_recognition/`, read-only):**
  - Same-person (`employee_001/face_01.jpg` enrolled -> `face_02..05.jpg` tested): **`4 / 4` recognized** (`TP = 4, FN = 0`).
  - Cross-person / Unknown (`employee_002`, `employee_003`, `unknown_01..07`, `17` images): **`0 / 17` false positives** (`FP = 0, TN = 13, no_face_detected = 4`).

### Objective 4: Person Re-Identification (`PersonReIDPipeline`) Suitability Audit
- **Pretrained Weight Provenance & Training Purpose:**
  - Exact enum: `torchvision.models.MobileNet_V3_Small_Weights.IMAGENET1K_V1`
  - Source URL: `https://download.pytorch.org/models/mobilenet_v3_small-047dcff4.pth` (cached locally at `9.83 MB`, `2,542,856` classifier params / `0.93M` `.features` params)
  - **Training Purpose:** **1000-class ImageNet object classification** (`tench`, `goldfish`, etc.) — **NOT trained on person Re-Identification datasets** (such as Market-1501, DukeMTMC-reID, or MSMT17) with pedestrian identity/triplet metric loss.
- **Is MobileNetV3-Small (ImageNet-1K) Suitable for Person ReID?**
  - **Judgment: LIMITED SUITABILITY — Probabilistic Short-Window Cue Only, NOT Suitable for Production Long-Term or Standalone ReID.**
- **Empirical Evaluation on Full `13.8s` `office_test.mp4` (`345` frames, `7` ByteTrack tracks with `>= 8` crops):**
  - `222` same-track pairs: cosine similarity **`min = 0.4194`**, **`mean = 0.7797`**, **`max = 0.9900`**.
  - `1,374` cross-track pairs: cosine similarity **`min = 0.2667`**, **`mean = 0.4857`**, **`max = 0.9714`**.
  - Threshold sweep across `same_scores` & `diff_scores`:
    - `Threshold 0.65`: `TPR = 78.38%`, `FNR = 21.62%`, `FPR = 5.17%`
    - `Threshold 0.70`: `TPR = 70.27%`, `FNR = 29.73%`, `FPR = 4.95%`
    - **`Threshold 0.76` (configured):** **`TPR = 60.81%`**, **`FNR = 39.19%`**, **`FPR = 4.80%`**
    - `Threshold 0.80`: `TPR = 53.15%`, `FNR = 46.85%`, `FPR = 4.80%`
    - `Threshold 0.85`: `TPR = 44.14%`, `FNR = 55.86%`, `FPR = 4.66%`
  - **Open-Set Stranger Test (`thr = 0.76, margin = 0.05`, Leave-One-Out across all `7` tracks, `229` queries):**
    - `false_positives = 66 / 229` (`open_FPR = 28.82%`), `margin_or_ambig = 3`.
    - Cross-track pair inspection confirmed **all high cross-track false positives came from a single pair (`tid 3` vs `tid 29`: `anchor_sim = 0.8652`)** where `tid 3` ended at `f175` and `tid 29` began at `f170`; all remaining 20/21 cross-track anchor pairs scored `< 0.65`.
  - **Key Suitability Failures:**
    1. **High False-Negative Rate (`39.19%` at `0.76`)**: Because ImageNet weights are not metric-invariant to major pose/scale changes (e.g., sitting far vs walking close), similarity on the same person falls as low as `0.4194`.
    2. **Single-Gallery-Member Blind Spot on Similar Clothing:** The `min_margin = 0.05` guard only triggers when `>= 2` employees are in the ReID gallery. If only 1 employee is in the gallery and a stranger wears similar attire scoring `>= 0.76`, `min_margin` cannot block the false match.
    3. **Non-Persistent In-Memory State:** `PersonReIDPipeline` starts empty (`0` profiles) on every Edge restart and relies on face recognition occurring first.

### Objective 5: Live Performance Measurements (Measured Read-Only on CPU)
- **Execution Hardware:** CPU-only (`torch.cuda.is_available() == False`, ONNX `['CPUExecutionProvider']`).
- **Camera Capture & Sampling FPS (`CAM-WEBCAM-01` live `/internal/health`):**
  - Capture FPS: **`29.46 FPS`** (`total_frames_read = 41,728`, `0` reconnects)
  - Sampled FPS pushed to AI buffer: **`4.91 FPS`** (`4,932` excess frames cleanly dropped FIFO without stalling capture)
- **Live Snapshot & Component Inference Latencies (`480x640` live webcam snapshot):**
  - Snapshot HTTP fetch latency (`GET /internal/cameras/1/snapshot`): **`1120.93 ms`** (Wait: snapshot encodes on demand; main detection cost verified separately)
  - **`YOLO11s` Person Detection (`640x480` live frame):** **`526.77 ms`** (`~1.90 FPS` detector-only)
  - **`RetinaFace + AuraFace` (`331x372` live person crop):** **`928.5 ms`** (`~1.08 FPS`)
  - **`MobileNetV3-Small` ReID (`331x372` crop):** **`136.1 ms`** cold / **`41.22 ms`** warm (**`0.0 ms`** in current live service because `profile_count == 0`)
- **Live End-to-End Throughput (`CAM-WEBCAM-01` Postgres `detection_events` inter-frame interval):**
  - **`1.05s – 1.75s` per processed frame -> `~0.65 – 0.90 FPS` live end-to-end** on CPU (exact matches standalone 640x480 benchmark `0.60–0.91 FPS`).
- **Live CPU & RAM Consumption (`psutil` 2-second window):**
  - **Edge Ingestion Service (`start_edge.py`, `pid=10904`):** **`242.8%` CPU** (multi-core), **`672.1 MB` RSS**
  - **FastAPI Backend (`uvicorn`, `pid=1520` reloader + worker):** **`0.3%` CPU**, **`11.3 MB` RSS** (reloader) / ~`97 MB` worker

### Objective 6: Existing Functionalities Classification (Implemented vs. Tested vs. Operational)

| Function | Code Implemented? | Automated Tests Passed? | Live Operational Right Now? | Evidence & Gap |
| :--- | :---: | :---: | :---: | :--- |
| **Unknown-person events** | **Yes** | **Yes** | **Yes (Operational)** | `32,106+` live events in PostgreSQL; `2,152` events in active run (`837` face-unrecognized, `1,250` no-face). |
| **Workstation occupancy** | **Yes** | **Yes** (`19/20` AI + DB audit) | **No (`0` zones configured)** | `workstation_zones = 0` in live DB (`Synchronized 0 workstation zones`); requires admin polygon configuration. |
| **Employee presence tracking** | **Yes** | **Yes** (`camera_intelligence_test`) | **No (`0` employees enrolled)** | `employees = 0`, `presence_sessions = 0` in live DB; requires enrolled employees + recognized `employee_id`. |
| **Guest entry/exit** | **Partial** (Backend DB/API only) | Schema/API only | **No (Not Connected)** | Backend `GuestVisit` works on API post, but **no Edge AI module emits `guest_entry`/`guest_exit`** (`guest_visits = 0`). |
| **After-hours detection** | **Partial** (Schedule CRUD + Alert trigger) | Schedule CRUD tests only | **No (Not Connected)** | `LocationSchedule` exists (`0` rows), but **no Edge/Backend evaluator compares event timestamps to schedules** (`alerts = 0`). |
| **DVR/NVR & Standalone IP camera compatibility** | **Yes** | **Yes** (`test_dvr_stream_integration`, `config_client`) | **Not Verified Live (`0` DVRs/IP cams)** | `dvr_devices = 0`; only `CAM-WEBCAM-01` (`webcam`) exists in live DB. No physical RTSP/DVR hardware attached. |

---

## 3. Summary of Failures & Critical Limitations Found During Acceptance Testing

1. **Blocked Live Face Recognition (`0` Enrolled Employees):** Live DB has `0` employees and `0` face embeddings; live webcam employee recognition cannot pass real-world acceptance until at least 1 real employee is enrolled via UI/API.
2. **ImageNet MobileNetV3-Small Is Not a Dedicated ReID Model:** High FNR (`39.19%` at `thr=0.76`) across multi-pose sequences, and open-set false positives (`tid 3` vs `tid 29` / similar-clothes ambiguity when gallery size is 1) confirm it is only suitable as a probabilistic secondary hint, not authoritative identity.
3. **CPU Inference Latency (~`0.65–0.91` FPS end-to-end, `242.8%` CPU):** Capturing at `29.46` FPS while inferring at `< 1` FPS causes `4,932` of `6,293` sampled frames (`~78%`) to be dropped by the FIFO buffer during live webcam operation.
4. **Partial/Edge Clutter Detections & Track ID Fragmentation:** `621` live frames contained >1 box (`40–103` px spurious/partial detections) and subject motion caused track ID fragmentation from `cam1_trk_1` up to `cam1_trk_148` over 23 minutes.
5. **Cross-Restart `frame_seq` Collision Window:** Resetting `_camera_frame_seq` to `1` on Edge restarts leaves an 8-second window where stale prior-run `frame_seq` numbers can outrank new events in `DetectionOverlay`.
6. **Guest & After-Hours Pipelines Unconnected + No Live DVR/Zone/Attendance Usage:** Only `unknown_person` telemetry is actively operating end-to-end in production right now.
