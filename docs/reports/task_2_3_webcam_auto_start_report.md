# Task 2.3 Report: Webcam Auto-Start, Automatic Capture, and Live Feed Recovery

## 1. Root Cause of Black Frame & 16-Hour Stale Timestamp
Read-only investigation of the running services, database, and streaming pipeline established the exact root causes:
1. **Unauthenticated Edge Launch (`camera_count: 0`):** `start_edge.py` was launched without `EDGE_SERVICE_EMAIL` / `EDGE_SERVICE_PASSWORD` (or `EDGE_SERVICE_TOKEN`), causing `BackendConfigClient.fetch_cameras()` to receive `HTTP 401 Not authenticated`. As a result, `EdgeIngestionService` registered `0` cameras on `http://127.0.0.1:8001/internal/health` (`camera_count: 0`, `online_count: 0`) and never created the `RTSPStreamWorker` for `CAM-WEBCAM-01` (ID `1`).
2. **Stale Database Status (`16h ago`):** PostgreSQL retained `CAM-WEBCAM-01` with `connection_status = 'online'` and `last_heartbeat_at = 2026-12-08T11:34:47Z` (16 hours prior) because nothing invalidated stale heartbeats when Edge had 0 synced cameras or shut down.
3. **Frontend Stale/Black Tile Rendering:** `GET /api/v1/cameras/1/snapshot` and `/stream` returned `HTTP 404` (`Camera ID 1 is not registered in Edge Ingestion Service`), while `CameraTile.tsx` still displayed the stale DB `ONLINE` badge and `16h ago` timestamp. Additionally, `BoundedFrameBuffer.close()` permanently closed the buffer on `worker.stop()`, preventing a stopped camera from resuming capture on restart.

---

## 2. Architecture & Changed Files

### AI Engine & Startup Scripts
1. **`ai_engine/stream/frame_buffer.py`**
   - Added `BoundedFrameBuffer.reopen()` so a stopped `RTSPStreamWorker` can restart cleanly and resume pushing frames.
2. **`ai_engine/stream/camera_config.py`**
   - Added `stream_type: str = "rtsp"` to `CameraConfig` (defaulting to `"rtsp"` for full backward compatibility).
3. **`ai_engine/client/config_client.py`**
   - Populated `stream_type=c.get("stream_type", "rtsp")` on `CameraConfig` inside `fetch_cameras()`.
4. **`ai_engine/stream/rtsp_worker.py`**
   - Added `_state_lock` around `start()`/`stop()` to guarantee at most one worker thread per `camera_id`.
   - Called `self.buffer.reopen()` in `start()`, cleared `_latest_frame` in `start()`/`stop()`, and preserved clean `cv2.VideoCapture.release()` on stop and shutdown.
5. **`ai_engine/stream/stream_manager.py`**
   - Guarded `start_camera()` with `if not worker.is_running`, added `reason` support in `stop_camera()`, and added optional `should_start` predicate in `start_all()`.
6. **`ai_engine/stream/webcam_preferences.py`** *(New)*
   - Added thread-safe `WebcamPreferencesStore` persisting `consent_granted` (default `False`) and `auto_start_enabled` (default `False`) to `runs/webcam_preferences.json`.
7. **`ai_engine/service.py`**
   - Wired `WebcamPreferencesStore` and `should_auto_start_camera()` into `EdgeIngestionService` so:
     - RTSP, DVR/NVR, ONVIF, file, and standalone IP cameras always auto-start when active.
     - Active `webcam` cameras register at startup (reporting accurate `offline` heartbeat if awaiting consent) and **auto-start capture immediately at Edge startup** once user consent and auto-start are enabled.
     - Added `get_webcam_status()`, `update_webcam_preferences()`, `start_camera_stream()`, and `stop_camera_stream()` lifecycle methods.
     - Published final `offline` batch heartbeats during `EdgeIngestionService.stop()` shutdown.
