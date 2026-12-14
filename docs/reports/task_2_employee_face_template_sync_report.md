# Task 2 Report: Employee Face-Template Synchronization (Backend → Edge AI Engine)

## Summary
Implemented secure, narrowly scoped synchronization of active enrolled employee face templates from PostgreSQL (`employee_face_embeddings` + `employees`) through the FastAPI backend to the Edge AI Engine (`BackendConfigClient` → `EdgeIngestionService` → `FaceProcessingPipeline`), keeping biometric vectors strictly in memory at the edge and preserving existing camera, zone, and enrollment behaviors.

## Authentication & API Architecture
- **Authentication Mechanism Reused:** Reused the existing JWT Bearer authentication (`POST /api/v1/auth/login` via `EDGE_SERVICE_EMAIL` / `EDGE_SERVICE_PASSWORD` or `EDGE_SERVICE_TOKEN` in `BackendConfigClient`) and operator-tier RBAC dependency (`require_operator`), matching `/api/v1/events` and `/api/v1/cameras/heartbeat/batch`.
- **Endpoint Added:** `GET /api/v1/face-enrollments/edge-sync` (declared prior to `/face-enrollments/{embedding_id}` so FastAPI resolves the static path cleanly).
  - **Access Control:** Rejects unauthenticated requests (`401`/`403`) and `viewer` users (`403 Forbidden`); scopes non-`super_admin` operators to their assigned `user_locations` (returning `403 Forbidden` on unauthorized `location_id`).
  - **Filtering:** Returns only records where `EmployeeFaceEmbedding.is_active == True`, `EmployeeFaceEmbedding.is_template == True`, `Employee.is_active == True`, and `Employee.enrollment_status == 'enrolled'`, with optional `location_id`, `model_name` (default `auraface_v1_glintr100`), and `model_version` filters.
  - **Public Endpoint Isolation:** Existing metadata endpoints (`GET /api/v1/employees/{employee_id}/face-enrollments`, `GET /api/v1/face-enrollments/{embedding_id}`) remain untouched and never return raw vectors.

## Files Changed / Added
1. **`server/app/schemas/face_enrollment.py`**
   - Added `EdgeFaceTemplateItem` (`template_id`, `employee_id`, `employee_code`, `location_id`, `model_name`, `model_version`, `embedding_dim`, `embedding`, `updated_at`) and `EdgeFaceTemplateSyncResponse` (`model_name`, `total`, `items`).
2. **`server/app/services/face_enrollment_service.py`**
   - Added `list_active_templates_for_edge_sync()` enforcing operator RBAC, location scoping, active template/employee filtering, finite 512D vector validation, and one active template per employee without logging raw vectors.
3. **`server/app/api/v1/endpoints/face_enrollments.py`**
   - Added `GET /api/v1/face-enrollments/edge-sync` route using `require_operator`.
4. **`ai_engine/pipeline/face_pipeline.py`**
   - Added `threading.RLock()` (`_templates_lock`) for thread-safe atomic replacement in `set_enrolled_templates()`, snapshot reading in `verify_against_templates()`, finite/512D/non-zero norm validation, and `enrolled_template_count` property.
5. **`ai_engine/client/config_client.py`**
   - Added `fetch_face_templates()` consuming `GET /api/v1/face-enrollments/edge-sync`, distinguishing API/network errors (`None`) from valid empty responses (`{}`), and validating `employee_id`, `model_name` compatibility, `embedding_dim == 512`, finite floats, activation flags, and L2 norm (`[0.95, 1.05]`).
   - Hardened `request_adapter` exception handling inside `_http_get()`.
6. **`ai_engine/service.py`**
   - Updated `EdgeIngestionService.sync_configuration()` (invoked at startup, periodic sync, and `/internal/sync`) to fetch templates via `config_client.fetch_face_templates()` and atomically update `face_pipeline.set_enrolled_templates()` when a valid response is received, while preserving the last valid in-memory templates if sync fails (`None`).
   - Added `enrolled_templates` count to `get_health()["pipeline"]`.
7. **`tests/test_edge_template_sync_backend.py`** *(New)*
   - Backend API & PostgreSQL verification suite (5 tests).
8. **`tests/test_edge_template_sync_ai_engine.py`** *(New)*
   - AI Engine & Edge sync verification suite (4 tests).

## Verification Results

| Suite | Command | Outcome | Coverage |
| --- | --- | --- | --- |
| Backend Edge Sync | `.\server\.venv\Scripts\python.exe tests\test_edge_template_sync_backend.py -v` | Passed (5/5 in 2.517s) | Auth/viewer 403, operator location RBAC, inactive/non-enrolled filtering, empty model response, public endpoint sanitization, deactivation & `/set-primary` restore |
| Face Enrollment APIs | `.\server\.venv\Scripts\python.exe tests\test_face_enrollment_apis.py -v` | Passed (14/14 in 1.542s) | Zero regression in enrollment, validation, RBAC, and template management |
| AI Engine Template Sync | `.\ai_engine\.venv\Scripts\python.exe tests\test_edge_template_sync_ai_engine.py -v` | Passed (4/4 in 14.788s) | Multi-template add/update/remove, empty response clearing, malformed/incompatible rejection, outage resilience preserving last valid cache, camera & zone sync |
| Edge Service & Dispatcher | `.\ai_engine\.venv\Scripts\python.exe tests\test_edge_service_dispatcher.py -v` | Passed (13/13 in 8.781s) | Zero regression in persistent queue, camera/zone sync, service lifecycle, and pipeline integration |
| RetinaFace Pipeline | `.\ai_engine\.venv\Scripts\python.exe tests\test_retinaface_face_pipeline.py -v` | Passed (4/4 in 7.458s) | Zero regression in RetinaFace detection, landmarks, and AuraFace 512D embeddings |
| Stream Manager & Pipeline | `.\ai_engine\.venv\Scripts\python.exe tests\test_stream_manager_pipeline.py -v` | Passed (14/14 in 14.238s) | Zero regression in video workers, YOLO11s/ByteTrack, and pipeline worker |
| Live Runtime Smoke Check | `GET /api/v1/face-enrollments/edge-sync` + `start_edge.py` startup | Passed | Edge service logged `Synchronized 0 valid employee face templates from backend API (skipped=0)` alongside `1 cameras registered` |

## Remaining Limitations
- The frontend enrollment modal (`client/src/components/enrollment/FaceEnrollmentModal.tsx`) still generates synthetic client-side unit vectors (`generateCalibratedUnitVector`) rather than extracting real RetinaFace + AuraFace embeddings from uploaded portrait images (out of scope for this task). Therefore, true employee recognition against live webcam frames will only occur once genuine AuraFace embeddings are enrolled.
- Periodic sync runs every `60s` (`sync_interval_seconds = 60.0` in `EdgeIngestionService`), so newly enrolled templates propagate to a running edge worker within one sync interval (or immediately on restart / `/internal/sync`).
- Database currently contains 0 active employees (`employees` table is empty at the time of report generation).
