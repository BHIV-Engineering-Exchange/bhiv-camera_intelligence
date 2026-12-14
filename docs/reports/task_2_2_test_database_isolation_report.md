# Task 2.2 Report: Test Database Isolation and Safe Cleanup

## Summary
Eliminated destructive, unfiltered `DELETE` operations from the face-enrollment, employee/management, zone/schedule, and event test suites, and isolated them onto a dedicated PostgreSQL test database (`camera_intelligence_test`) with a fail-fast guard preventing any connection to the development database (`camera_intelligence`).

---

## Root Cause Audit
1. **`tests/test_face_enrollment_apis.py`:** `tearDownClass` ran unfiltered `cls.db.query(EmployeeFaceEmbedding).delete(synchronize_session=False)` and `cls.db.query(Employee).delete(synchronize_session=False)` directly against `SessionLocal()` (the development database), deleting all rows in both tables regardless of ownership.
2. **Sibling employee/management test suites inspected:**
   - `tests/test_management_apis.py` had unfiltered `employee_roles`, `Employee`, `Department`, `user_locations`, `Role`, and `Location` `.delete()` calls in `setUpClass` and `tearDownClass` against `SessionLocal()`.
   - `tests/test_zone_and_schedule_apis.py` had unfiltered `WorkstationZone`, `LocationSchedule`, `Employee`, and `Camera` `.delete()` calls in `tearDownClass` against `SessionLocal()`.
   - `tests/test_event_apis.py` had unfiltered `Alert`, `DetectionEvent`, `PresenceSession`, `GuestVisit`, `WorkstationZone`, `Employee`, `Camera`, and `Department` `.delete()` calls in `tearDownClass` against `SessionLocal()`.
   - `tests/test_edge_template_sync_backend.py` already filtered its deletes, but ran against `SessionLocal()` (the development database).
   - *(Note: Non-employee suites `test_alert_apis.py`, `test_camera_apis.py`, and `test_live_monitoring_integration.py` also still use `SessionLocal()` with unfiltered deletes on non-employee tables; they were noted during audit and left outside this task's employee/face-enrollment scope.)*

---

## Database Isolation Strategy
Created `tests/isolated_test_db.py`:
- **Dedicated Test Database:** Derives `TEST_DB_URL` from `TEST_DATABASE_URL` (or replaces the development database name `<db>` with `<db>_test`, i.e., `camera_intelligence_test`) and raises `RuntimeError` at import/session time if `TEST_DB_NAME == DEV_DB_NAME`.
- **Automatic Schema Provisioning:** Creates `camera_intelligence_test` if missing and applies `Base.metadata.create_all(bind=test_engine)` across all SQLAlchemy models (preserving PostgreSQL `ARRAY(Float)`, check constraints, and partial unique index `uq_active_employee_template`).
- **Fail-Fast Session Guard (`assert_isolated_session`):** Verifies every test session is bound strictly to `camera_intelligence_test` and rejects any session bound to `camera_intelligence`.
- **FastAPI `TestClient` Isolation (`override_app_db` / `restore_app_db`):** Overrides `app.database.session.get_db` during `TestClient(app)` runs so HTTP endpoint calls cannot reach the development database.
- **Scoped Cleanup Helper (`cleanup_test_face_enrollment_records`):** Verifies `assert_isolated_session(db)` first and deletes **only** rows matching explicit `employee_ids`, `user_ids`, and `location_ids`.

---

## Files Changed / Added
1. **`tests/isolated_test_db.py`** *(New)*
   - Isolated PostgreSQL test database harness, `assert_isolated_session` guard, `override_app_db` helper, and `cleanup_test_face_enrollment_records`.
2. **`tests/test_face_enrollment_apis.py`**
   - Switched from development `SessionLocal` to `get_isolated_test_session()` + `ensure_test_super_admin()`.
   - Replaced unfiltered `EmployeeFaceEmbedding.delete()` and `Employee.delete()` in `tearDownClass` with `cleanup_test_face_enrollment_records(...)` scoped strictly to `[cls.emp_a.id, cls.emp_b.id]`, `test_user_ids`, and `[cls.loc_a.id, cls.loc_b.id]`.
   - Added `TestFaceEnrollmentIsolationAndSafeCleanup` with two protective tests:
     - `test_01_isolated_session_blocks_development_database`: confirms `TEST_DB_NAME != DEV_DB_NAME` and verifies `assert_isolated_session()` raises `RuntimeError` on a development `SessionLocal` session.
     - `test_02_protective_cleanup_preserves_unrelated_records`: seeds an unrelated sentinel location, employee, and active 512D embedding, runs `cleanup_test_face_enrollment_records()` on separate test-owned IDs, and verifies the unrelated sentinel employee and embedding remain intact.
3. **`tests/test_edge_template_sync_backend.py`**
   - Isolated to `camera_intelligence_test` via `get_isolated_test_session()` and `override_app_db(app)` / `restore_app_db(app)`, and switched `tearDownClass` to `cleanup_test_face_enrollment_records()`.
4. **`tests/test_management_apis.py`**
   - Isolated to `camera_intelligence_test` and replaced unfiltered `setUpClass` / `tearDownClass` deletes with ID-scoped deletions (`created_employee_ids`, `created_department_ids`, `created_role_ids`, `created_location_ids`, `test_user_ids`, and exact `@test.internal` test emails).
5. **`tests/test_zone_and_schedule_apis.py`**
   - Isolated to `camera_intelligence_test` and replaced unfiltered `tearDownClass` deletes with ID-scoped deletions (`location_id.in_(test_loc_ids)`, `Employee.id.in_(test_emp_ids)`, `Camera.id.in_(test_cam_ids)`).
6. **`tests/test_event_apis.py`**
   - Isolated to `camera_intelligence_test` and replaced unfiltered `tearDownClass` deletes with ID-scoped deletions (`location_id.in_(test_loc_ids)`, `Employee.id.in_(test_emp_ids)`, `Camera.id.in_(test_cam_ids)`, `Department.id.in_(test_dept_ids)`).

---

## Test Commands & Exact Results

| Suite | Command | Result |
| --- | --- | --- |
| Face Enrollment APIs + Protective Isolation Tests | `.\server\.venv\Scripts\python.exe tests\test_face_enrollment_apis.py -v` | **Passed: 16 / 16** (`1.880s`) |
| Backend Edge Template Sync | `.\server\.venv\Scripts\python.exe tests\test_edge_template_sync_backend.py -v` | **Passed: 5 / 5** (`1.702s`) |
| Management APIs (Locations, Depts, Roles, Employees) | `.\server\.venv\Scripts\python.exe tests\test_management_apis.py -v` | **Passed: 24 / 24** (`2.049s`) |
| Workstation Zone & Schedule APIs | `.\server\.venv\Scripts\python.exe tests\test_zone_and_schedule_apis.py -v` | **Passed: 21 / 21** (`1.688s`) |
| Detection Event & Telemetry APIs | `.\server\.venv\Scripts\python.exe tests\test_event_apis.py -v` | **Passed: 17 / 17** (`1.495s`) |
| **Total** | — | **83 / 83 Passed (100%)** |

---

## Database Verification After Test Runs
- **Development Database (`camera_intelligence` on `localhost:5433`):** Untouched (`locations`: `1` row `Local Test Lab`; `cameras`: `1` row `CAM-WEBCAM-01` `online`; `employees`: `0` rows; `employee_face_embeddings`: `0` rows). No production/development records were created, altered, or deleted.
- **Isolated Test Database (`camera_intelligence_test` on `localhost:5433`):** Clean after teardown (`locations`: `0` rows; `employees`: `0` rows; `employee_face_embeddings`: `0` rows).

