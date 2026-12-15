# Task 3.2: Database Identity & Production Data Integrity Audit (Post-Recovery)

**Date:** December 14, 2026  
**Execution Mode:** Strict Read-Only Audit (zero migrations executed, zero records modified/deleted, zero `.env` edits, zero service restarts)  
**Deliverable:** `docs/reports/task_3_2_database_integrity_after_recovery.md`

---

## 1. Executive Summary

| Audit Check | Result | Finding Summary |
| :--- | :---: | :--- |
| **1. Active PostgreSQL Identity** | **PASS** | `localhost` (`::1/128`), port `5432`, database `camera_intelligence` (`PostgreSQL 18.6`). |
| **2. Alembic Current vs. Head** | **PASS** | Both `alembic current` and `alembic heads` match at `34469f4e817c (head)`. |
| **3. Alembic Schema Drift (`alembic check`)** | **PASS** | `No new upgrade operations detected.` (exit code `0`). |
| **4. Production / Domain Data Counts** | **WARNING** | All 6 audited domain tables (`employees`, `employee_face_embeddings`, `locations`, `cameras`, `dvr_devices`, `detection_events`) contain **`0` rows**. |
| **5. `CAM-WEBCAM-01` & Location Check** | **FAIL / ABSENT** | Camera `CAM-WEBCAM-01` does **not** exist in `cameras` (`0` cameras, `0` locations). |
| **6. `super_admin` Account Verification** | **PASS** | `id=1`, `admin@cameraintelligence.com` (`system_role='super_admin'`, `is_active=True`). |
| **7. Backend & Edge Config Alignment** | **PASS** | Backend (`server/`) writes to `localhost:5432/camera_intelligence`; Edge (`ai_engine/`) routes through Backend HTTP API (`http://127.0.0.1:8000`) and serves frames on `127.0.0.1:8001`. |
| **8. Port `5433` Database Comparison** | **UNVERIFIABLE / OFFLINE** | Nothing listens on `localhost:5433` (`TcpTestSucceeded=False`); no local PostgreSQL or Docker instance exists on `5433` on this machine. |
| **9. `requirements.txt` `httpx` Pinning** | **FAIL / UNPINNED** | `httpx` is listed in `server/requirements.txt` (line 11) **without a pinned version** (`0.29.0` installed in `server/.venv`). |
| **10. Secrets Redaction** | **PASS** | Zero database passwords, JWT secrets/tokens, or password hashes included in this report. |

---

## 2. Active PostgreSQL Identity & Host Services

Inspected via read-only SQLAlchemy session (`server/.venv`), Windows Service Manager, `netstat -ano`, and `C:\Program Files\PostgreSQL\18\data\postgresql.conf`:

- **SQLAlchemy URL Components (redacted):**
  - **Driver:** `postgresql+psycopg` (`psycopg 3.3.9`)
  - **Configured Host:** `localhost`
  - **Configured Port:** `5432`
  - **Configured Database:** `camera_intelligence`
- **Live PostgreSQL Server Introspection:**
  - `current_database()`: `camera_intelligence`
  - `inet_server_addr()`: `::1/128`
  - `inet_server_port()`: `5432`
  - `version()`: `PostgreSQL 18.6 on x86_64-windows, compiled by msvc-19.44.35229, 64-bit`
  - **Available Databases on Cluster:** `camera_intelligence`, `postgres`, `template0`, `template1`
- **Windows Host Verification:**
  - **Service:** `postgresql-x64-18` (`Running`)
  - **Data Directory:** `C:/Program Files/PostgreSQL/18/data` (`postgresql.conf` line 64: `port = 5432`)
  - **Listening Sockets:** `0.0.0.0:5432` and `[::]:5432` (PID `6088`)

---

## 3. Alembic Revision & Schema Parity

Executed with `server\.venv\Scripts\alembic.exe -c server/alembic.ini`:

- **`alembic current`:** `34469f4e817c (head)`
- **`alembic heads`:** `34469f4e817c (head)`
- **`alembic check`:** Exited with code `0` — `No new upgrade operations detected.`

All 3 migration revisions (`573e887c33ec` -> `0154343f75f2` -> `34469f4e817c`) are applied, and SQLAlchemy ORM metadata has zero schema drift against the PostgreSQL database on port `5432`.

---

## 4. Existing Data Counts & Entity Verification

### 4.1 Requested Table Counts (`localhost:5432/camera_intelligence`)

| Table | Row Count | Status |
| :--- | :---: | :--- |
| `employees` | **0** | Empty |
| `employee_face_embeddings` | **0** | Empty |
| `locations` | **0** | Empty |
| `cameras` | **0** | Empty |
| `dvr_devices` | **0** | Empty |
| `detection_events` | **0** | Empty |

*(Additional tables inspected for context: `users` = `1`, `departments` = `0`, `roles` = `0`, `workstation_zones` = `0`, `location_schedules` = `0`, `presence_sessions` = `0`, `guest_visits` = `0`, `alerts` = `0`.)*