8. **`ai_engine/stream/edge_frame_server.py`**
   - Added `/internal/webcam/preferences` (`GET`/`POST`), `/internal/cameras/{camera_id}/start`, and `/internal/cameras/{camera_id}/stop` internal endpoints, plus clearer `503` reasons when a worker is stopped.
9. **`start_edge.py` & `run.ps1`**
   - Added startup auth warning in `start_edge.py` if `EDGE_SERVICE_*` env vars are missing, and added `.\run.ps1 edge` in `run.ps1` passing edge authentication automatically.

### Backend API
10. **`server/app/schemas/camera.py`**
    - Added `WebcamPreferencesUpdate`, `WebcamRuntimeStatus`, `WebcamPreferencesResponse`, `CameraStartRequest`, and `CameraControlResponse`.
11. **`server/app/services/edge_bridge_service.py`**
    - Added `get_webcam_preferences()`, `update_webcam_preferences()` (with local `runs/webcam_preferences.json` fallback if Edge is offline), `start_camera()`, and `stop_camera()`.
12. **`server/app/api/v1/endpoints/cameras.py`**
    - Added authenticated endpoints:
      - `GET /api/v1/cameras/webcam-preferences` (`require_viewer`)
      - `POST /api/v1/cameras/webcam-preferences` (`require_operator`)
      - `POST /api/v1/cameras/{camera_id}/start` (`require_operator` + location RBAC)
      - `POST /api/v1/cameras/{camera_id}/stop` (`require_operator` + location RBAC; records immediate `offline` heartbeat)

### Frontend Live Dashboard
13. **`client/src/types/api.ts` & `client/src/services/cameraService.ts`**
    - Added webcam preference and start/stop control API types and client methods.
14. **`client/src/hooks/useMjpegStream.ts`**
    - Derived disabled/stopped stream outputs cleanly so stale frames are never rendered when disabled/stopped, and added a `5000ms` frame-staleness monitor clearing stale frames with a clear error.
15. **`client/src/components/live/CameraTile.tsx`**
    - Added stale-heartbeat detection (`> 45s` → displays `STALE`/`OFFLINE` instead of `ONLINE`), continuous 1-second live frame age updates (`Live frame: 0s ago`), persistent **`LIVE • RECORDING`** HUD badge, immediate header **`Stop`** / **`Start`** buttons, and informative waiting/consent/offline overlays (eliminating silent black frames).
16. **`client/src/pages/LiveMonitoring.tsx`**
    - Added explicit **Webcam Capture Consent Required** banner (`Allow & Enable Auto-Start` / `Allow This Session Only`), persistent **`WEBCAM LIVE / RECORDING`** status bar, immediate **`Stop Camera`** / **`Start Webcam`** button, **`Disable Auto-Start` / `Enable Auto-Start`** toggle, **`Revoke Consent`** button, and `5s` camera polling. No `getUserMedia` is used; all capture flows through the Edge AI pipeline.

### Tests Added
17. **`tests/test_webcam_auto_start.py`** *(New)*
    - Verifies consent gating vs. RTSP auto-start, auto-start persistence across Edge restarts, duplicate-worker prevention, immediate `Stop Camera` `VideoCapture.release()`, buffer reopening on restart, disabling auto-start, and EdgeFrameServer snapshot delivery/503 when stopped.

---

## 3. Consent & Startup Behavior
- **Initial State (No Consent):** When `runs/webcam_preferences.json` does not exist or `consent_granted` is `false`, `EdgeIngestionService` registers `CAM-WEBCAM-01` as `STOPPED` (`offline`) without opening `cv2.VideoCapture`. The Live Monitoring page displays an explicit consent prompt.
- **Consent + Auto-Start Enabled:** Clicking **Allow & Enable Auto-Start** persists `consent_granted: true, auto_start_enabled: true` and immediately starts capture. On every subsequent launch (`.\run.ps1 start` or `.\run.ps1 edge`), `EdgeIngestionService` automatically starts `CAM-WEBCAM-01` capture without any dashboard click.
- **Immediate Controls:** Users can click **Stop Camera** (immediately releasing `cv2.VideoCapture`), **Disable Auto-Start** (stopping automatic startup on future launches), or **Revoke Consent** (withdrawing permission and stopping active webcam capture).

