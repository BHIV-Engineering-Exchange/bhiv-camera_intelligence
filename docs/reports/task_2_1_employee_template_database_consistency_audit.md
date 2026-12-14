# Task 2.1 Audit Report: Employee Face-Template Database & Sync Consistency

## Objective
Resolve the discrepancy between the dashboard's earlier state (1 registered/enrolled employee with 1 active face template) and the Task 2 report (0 employees in PostgreSQL and 0 templates synchronized by the Edge AI Engine), without modifying source code, `.env`, database records, or running services.

---

## 1. Service & Database Identity (Sanitized)

| Component | Process / Endpoint | Connected Target (Sanitized) |
| --- | --- | --- |
| **Frontend Dashboard** | Vite dev server (`http://localhost:5173`, PID `14796`) | Calls `http://127.0.0.1:8000` (no `client/.env` override; defaults in `client/src/api/client.ts`) |
| **FastAPI Backend** | Uvicorn (`http://127.0.0.1:8000`, PID `11456`) | `postgresql+psycopg` at `localhost:5433`, database `camera_intelligence` (Docker container `camera_intelligence_pg`, `/health/database` → `connected`) |
| **Edge Ingestion Service** | `start_edge.py` (PID `7752`, Frame Server `http://127.0.0.1:8001`) | `DEFAULT_BACKEND_URL = http://127.0.0.1:8000` → same FastAPI backend and `localhost:5433/camera_intelligence` database |
| **Separate Local PostgreSQL** | Windows service `postgresql-x64-18` (PID `4420`, port `5432`) | **Unused** by backend, frontend, or edge service |

**Backend ↔ Edge ↔ Frontend Alignment:** Confirmed. All three layers read from and write to the **exact same** FastAPI backend (`127.0.0.1:8000`) and PostgreSQL database (`localhost:5433/camera_intelligence`). Both the database and API show the same location (`Local Test Lab`, ID `1`) and webcam (`CAM-WEBCAM-01`, ID `1`, `connection_status = online`).

---

## 2. Live Record & API Counts

| Source | Metric | Count |
| --- | --- | --- |
| **Frontend API (`GET /api/v1/employees`)** | Registered employees (`total`) | `0` |
| **PostgreSQL (`employees`)** | Total / active / enrolled rows | `0` / `0` / `0` |
| **PostgreSQL (`employee_face_embeddings`)** | Total / active primary templates | `0` / `0` |
| **Edge-Sync API (`GET /api/v1/face-enrollments/edge-sync`)** | Returned active templates (`total`, `model_name=auraface_v1_glintr100`) | `0` |
| **Edge Frame Server (`GET /internal/health`)** | Active cameras (`camera_count` / `online_count`) | `1` / `1` |

---

## 3. Exact Root Cause of the Discrepancy

1. **No split-brain or wrong database:** The frontend, backend, and edge service are all connected to `localhost:5433/camera_intelligence`. The previously observed employee (`id=1`, `employee_code='123'`, `full_name='SHIVAM PAL'`, `enrollment_status='enrolled'`) and active face template (`id=1`, `employee_id=1`, `model_name='auraface_v1_glintr100'`) **were stored in this exact same database**.
2. **Unfiltered cleanup in existing test suite (`tests/test_face_enrollment_apis.py`):**
   During Task 2 regression verification, executing `tests/test_face_enrollment_apis.py` ran its `tearDownClass` method (`lines 165–173`):
   ```python
   # 1. Clean up face embeddings
   cls.db.query(EmployeeFaceEmbedding).delete(synchronize_session=False)

   # 2. Clean up employees
   cls.db.query(Employee).delete(synchronize_session=False)
   ```
   Because both `.delete()` calls lack a `.filter(...)` restricting deletion to the test's temporary records (`cls.emp_a.id`, `cls.emp_b.id`), `tearDownClass` deleted **every row** in `employee_face_embeddings` and `employees`—wiping the pre-existing `SHIVAM PAL` employee and template while leaving `locations` (`Local Test Lab`) and `cameras` (`CAM-WEBCAM-01`) intact.

---

## 4. Unresolved Discrepancy
None. The discrepancy between the earlier dashboard state (`1` employee / `1` template) and the current database state (`0` employees / `0` templates) is completely explained, and the database, frontend API, and edge-sync API are currently consistent (`0` across all three).

---

## 5. Final Verdict

**`MISMATCH DETECTED`** *(Historical Data Deleted by Test Teardown — Environment Alignment Verified)*

- **Environment alignment:** Backend, frontend, and Edge AI Engine all point to the same PostgreSQL database (`localhost:5433/camera_intelligence`), and `GET /api/v1/employees`, PostgreSQL, and `GET /api/v1/face-enrollments/edge-sync` consistently report `0` active employees and `0` active templates.
- **Cause of missing employee/template:** Pre-existing employee `1` (`SHIVAM PAL`) and their face template were unintentionally deleted by unfiltered `.delete()` calls in `tests/test_face_enrollment_apis.py::TestFaceEnrollmentAPIs.tearDownClass`.
- **Note for next steps (not implemented here):** Before running genuine end-to-end enrollment/recognition tests, `tests/test_face_enrollment_apis.py` (and any similarly unfiltered test teardowns) should scope `tearDownClass` deletions to test-created IDs only, and the employee will need to be re-enrolled once genuine AuraFace embedding extraction is implemented in the enrollment flow.
