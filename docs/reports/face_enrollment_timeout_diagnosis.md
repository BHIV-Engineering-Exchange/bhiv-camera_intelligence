# Face Enrollment Upload Timeout Diagnosis Report

**Date:** 2026-12-09  
**Mode:** Strict Read-Only Investigation (no code, configuration, database, or running service changes made)

---

## 1. Executive Root Cause

The `POST /api/v1/employees/8/face-enrollments/upload` request was **aborted by the frontend Axios client at 10.01 seconds** because:

1. **Global 10-Second Axios Timeout (`client/src/api/client.ts` line 7):** `apiClient` sets `timeout: 10000` (10 seconds) globally, and `faceEnrollmentService.enrollFaceFromImage()` (`client/src/services/faceEnrollmentService.ts` lines 67–75) does **not** pass a higher per-request `timeout`.
2. **CPU-Bound RetinaFace Extraction Exceeding 10 Seconds (`ai_engine/stream/edge_frame_server.py` -> `face_pipeline.py`):** While `LivePipelineWorker` is actively running `YOLO11s + RetinaFace + AuraFace` on the live webcam (`CAM-WEBCAM-01`) on CPU, `/internal/face/extract-embedding` runs `RetinaFace ResNet34` on the **full unresized uploaded portrait** on CPU. Live measurement on a single `1920x1080` portrait (`unknown_02.jpg`) against the running Edge service took **`8.041 seconds`**; any higher-resolution portrait (`> 1080p`), CPU contention spike, or multi-image (`2–5` portrait) upload exceeds `10.0s`, causing Axios to cancel the request mid-flight.

---

## 2. Component-by-Component Findings

### 1. `FaceEnrollmentModal.tsx` (`client/src/components/enrollment/FaceEnrollmentModal.tsx`)
- Validates file MIME type (`JPEG/PNG/WebP`) and size (`<= 5 MB` each), loads preview metadata cleanly, and submits `selectedFiles` via `faceEnrollmentService.enrollFaceFromImage(employee.id, selectedFiles, ...)`.
- Performs no local timeout or AbortController cancellation of its own.

### 2. `faceEnrollmentService.ts` (`client/src/services/faceEnrollmentService.ts` lines 42–77)
- Builds `FormData` (`file` or `files`) and calls `apiClient.post('/api/v1/employees/${employeeId}/face-enrollments/upload', formData, { headers: { 'Content-Type': 'multipart/form-data' } })`.
- Does **not** specify a `timeout` override in the Axios request config, so it inherits the global `10000 ms` limit.

### 3. Axios Instance (`client/src/api/client.ts` lines 5–12)
```ts
export const apiClient = axios.create({
  baseURL: API_BASE_URL,
  timeout: 10000,
...
```
- **Confirmed:** The frontend **aborts the request at `10,000 ms`** (`10.01s` in Browser Network).

### 4. Backend Upload Endpoint & Bridge (`server/app/api/v1/endpoints/face_enrollments.py` & `server/app/services/edge_bridge_service.py`)
- `enroll_face_from_image()` (`face_enrollments.py` lines 56–164) reads uploaded bytes and awaits `edge_bridge_service.extract_face_embedding(...)` **sequentially per uploaded file** before calling `face_enrollment_service.enroll_face_template()`.
- **Separate Backend Timeout Confirmed (`edge_bridge_service.py` line 297):**
  ```python
  extract_timeout = max(self.timeout, 15.0)
  ```
  (`EDGE_FRAME_TIMEOUT_SECONDS` defaults to `5.0`, so `extract_face_embedding` enforces a **`15.0`-second `httpx.AsyncClient` timeout per image**, returning `HTTP 504 Gateway Timeout` if Edge exceeds 15s on a single image).
- `trigger_sync()` (`line 335`) uses `self.timeout` (`5.0`s), best-effort.

### 5. Edge `/internal/face/extract-embedding` (`ai_engine/stream/edge_frame_server.py` lines 284–356)
- Decodes image bytes with `cv2.imdecode`, then runs `detect_face_and_landmarks(img_bgr)` (RetinaFace ResNet34 on CPU at full padded resolution without pre-downscaling oversized portraits), `align_face_112x112()`, and `extract_embedding_512d()` (AuraFace ONNX CPU).
- `EdgeFrameServer` (`uvicorn`) enforces **no** internal route timeout of its own.
- **Direct Runtime Benchmark (read-only against live `127.0.0.1:8001`):** A single `1920x1080` JPEG (`unknown_02.jpg`) took **`8.041 seconds`** (`HTTP 200`, `dim=512`) while live webcam inference was running. Higher-resolution phone/webcam photos or multi-angle uploads easily exceed Axios's `10.0s` timeout.

### 6. Backend & Edge Logs Evidence (`task-1056.log`, `task-1057.log`)
- **Backend Log (`task-1056.log`):**
  - Line `5884`: `POST /api/v1/employees HTTP/1.1" 201 Created` (employee created successfully)
  - Line `5906`: `OPTIONS /api/v1/employees/8/face-enrollments/upload HTTP/1.1" 200 OK` (CORS preflight passed)
  - **No `POST /api/v1/employees/8/face-enrollments/upload` completion line appears** because Uvicorn logs requests upon response completion, and the client closed the TCP socket when Axios cancelled at `10.01s` while backend/Edge were still processing.
- **Edge Log (`task-1057.log`):**
  - Continues normal `60s` sync (`0 face templates active`) and `10s` batch heartbeats with no crash or unhandled exception.

---

## 3. Direct Answers to Diagnostic Questions

1. **Does the frontend abort the request after 10 seconds?**  
   **Yes.** `client/src/api/client.ts` configures `timeout: 10000` globally on `apiClient`, and `faceEnrollmentService.enrollFaceFromImage()` does not override it.
2. **Is embedding extraction still processing when the request is cancelled?**  
   **Yes.** Edge CPU extraction (`RetinaFace ResNet34` on unresized portraits + `AuraFace ONNX` under concurrent live webcam load) measured **`8.041s`** for a single `1080p` image, so larger or multi-image uploads are still running on Edge/backend when Axios cancels at `10.01s`.
3. **Does the backend or Edge have a separate timeout?**  
   **Backend has a `15.0s` per-image timeout** in `EdgeBridgeService.extract_face_embedding()` (`extract_timeout = max(self.timeout, 15.0)`), which returns `504 Gateway Timeout` if a single image exceeds 15s. Edge `/internal/face/extract-embedding` has no internal timeout.
4. **Does the failed request leave any partial database records?**  
   **No.** `camera_intelligence` PostgreSQL inspection confirmed:
   - `employees`: `id=8 | employee_code=1234 | full_name=SHIVAM PAL | enrollment_status=pending | is_active=t` (clean employee created earlier at line `5884`).
   - `employee_face_embeddings`: **`0` rows** (DB persistence in `enroll_face_template()` only executes after Edge extraction succeeds).

---

## 4. Recommended Fix Direction (For Subsequent Implementation Task)

1. Override Axios timeout in `faceEnrollmentService.enrollFaceFromImage()` (e.g., `timeout: 60000`) to accommodate CPU multi-angle extraction.
2. Increase `extract_timeout` in `EdgeBridgeService.extract_face_embedding()` (e.g., `45.0`s) and/or downscale oversized portraits (`max(h, w) > 1280` -> `1280` max side, preserving aspect ratio) before `RetinaFace` inference in `/internal/face/extract-embedding` so portrait extraction completes in `~1–2s` on CPU instead of `8–15s`.