---

## 4. Verification & Test Results

### Automated Suites
| Suite / Check | Command | Result |
| --- | --- | --- |
| Frontend Lint (`oxlint`) | `npm run lint` (in `client/`) | **Passed (0 warnings, 0 errors)** |
| Frontend Build (`tsc -b && vite build`) | `npm run build` (in `client/`) | **Passed (built in 3.62s)** |
| Webcam Auto-Start & Controls | `.\ai_engine\.venv\Scripts\python.exe tests\test_webcam_auto_start.py -v` | **Passed: 3 / 3** (`2.478s`) |
| Edge Service & Dispatcher | `.\ai_engine\.venv\Scripts\python.exe tests\test_edge_service_dispatcher.py -v` | **Passed: 13 / 13** (`6.874s`) |
| Stream Manager & Pipeline | `.\ai_engine\.venv\Scripts\python.exe tests\test_stream_manager_pipeline.py -v` | **Passed: 14 / 14** (`12.568s`) |
| DVR / NVR / RTSP / IP Integration | `.\ai_engine\.venv\Scripts\python.exe tests\test_dvr_stream_integration.py -v` | **Passed: 25 / 25** (`1.558s`) |

### Live Hardware Webcam Verification (`CAM-WEBCAM-01`, device index `0`)
1. **Auto-Start on `.\run.ps1 edge` launch (with persisted consent):**
   - Edge health reported `CAM-WEBCAM-01`: `status: online`, `is_capturing: true`, `fps_captured: 30.43`, `last_frame_age_seconds: 0.03`.
2. **Fresh Frame & Stream Delivery via FastAPI (`127.0.0.1:8000`):**
   - `GET /api/v1/cameras/1/snapshot` → `HTTP 200`, `42,387` bytes JPEG, `X-Frame-Age-Ms: 66.0`, `X-Camera-Status: online`.
   - `GET /api/v1/cameras/1/stream?max_frames=3&fps=10` → `HTTP 200`, `111,179` bytes multipart MJPEG.
   - `GET /api/v1/cameras/1` → `connection_status: online`, live `last_heartbeat_at` updated (`2026-12-09T04:25:49.498171Z`).
   - `GET /api/v1/events?camera_id=1&size=3` → fresh `unknown_person` AI detection event recorded (`2026-12-09T04:25:49.926034Z`).
3. **Stop / Restart / Consent Revoke & Re-grant:**
   - `POST /api/v1/cameras/1/stop` → `status: stopped`, `/snapshot` returned `HTTP 503`, DB updated to `offline`.
   - `POST /api/v1/cameras/1/start` → `status: started`, `/snapshot` resumed at `HTTP 200` (`42,398` bytes, `X-Frame-Age-Ms: 20.4`).
   - `POST /api/v1/cameras/webcam-preferences` (`consent_granted: false`) → `capturing: False, status: stopped`; re-granting (`consent_granted: true, auto_start_enabled: true`) → resumed `HTTP 200` (`42,492` bytes, `X-Frame-Age-Ms: 12.3`).

---

## 5. Remaining Limitations
- Launching `python start_edge.py` directly without setting `EDGE_SERVICE_EMAIL` / `EDGE_SERVICE_PASSWORD` (or `EDGE_SERVICE_TOKEN`) still fails backend auth (it now logs an explicit warning pointing to `.\run.ps1 edge` / `.\run.ps1 start`).
- CPU-only inference (`device=cpu`) is used on this machine because CUDA/`nvidia-smi` is unavailable, so sampled AI inference runs slower than the ~30 FPS camera capture rate.
- Real employee identity recognition (beyond `unknown_person` detections) awaits Task 2.3/2.4 genuine face-image embedding extraction in the UI enrollment flow.