### 4.2 `CAM-WEBCAM-01` Verification

- **Result:** **Does NOT exist.**
- Querying `Camera` for `camera_code == 'CAM-WEBCAM-01'` returned `None` (`cameras` table has `0` rows, and `locations` table has `0` rows).

### 4.3 `super_admin` Account Verification

- **Result:** **Exists and Active.**
- Querying `User` where `system_role == 'super_admin'`:
  - **ID:** `1`
  - **Email:** `admin@cameraintelligence.com`
  - **Full Name:** `Camera Intelligence Administrator`
  - **System Role:** `super_admin`
  - **Active (`is_active`):** `True`

---

## 5. Backend & Edge Configuration Alignment

- **Environment Files Discovered:**
  - `server/.env` (contains `DATABASE_URL` targeting `localhost:5432/camera_intelligence` using `postgresql+psycopg`).
  - `client/.env.example` (no `.env` present in `ai_engine/` or repo root).
  - Process environment variables `BACKEND_API_URL`, `EDGE_FRAME_SERVER_URL`, and `DATABASE_URL` are unset in the current shell.
- **Backend Configuration (`server/app/core/config.py`):**
  - Reads `DATABASE_URL` from `server/.env` (`localhost:5432/camera_intelligence`).
  - `EDGE_FRAME_SERVER_URL` defaults to `http://127.0.0.1:8001`.
- **Edge AI Engine Configuration (`ai_engine/config.py`, `ai_engine/service.py`, `ai_engine/client/`):**
  - The Edge engine does **not** hold a direct PostgreSQL connection string; it accesses persistence exclusively via the FastAPI Backend REST API.
  - `DEFAULT_BACKEND_URL` in `ai_engine/config.py` defaults to `http://127.0.0.1:8000` (`API_EVENTS_ENDPOINT` = `http://127.0.0.1:8000/api/v1/events`).
  - `EdgeFrameServer` in `ai_engine/service.py` defaults to `127.0.0.1:8001`, matching backend `EDGE_FRAME_SERVER_URL`.
  - Offline queueing (`PersistentTelemetryDispatcher` in `ai_engine/client/persistent_dispatcher.py`) targets local SQLite `runs/telemetry_queue.db` (no `telemetry_queue.db` file currently exists in `runs/`).
- **Conclusion:** Both backend and Edge point cleanly to the same intended database pipeline (`ai_engine` -> FastAPI `:8000` -> PostgreSQL `localhost:5432/camera_intelligence`), assuming the backend runs on `127.0.0.1:8000`.

---

## 6. Previous Port `5433` Database Comparison

- **Port `5433` Reachability:** `Test-NetConnection -ComputerName localhost -Port 5433` failed (`TcpTestSucceeded: False` on both `::1` and `127.0.0.1`), and `netstat -ano` shows no process listening on port `5433`.
- **Host Installation / Docker Check:**
  - Only one PostgreSQL installation exists on this machine (`C:\Program Files\PostgreSQL\18`), running a single Windows service (`postgresql-x64-18`) configured on port `5432`.
  - `docker ps -a` and `docker images` report zero containers and zero images.
  - No `.dump`, `.sql`, or SQLite `.db` backup files were found in the repository workspace.
- **Historical Context Found in Repo Docs:**
  - `docs/reports/task_2_1_dvr_database_final_verification.md` (dated Nov 20, 2026) documents that earlier development/verification on another machine (`user10`) targeted a local Windows `postgresql-x64-18` instance on port `5433`.
- **Conclusion:** Because no database instance is running or accessible on port `5433` on this machine, **direct record comparison against port `5433` cannot be performed locally**. However, since `localhost:5432/camera_intelligence` contains **`0` records** across all business/operational tables (only `users.id = 1`), any locations, cameras (`CAM-WEBCAM-01`), employees, face embeddings, DVR devices, or events that existed in a prior `5433` database are **absent** from the active `5432` database.

---

## 7. `server/requirements.txt` & `httpx` Pinning Verification

Inspected `server/requirements.txt` (12 lines):

```text
fastapi
uvicorn[standard]
sqlalchemy
psycopg[binary]
alembic
pydantic-settings
python-multipart
pwdlib[argon2]
python-jose[cryptography]
email-validator
httpx
```

- **Finding:** `httpx` is present on line 11 of `server/requirements.txt`, **but it is NOT pinned** (no `==` version constraint). All other 10 dependencies in `server/requirements.txt` are likewise unpinned.
- **Installed Version in `server/.venv`:** `httpx==0.29.0` (verified via `pip show httpx`).
- **Actionable Recommendation (Not Executed in Read-Only Audit):** Pin `httpx==0.29.0` (and consider generating/pinning exact versions across `server/requirements.txt`) once changes are permitted.
