# Camera Intelligence — New Joiner Engineering Handbook 📘🚀

> **The definitive onboarding, architectural, and operational reference manual for engineers joining the Camera Intelligence team.**

Welcome to the **Camera Intelligence** engineering team! This handbook is designed to give you a deep, end-to-end understanding of the entire codebase, architecture, design decisions, mathematical models, database schemas, and daily developer workflows. By the end of this guide, you will be equipped to run the full stack, understand every module, navigate the code with confidence, and start contributing.

---

## 📑 Table of Contents

1. [Project Mission & Business Context](#1-project-mission--business-context)
2. [Mental Model: The Life of a CCTV Video Frame](#2-mental-model-the-life-of-a-cctv-video-frame)
3. [Architecture Deep Dive: Edge AI Engine (`ai_engine/`)](#3-architecture-deep-dive-edge-ai-engine-ai_engine)
   - [Stream Ingestion & Worker Isolation](#stream-ingestion--worker-isolation)
   - [Person Detection & Multi-Object Tracking](#person-detection--multi-object-tracking)
   - [Face Biometrics Pipeline & Mathematical Foundation](#face-biometrics-pipeline--mathematical-foundation)
   - [Workstation Zone Analytics & Ray-Casting Algorithm](#workstation-zone-analytics--ray-casting-algorithm)
   - [Inactivity & Idle State Detection](#inactivity--idle-state-detection)
   - [Edge Reliability: The Persistent SQLite Dispatcher](#edge-reliability-the-persistent-sqlite-dispatcher)
   - [Edge Frame Server (Zero-Copy MJPEG Live Bridge)](#edge-frame-server-zero-copy-mjpeg-live-bridge)
4. [Architecture Deep Dive: Core Backend Server (`server/`)](#4-architecture-deep-dive-core-backend-server-server)
   - [Database Architecture & Entity-Relationship Model](#database-architecture--entity-relationship-model)
   - [DVR / NVR Multi-Channel Subsystem](#dvr--nvr-multi-channel-subsystem)
   - [Security, Authentication & Location-Scoped RBAC](#security-authentication--location-scoped-rbac)
   - [RESTful API Endpoints Catalogue](#restful-api-endpoints-catalogue)
   - [Database Migrations with Alembic](#database-migrations-with-alembic)
5. [Architecture Deep Dive: Web Client (`client/`)](#5-architecture-deep-dive-web-client-client)
   - [Tech Stack & Directory Structure](#tech-stack--directory-structure)
   - [State Management & Data Invalidation](#state-management--data-invalidation)
   - [Live Monitoring Command Center Matrix](#live-monitoring-command-center-matrix)
   - [Interactive Polygon Zone Calibration Canvas](#interactive-polygon-zone-calibration-canvas)
   - [Biometric Face Enrollment Workflow](#biometric-face-enrollment-workflow)
6. [Day 1 Setup: Getting Your Environment Running](#6-day-1-setup-getting-your-environment-running)
   - [Prerequisites](#prerequisites)
   - [Dual Virtual Environment Architecture](#dual-virtual-environment-architecture)
   - [Database Configuration & Migrations](#database-configuration--migrations)
   - [Running the Services via `run.ps1`](#running-the-services-via-runps1)
   - [Default Credentials & Seed Data](#default-credentials--seed-data)
7. [Testing & Quality Verification](#7-testing--quality-verification)
8. [Engineering Conventions & Contribution Rules](#8-engineering-conventions--contribution-rules)
9. [Troubleshooting & Common Gotchas](#9-troubleshooting--common-gotchas)
10. [Quick Reference Glossary & File Map](#10-quick-reference-glossary--file-map)

---

## 1. Project Mission & Business Context

In enterprise environments (headquarters, manufacturing plants, logistics warehouses, retail branches, and secure research facilities), hundreds of CCTV cameras continuously capture footage. In typical deployments, this video is merely stored on hard disk drives in Network Video Recorders (NVRs) or Digital Video Recorders (DVRs). Security guards can only monitor a fraction of feeds simultaneously, and incidents are typically reviewed *post-facto*.

**Camera Intelligence** converts passive CCTV networks into an active, automated intelligence mesh:

1. **Frictionless Biometric Attendance**: Detects and verifies employees walking through access gates using high-accuracy facial embeddings, eliminating the need for manual badge swiping, queues, or physical contact.
2. **Workstation Presence & Utilization**: Tracks whether employees are present at their assigned workstation zones, measuring desk occupancy without wearable sensors or intrusive monitoring software.
3. **Inactivity & Abandonment Alerts**: Automatically identifies prolonged workstation absence or sedentary inactivity during scheduled shift hours.
4. **Perimeter Security & Unknown Intruder Alerts**: Instantly flags unidentified persons in restricted or sensitive facility zones.
5. **Universal DVR/NVR Compatibility**: Interfaces directly with physical DVRs (Dahua, Hikvision, CP Plus, Uniview) across dozens of channels without requiring expensive hardware replacements.
6. **Edge Computing with Cloud Reliability**: Runs computer vision pipelines locally on edge nodes near the cameras while syncing telemetry to a central management server. Even if the edge machine loses internet connectivity, local SQLite queues prevent a single event or session from being lost.

### User Personas & Permissions
The system enforces strict Multi-Tenant Role-Based Access Control (RBAC):
- **Super Admin (`super_admin`)**: Global authority. Manages system configuration, all facilities/locations, camera fleets, DVRs, user accounts, and system-wide security settings.
- **Location Admin (`location_admin`)**: Manages physical locations assigned to them. Configures local departments, employees, cameras, workstation zones, and shift schedules.
- **Operator (`operator`)**: Security personnel who monitor live camera feeds, review real-time alerts, acknowledge security incidents, and inspect occupancy logs.
- **Viewer (`viewer`)**: Read-only auditors, HR managers, or supervisors who inspect attendance records, presence analytics, and historical logs without edit permissions.

---

## 2. Mental Model: The Life of a CCTV Video Frame

To understand Camera Intelligence, you must visualize what happens to a single video frame as it travels through the system.

```mermaid
sequenceDiagram
    autonumber
    participant Cam as CCTV Camera / DVR
    participant Worker as RTSP Worker Thread
    participant Buffer as Frame Ring Buffer
    participant AI as Pipeline Worker (YOLO + Face)
    participant Zone as Occupancy State Machine
    participant Spooler as SQLite Spooler (runs/telemetry_queue.db)
    participant Bridge as Edge Frame Server (:8001)
    participant Backend as FastAPI Server (:8000)
    participant DB as PostgreSQL Database
    participant Client as React Dashboard (:5173)

    Cam->>Worker: Transmits H.264/H.265 RTSP Stream
    Worker->>Worker: Decodes via OpenCV/FFmpeg
    Worker->>Buffer: Pushes latest RGB Frame (Drops stale frames)
    
    par Ingestion to Live Bridge
        Buffer->>Bridge: Zero-copy frame reference
        Bridge-->>Client: Streams MJPEG to Live Tile
    and Ingestion to AI Pipeline
        Buffer->>AI: Pulls frame for AI inference
        AI->>AI: 1. YOLO11s detects Person bounding box
        AI->>AI: 2. ByteTrack assigns persistent Tracker ID
        AI->>AI: 3. RetinaFace detects Face & 5 Landmarks
        AI->>AI: 4. Affine warp to 112x112 ArcFace format
        AI->>AI: 5. AuraFace generates 512D L2-normalized embedding
        AI->>AI: 6. Cosine search matches Employee template (S >= 0.60)
        
        AI->>Zone: Passes ground center point (x, y_bottom) & Employee ID
        Zone->>Zone: 7. Ray-Casting PIP test against Workstation Polygons
        Zone->>Zone: 8. Evaluates Debounce State (Arrival 2s / Departure 5s)
        
        alt State Changed (e.g. Workstation Occupied)
            Zone->>Spooler: Enqueues Presence Session Start Event
            Spooler->>Backend: HTTP POST /api/v1/events (with retry)
            Backend->>DB: Commits record to PostgreSQL
            Backend-->>Client: Live Event Feed updates in UI
        end
    end
```

### The Key Phases in Detail:
1. **Decoupled Capture & Processing**: Video frame capture and AI inference run in **separate threads**. If YOLO11s takes $40\text{ms}$ on a frame, the capture thread continues buffering without stalling the RTSP socket or causing buffer overflows in the network stack.
2. **Normalized Coordinate Space**: All bounding boxes and polygon zone vertices are normalized to $[0.0, 1.0]$. This decouples the AI engine from camera resolution (e.g. 720p, 1080p, 4K) and display size on the client dashboard.
3. **Ground Center Anchor**: When testing whether a person is in a workstation zone, we do **not** use the center of their bounding box (which floats in mid-air). Instead, we use the **ground center point**:
   $$x_{\text{ground}} = \frac{x_{\min} + x_{\max}}{2}, \quad y_{\text{ground}} = y_{\max}$$
   This accurately represents where the person's feet or chair base touches the floor.

---

## 3. Architecture Deep Dive: Edge AI Engine (`ai_engine/`)

The Edge AI Engine resides in `ai_engine/` and runs on the physical machine or edge server directly attached to the local surveillance network.

### Stream Ingestion & Worker Isolation
- **File**: `ai_engine/stream/rtsp_worker.py`
- **Class**: `RTSPStreamWorker`
- Each camera or DVR channel is assigned its own dedicated daemon worker thread.
- **Connection Resilience**: Automatically handles stream drops, packet loss, and RTSP socket timeouts with an exponential backoff reconnect loop ($2\text{s}, 4\text{s}, \dots, 30\text{s}$).
- **Frame Rate Regulation**: Configured by default to sample frames at $5.0\text{ FPS}$ (`DEFAULT_SAMPLING_FPS`), preserving GPU/CPU headroom while maintaining continuous multi-object tracking.
- **Thread-safe Ring Buffer**: `ai_engine/stream/frame_buffer.py` uses a bounded FIFO queue (`DEFAULT_FRAME_QUEUE_SIZE = 15`). Stale frames are automatically discarded when the queue is full so inference always operates on real-time frames.

---

### Person Detection & Multi-Object Tracking
- **Files**: `ai_engine/pipeline/detector.py`, `ai_engine/pipeline/tracker.py`
- **Detector**: `PersonDetector` uses **Ultralytics YOLO11s** (`ai_engine/models/detection/yolo11s.pt`).
  - Input: $640 \times 640$ RGB image tensor.
  - Confidence Threshold: $0.45$ (`PERSON_CONFIDENCE_THRESHOLD`).
  - Class Filter: Strictly COCO Class 0 (`Person`), completely ignoring non-human objects.
  - Device: Auto-selects CUDA (`cuda:0`) if an NVIDIA GPU is available; falls back gracefully to CPU.
- **Tracker**: `PersonTracker` implements **ByteTrack**.
  - Associates detection bounding boxes across consecutive frames using Kalman filter motion predictions and Intersection-over-Union (IoU) distance matrices.
  - Maintains a persistent `tracker_id` for every person, allowing continuous state tracking even through brief occlusions.

---

### Face Biometrics Pipeline & Mathematical Foundation
- **File**: `ai_engine/pipeline/face_pipeline.py`
- **Class**: `FaceProcessingPipeline`

Biometric identification operates in 5 deterministic stages:

#### Stage 1: Face Detection
The person bounding box crop is passed to **RetinaFace ResNet-34** (`ai_engine/models/face/retinaface_r34.pth`).
- Confidence Threshold: $0.60$ (`FACE_CONFIDENCE_THRESHOLD`).
- NMS Threshold: $0.40$ (`FACE_NMS_THRESHOLD`).
- Minimum Size: Discards any face smaller than $24 \times 24$ pixels (`FACE_MIN_SIZE_PIXELS`).
- Outputs: Face bounding box and 5 facial landmark coordinates:
  - Left Eye: $(x_1, y_1)$
  - Right Eye: $(x_2, y_2)$
  - Nose Tip: $(x_3, y_3)$
  - Left Mouth Corner: $(x_4, y_4)$
  - Right Mouth Corner: $(x_5, y_5)$

#### Stage 2: Quality Filtering
Before running expensive neural embeddings, the face crop is validated:
- **Blur Detection**: Calculates the variance of the Laplacian filter:
  $$\text{Var}(\nabla^2 I) < \tau_{\text{blur}} \implies \text{Blurry, reject}$$
- **Size & Aspect**: Checks bounding box aspect ratio and minimum resolution.

#### Stage 3: 5-Point Landmark Affine Transformation
Standard ArcFace models require canonically aligned faces where eyes and mouth are in fixed standard positions.
- Canonical ArcFace Coordinates ($112 \times 112$ pixels):
  - Left Eye: $[38.2946, 51.6963]$
  - Right Eye: $[73.5318, 51.5014]$
  - Nose Tip: $[56.0252, 71.7366]$
  - Left Mouth Corner: $[41.5493, 92.3655]$
  - Right Mouth Corner: $[70.7299, 92.2041]$
- A 2D similarity affine transformation matrix $M$ is estimated using least squares:
  $$M = \arg\min_M \sum_{k=1}^5 \| M \cdot \mathbf{p}_k - \mathbf{q}_k \|^2$$
- OpenCV's `cv2.warpAffine` transforms the face crop into an aligned $112 \times 112$ RGB tensor.

#### Stage 4: Feature Extraction via AuraFace GlintR100
- Engine: **ONNX Runtime** running `ai_engine/models/face/auraface_v1_glintr100.onnx`.
- Input: Aligned $112 \times 112 \times 3$ image, normalized to $[-1.0, 1.0]$ via:
  $$I_{\text{norm}} = \frac{I - 127.5}{128.0}$$
- Output: 512-dimensional raw embedding vector $\mathbf{v} \in \mathbb{R}^{512}$.
- Normalization: The vector is $L_2$-normalized:
  $$\hat{\mathbf{v}} = \frac{\mathbf{v}}{\| \mathbf{v} \|_2}, \quad \|\hat{\mathbf{v}}\|_2 = 1.0$$

#### Stage 5: Cosine Similarity Decision Boundary
To identify the individual, $\hat{\mathbf{v}}$ is compared against enrolled employee template vectors $\hat{\mathbf{e}}_j$ stored in the template cache:
$$S_j = \hat{\mathbf{v}} \cdot \hat{\mathbf{e}}_j = \sum_{k=1}^{512} \hat{v}_k \cdot \hat{e}_{j,k}$$

The identity is classified using empirically calibrated decision thresholds:
- $S \ge 0.60$ (`COSINE_MATCH_THRESHOLD`): **Verified Employee** (High confidence match).
- $0.45 \le S < 0.60$ (`COSINE_AMBIGUOUS_THRESHOLD`): **Ambiguous Match** (Flagged for verification; does not auto-credit attendance).
- $S < 0.45$: **Unknown Person / Guest**.

---

### Workstation Zone Analytics & Ray-Casting Algorithm
- **Files**: `ai_engine/analytics/polygon.py`, `ai_engine/analytics/occupancy_tracker.py`

Facilities configure workstation zones as polygonal boundaries around desks or security areas.
- Vertices: $[(x_1, y_1), (x_2, y_2), \dots, (x_n, y_n)]$, where all coordinates are normalized $[0.0, 1.0]$.
- **Point-in-Polygon (PIP) Algorithm**: Implements the classic **Ray-Casting algorithm**. A horizontal ray is cast from $(x, y)$ towards $+\infty$. The number of intersections with the polygon edges is counted:
  - Odd count: Point is **inside** the polygon.
  - Even count: Point is **outside** the polygon.

```python
# ai_engine/analytics/polygon.py (Vectorized Ray-Casting)
def point_in_polygon(px: float, py: float, vertices: list[tuple[float, float]]) -> bool:
    n = len(vertices)
    inside = False
    j = n - 1
    for i in range(n):
        xi, yi = vertices[i]
        xj, yj = vertices[j]
        if ((yi > py) != (yj > py)) and (px < (xj - xi) * (py - yi) / (yj - yi) + xi):
            inside = not inside
        j = i
    return inside
```

#### Debounced Occupancy State Machine
People frequently adjust in their chairs, lean back, or briefly walk away to grab a document. Without debouncing, a single 1-hour work session would split into dozens of artificial micro-sessions.
- **Entry Delay ($2.0\text{ seconds}$)**: The ground center point must remain inside the polygon continuously for 2 seconds before an `OCCUPIED` state is confirmed.
- **Exit Grace Period ($5.0\text{ seconds}$)**: When a person steps out, the session enters a `DEPARTING` grace state. If they step back within 5 seconds, the session continues uninterrupted.
- **Session Duration Tracking**: Accurately records `start_time`, `end_time`, `total_duration_seconds`, and binds the identified employee ID.

---

### Inactivity & Idle State Detection
- **File**: `ai_engine/analytics/inactivity_detector.py`
- Monitors occupied workstations to verify active working presence vs abandoned workstations (e.g. employee left their jacket on the chair or is sleeping/idle).
- **Dual-Metric Evaluation**:
  1. **Bounding Box Centroid Drift**: Tracks variance of $(\bar{x}, \bar{y})$ over a 60-second sliding window.
  2. **Motion Energy / Optical Flow**: Computes pixel-level intensity differences $\Delta I = |I_t - I_{t-1}|$ within the bounding box.
- If motion falls below $\tau_{\text{idle}}$ for greater than `inactivity_timeout_seconds` (configurable per zone, default: 300s), an `inactivity_alert` event is triggered.

---

### Edge Reliability: The Persistent SQLite Dispatcher
- **File**: `ai_engine/client/persistent_dispatcher.py`
- **Class**: `PersistentTelemetryDispatcher`
- In real-world enterprise deployments, edge networks experience packet loss, router reboots, and WAN outages.
- Instead of making direct, fragile HTTP calls to the backend, all events (detection events, presence sessions, alerts, and camera status changes) are written to a **local transactional SQLite database**:
  `runs/telemetry_queue.db`
- A background worker thread continuously drains the queue:
  - If the backend replies `200 OK` or `201 Created`, the event is purged from SQLite.
  - If the network drops or the server returns `5xx`, the dispatcher uses an **exponential backoff policy**:
    $$t_{\text{wait}} = \min(2^{\text{attempt}} \times 1.0\text{s}, 60.0\text{s})$$
- Guarantees **zero event loss** and **strictly chronological ordering**.

---

### Edge Frame Server (Zero-Copy MJPEG Live Bridge)
- **File**: `ai_engine/stream/edge_frame_server.py`
- **Class**: `EdgeFrameServer`
- The AI Engine hosts an internal loopback ASGI server on `http://127.0.0.1:8001`.
- When the React frontend or FastAPI backend requests a live view of Camera X, the frame server delivers a high-speed **MJPEG (Multipart JPEG)** stream directly from memory.
- Overlays (YOLO bounding boxes, employee name tags, confidence scores, and calibrated polygon boundaries) can be dynamically toggled via query parameters (`?overlays=true`).

---

## 4. Architecture Deep Dive: Core Backend Server (`server/`)

The Core Backend Server is a modern **FastAPI** application operating in `server/`.

### Database Architecture & Entity-Relationship Model
The PostgreSQL database consists of **15 tables** managed by SQLAlchemy 2.0 ORM models:

```mermaid
erDiagram
    locations ||--o{ departments : contains
    locations ||--o{ dvr_devices : hosts
    locations ||--o{ cameras : contains
    locations ||--o{ workstation_zones : contains
    locations ||--o{ location_schedules : defines
    locations ||--o{ user_locations : assigns

    users ||--o{ user_locations : has

    departments ||--o{ employees : employs

    employees ||--o{ employee_roles : has
    roles ||--o{ employee_roles : assigned_to
    employees ||--o{ employee_face_embeddings : has
    employees ||--o{ workstation_zones : assigned_as_primary
    employees ||--o{ presence_sessions : participates
    employees ||--o{ detection_events : identified_in

    dvr_devices ||--o{ cameras : manages_channels

    cameras ||--o{ workstation_zones : covers
    cameras ||--o{ detection_events : captures
    cameras ||--o{ presence_sessions : records
    cameras ||--o{ alerts : triggers

    workstation_zones ||--o{ presence_sessions : tracks
```

#### Complete Table Dictionary:
1. `users`: System login accounts with Argon2id hashed passwords and role assignments (`super_admin`, `location_admin`, `operator`, `viewer`).
2. `locations`: Physical sites/branches (e.g. "Building A - HQ", "Chicago Logistics Center").
3. `user_locations`: Join table enforcing location-scoped tenancy for non-super_admin users.
4. `departments`: Departments scoped to specific locations (e.g. Engineering, Sales, Security).
5. `roles`: Organizational roles (e.g. "Senior Software Engineer", "Shift Lead").
6. `employees`: Employee records with name, email, employee code, active status, and department.
7. `employee_roles`: Many-to-many join table between employees and roles.
8. `employee_face_embeddings`: Stored 512-dimensional biometric template arrays, quality scores, and boolean flags for `is_primary` (enforced with a partial unique index).
9. `dvr_devices`: Physical DVR/NVR devices storing IP, RTSP port, brand, credentials, and custom path templates.
10. `cameras`: Individual camera entities. Can be standalone IP cameras or mapped to a specific channel of a `dvr_device`.
11. `workstation_zones`: Polygons stored as JSONB vertices, inactivity thresholds, and optional assigned primary employees.
12. `location_schedules`: 7-day weekly schedule matrix defining operating hours and expected shift times.
13. `detection_events`: Ingested AI telemetry records with timestamps, camera IDs, tracker IDs, confidence, and face references.
14. `presence_sessions`: Aggregated workstation presence sessions with `start_time`, `end_time`, `duration_seconds`, and occupancy status.
15. `alerts`: Security and operational alerts (e.g. unknown intruder, workstation abandonment) with acknowledgment audit trails.

---

### DVR / NVR Multi-Channel Subsystem
- **Files**: `server/app/models/dvr_device.py`, `server/app/services/rtsp_resolver.py`, `server/app/api/v1/endpoints/dvr_devices.py`
- Connecting directly to 32 individual camera IP addresses in an enterprise facility is often impossible due to network topologies and isolated DVR switches. Instead, the facility connects cameras to a central DVR/NVR.
- **RTSP Path Resolver (`rtsp_resolver.py`)**:
  Provides pre-configured URI templates for major surveillance vendors:
  - **Dahua**: `rtsp://{username}:{password}@{ip}:{port}/cam/realmonitor?channel={channel}&subtype={subtype}`
  - **Hikvision**: `rtsp://{username}:{password}@{ip}:{port}/Streaming/Channels/{channel}{subtype_code}`
  - **CP Plus**: `rtsp://{username}:{password}@{ip}:{port}/cam/realmonitor?channel={channel}&subtype={subtype}`
  - **Uniview**: `rtsp://{username}:{password}@{ip}:{port}/unicast/c{channel}/s{subtype}/live`
  - **Generic / Custom**: Fully customizable path templates with placeholder interpolation.
- **Security & Credential Protection**: Passwords stored in `dvr_devices` are masked (`********`) in all public API responses and only decrypted internally when assembling the RTSP connection string for the edge engine.

---

### Security, Authentication & Location-Scoped RBAC
- **Files**: `server/app/core/security.py`, `server/app/core/permissions.py`, `server/app/api/deps.py`
- **Password Hashing**: Powered by **Argon2id** (the winner of the Password Hashing Competition), configured with memory cost $65536\text{ KiB}$, time cost $3\text{ iterations}$, and parallelism $4$.
- **JWT Stateless Tokens**: Encodes `sub` (User ID), `role`, and `exp` timestamp. Validated on every authenticated request via FastAPI dependencies (`get_current_user`).
- **Location Tenancy Dependency (`require_location_access`)**:
  - `super_admin`: Implicit global access to all locations.
  - `location_admin`, `operator`, `viewer`: The backend queries `user_locations` to ensure the user is explicitly authorized for the requested `location_id`. Cross-location access attempts immediately return `403 Forbidden`.

---

### RESTful API Endpoints Catalogue

All endpoints are prefixed with `/api/v1`:

| Router | Prefix | Key Endpoints | Description |
|---|---|---|---|
| **Auth** | `/auth` | `POST /login`<br/>`GET /me`<br/>`POST /change-password` | JWT authentication and session inspection. |
| **Locations** | `/locations` | `GET /`<br/>`POST /`<br/>`GET /{id}`<br/>`PATCH /{id}`<br/>`DELETE /{id}` | Location management and active camera rollups. |
| **Departments** | `/departments` | `GET /`<br/>`POST /`<br/>`PATCH /{id}` | Department hierarchy within locations. |
| **Roles** | `/roles` | `GET /`<br/>`POST /` | System and organizational roles. |
| **Employees** | `/employees` | `GET /`<br/>`POST /`<br/>`GET /{id}`<br/>`PATCH /{id}`<br/>`POST /{id}/roles` | Complete employee CRUD and role assignments. |
| **Biometrics** | `/employees/{id}/face-enrollments` | `POST /`<br/>`GET /`<br/>`DELETE /{eid}`<br/>`POST /{eid}/set-primary` | Biometric template management and primary template selection. |
| **Cameras** | `/cameras` | `GET /`<br/>`POST /`<br/>`GET /{id}`<br/>`PATCH /{id}`<br/>`DELETE /{id}` | Camera fleet management, stream verification, and soft-delete. |
| **DVR Devices** | `/dvr-devices` | `GET /`<br/>`POST /`<br/>`GET /{id}`<br/>`PATCH /{id}`<br/>`GET /{id}/channels` | DVR hardware registration and channel mapping. |
| **Zones** | `/zones` | `GET /`<br/>`POST /`<br/>`GET /{id}`<br/>`PATCH /{id}`<br/>`DELETE /{id}` | Workstation polygon CRUD and employee binding. |
| **Schedules** | `/schedules` | `GET /locations/{id}/schedule`<br/>`PUT /locations/{id}/schedule` | Weekly facility operating schedule matrix. |
| **Events** | `/events` | `POST /`<br/>`GET /`<br/>`GET /{id}` | Ingestion and filtering of detection events. |
| **Alerts** | `/alerts` | `GET /`<br/>`POST /{id}/acknowledge`<br/>`POST /{id}/resolve` | Security incident workflow and audit logging. |

---

### Database Migrations with Alembic
Database schema revisions are version-controlled in `server/migrations/versions/`:
- `573e887c33ec`: Initial core schema (13 tables, indexes, constraints).
- `0154343f75f2`: Addition of `dvr_devices` table and camera-to-DVR channel foreign keys.
- `34469f4e817c`: Addition of custom `rtsp_path_template` column to `dvr_devices`.

---

## 5. Architecture Deep Dive: Web Client (`client/`)

The web client is an enterprise single-page application built with **React 19**, **TypeScript**, **Vite**, and **Tailwind CSS v4**.

### Tech Stack & Directory Structure
```text
client/src/
├── api/            # Axios HTTP client with JWT Authorization header injection
├── components/     # High-cohesion, reusable modular UI components
│   ├── auth/       # Route protection wrapper (<ProtectedRoute />)
│   ├── cameras/    # Camera registration, edit, and detail modal dialogs
│   ├── employees/  # Employee management modals and status toggles
│   ├── enrollment/ # Biometric FaceEnrollmentModal & FaceTemplateList
│   ├── layout/     # Enterprise dark command center Header, Sidebar, DashboardLayout
│   ├── live/       # Live CCTV monitoring: CameraTile, LiveEventPanel, DetectionOverlay
│   ├── locations/  # Location creation and weekly operating schedule editor
│   └── workstations/# PolygonEditorCanvas for interactive zone calibration
├── context/        # AuthContext providing user state and login/logout methods
├── hooks/          # useMjpegStream.ts (WebSocket/MJPEG frame rendering hook)
├── pages/          # Primary views (Overview, LiveMonitoring, Cameras, Workstations, ...)
├── services/       # Typed service modules matching backend API routes
└── types/          # Strict TypeScript interfaces matching backend Pydantic schemas
```

---

### State Management & Data Invalidation
- **TanStack React Query v5** manages all server state:
  - Queries automatically cache data with a 30-second stale time.
  - Mutations (e.g. creating a camera, updating a zone polygon) invoke `queryClient.invalidateQueries(...)`, guaranteeing immediate UI updates without manual refetches.
- **Zero Mock Data Principle**: The frontend strictly displays genuine data from the PostgreSQL database. When a new location or camera is created, counters, tables, and live selectors update authentically.

---

### Live Monitoring Command Center Matrix
- **File**: `client/src/pages/LiveMonitoring.tsx`
- **Component**: `CameraTile.tsx`, `DetectionOverlay.tsx`
- **Dynamic Layout Switcher**: Operators can select between:
  - **1x1 View**: Single focused high-resolution stream.
  - **2x2 Grid**: 4 simultaneous streams.
  - **3x3 Grid**: 9 simultaneous streams.
  - **4x4 Grid**: 16 simultaneous enterprise streams.
- **HTML5 Canvas Overlays**: `DetectionOverlay.tsx` receives real-time bounding box and zone coordinates and renders crisp, hardware-accelerated bounding boxes, employee name pills, and colored polygon perimeters on top of the video feed.

---

### Interactive Polygon Zone Calibration Canvas
- **File**: `client/src/components/workstations/PolygonEditorCanvas.tsx`
- Calibrating workstation zones is notoriously difficult with numeric coordinates. This component renders an interactive SVG canvas over a frozen video snapshot or live stream:
  - Click to add vertices.
  - Drag existing vertices to adjust workstation boundaries.
  - Handles are color-coded based on zone status (Green = Active/Occupied, Gray = Empty, Red = Inactive/Alert).
  - Automatically translates mouse pixel coordinates to normalized $[0.0, 1.0]$ floats before submitting to the backend.

---

### Biometric Face Enrollment Workflow
- **File**: `client/src/components/enrollment/FaceEnrollmentModal.tsx`
- Allows HR or security administrators to enroll employees:
  1. Upload a portrait photograph or capture directly from a webcam.
  2. The backend extracts the face, checks quality/blur, aligns landmarks, and generates the 512D AuraFace vector.
  3. The administrator reviews the detected face crop and quality score.
  4. Saves the template to `employee_face_embeddings` and syncs it with the edge AI engine template cache.

---

## 6. Day 1 Setup: Getting Your Environment Running

Follow this exact guide to set up your developer machine.

### Prerequisites
1. **OS**: Windows 10/11, macOS, or Linux.
2. **Git & Git LFS**: Required for binary AI model weights.
3. **Python 3.12+**: With `venv` support.
4. **Node.js 20+**: With `npm` or `pnpm`.
5. **PostgreSQL 16**: Running locally or via Docker.

---

### Dual Virtual Environment Architecture
Because the AI Engine requires large computer vision libraries (PyTorch, Ultralytics, ONNX Runtime, OpenCV) while the Backend API requires a lightweight web footprint (FastAPI, SQLAlchemy, Uvicorn), the project maintains **two independent virtual environments**:
- `server/.venv`: Backend web service environment.
- `ai_engine/.venv`: Computer vision edge ingestion environment.

---

### Step-by-Step Installation

#### 1. Clone the Repository with Submodules & LFS
```powershell
git clone https://github.com/IamShivamPal/camera_intelligence.git
cd camera_intelligence

# Initialize Git LFS and download the model weights (YOLO, RetinaFace, AuraFace)
git lfs install
git lfs pull

# Initialize third-party submodules (retinaface-pytorch)
git submodule update --init --recursive
```

#### 2. Create the Backend Virtual Environment
```powershell
cd server
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r requirements.txt
cd ..
```

#### 3. Create the AI Engine Virtual Environment
```powershell
cd ai_engine
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
# Install PyTorch with CUDA support (or CPU fallback)
pip install torch torchvision --index-url https://download.pytorch.org/whl/cu121
pip install ultralytics onnxruntime opencv-python numpy
cd ..
```

#### 4. Configure Environment Files
Ensure `server/.env` exists:
```ini
APP_NAME="Camera Intelligence"
APP_ENV="development"
APP_VERSION="1.0.0"
API_V1_PREFIX="/api/v1"
DATABASE_URL="postgresql://postgres:postgres@localhost:5432/camera_intelligence"
JWT_SECRET_KEY="dev-insecure-jwt-secret-key-camera-intelligence-change-in-prod-2026"
JWT_ALGORITHM="HS256"
ACCESS_TOKEN_EXPIRE_MINUTES=1440
CORS_ORIGINS=["http://localhost:5173"]
EDGE_FRAME_SERVER_URL="http://127.0.0.1:8001"
```

Ensure `client/.env` exists:
```ini
VITE_API_URL="http://localhost:8000/api/v1"
```

#### 5. Database Setup & Migration
```powershell
# Using the master script:
.\run.ps1 db-check    # Verifies database connection
.\run.ps1 migrate     # Applies Alembic migrations (creates 15 tables)
.\run.ps1 seed-admin  # Creates the default super_admin account
```

---

### Running the Services via `run.ps1`

Open three PowerShell terminals to start the complete system:

```powershell
# Terminal 1: FastAPI Backend
.\run.ps1 backend
# => API live at http://localhost:8000
# => Swagger docs at http://localhost:8000/docs

# Terminal 2: React Web Client
.\run.ps1 frontend-install   # First time only
.\run.ps1 frontend
# => Web App live at http://localhost:5173

# Terminal 3: Edge AI Engine
python start_edge.py
# => Ingestion active, frame bridge on http://127.0.0.1:8001
```

### Default Credentials & Seed Data
- **Email**: `admin@cameraintelligence.local`
- **Password**: `Admin@123456`
- **Role**: `super_admin`

---

## 7. Testing & Quality Verification

The repository contains **33 automated test suites** in `tests/`:

```powershell
# Run the complete test suite:
.\run.ps1 test-all

# Or run individual modules:
.\run.ps1 test-auth         # tests/test_auth_api.py (15 tests)
.\run.ps1 test-cameras      # tests/test_camera_apis.py (14 tests)
.\run.ps1 test-zones        # tests/test_zone_and_schedule_apis.py (14 tests)
.\run.ps1 test-enrollment   # tests/test_face_enrollment_apis.py (13 tests)
.\run.ps1 test-events       # tests/test_event_apis.py (15 tests)
.\run.ps1 test-alerts       # tests/test_alert_apis.py (15 tests)
```

### Key Integration Tests:
- `tests/test_dvr_rtsp_resolver.py`: 870+ lines verifying path template syntax, channel formatting, and credential security across Dahua, Hikvision, CP Plus, and Uniview.
- `tests/test_workstation_session_lifecycle.py`: Tests the full arrival debounce, active occupancy, and departure grace period logic.
- `tests/test_edge_service_dispatcher.py`: Verifies that if the backend goes down, events accumulate safely in SQLite and flush in order once restored.

---

## 8. Engineering Conventions & Contribution Rules

1. **Git LFS Discipline**:
   - **NEVER** commit `.pt`, `.onnx`, `.pth`, `.mp4`, or large `.jpg` files as standard Git objects.
   - Always ensure `.gitattributes` tracks binary formats. Verify with `git lfs status` before pushing.
2. **Type Safety & Schema First**:
   - Backend: Every request and response MUST have an explicit Pydantic schema in `server/app/schemas/`. Do not pass raw SQLAlchemy models or dicts in endpoint signatures.
   - Frontend: Every API call MUST be typed in `client/src/types/api.ts`. Avoid `any`.
3. **Database Changes**:
   - **NEVER** edit existing applied migration files. Always create a new Alembic migration using:
     `.\run.ps1 migrate-create "describe_change"`
   - Always include both `upgrade()` and `downgrade()` methods.
4. **Location-Scoped Isolation**:
   - When writing any new query or endpoint that accesses cameras, events, zones, or employees, you MUST apply the `require_location_access` dependency to prevent cross-facility data leakage.
5. **Thread Safety in AI Engine**:
   - Never perform long blocking I/O (such as disk writes or network requests) inside the capture loop in `rtsp_worker.py`. Always offload to background queues.

---

## 9. Troubleshooting & Common Gotchas

### 1. `ONNXRuntimeError` or `weights file not found`
- **Cause**: Git LFS was not initialized, and the `.onnx` or `.pth` files are 130-byte text pointer files instead of the actual binary weights.
- **Fix**: Run `git lfs pull` from the root directory.

### 2. `Unable to create .git/index.lock: Permission denied` on Windows
- **Cause**: A background process (e.g. IDE Git watcher or virus scanner) has a temporary lock on the index file.
- **Fix**: Wait 2 seconds and retry, or check for orphaned `git.exe` processes in Task Manager.

### 3. OpenCV `rtsp://...` Connection Timeouts
- **Cause**: RTSP over UDP is blocked by a local firewall, or the camera requires TCP transport.
- **Fix**: Set `os.environ["OPENCV_FFMPEG_CAPTURE_OPTIONS"] = "rtsp_transport;tcp"` in `ai_engine/config.py`.

### 4. CORS Errors on Client
- **Cause**: Frontend is running on an origin not listed in `CORS_ORIGINS`.
- **Fix**: Add `http://localhost:5173` to `CORS_ORIGINS` in `server/.env`.

---

## 10. Quick Reference Glossary & File Map

| Concept | Location in Codebase | Description |
|---|---|---|
| **Master Orchestrator** | `run.ps1` | Unified PowerShell script for building, running, and testing. |
| **Edge Runner** | `start_edge.py` | Standalone CLI entrypoint for the edge AI service. |
| **Person Detector** | `ai_engine/pipeline/detector.py` | YOLO11s human bounding box detector. |
| **Face Biometrics** | `ai_engine/pipeline/face_pipeline.py` | RetinaFace detector + AuraFace 512D ONNX feature extractor. |
| **Zone Math** | `ai_engine/analytics/polygon.py` | Ray-Casting Point-in-Polygon (PIP) implementation. |
| **Occupancy Tracker** | `ai_engine/analytics/occupancy_tracker.py` | Debounced presence session state machine. |
| **Offline Spooler** | `ai_engine/client/persistent_dispatcher.py` | SQLite transactional queue for offline resilience. |
| **Live Frame Server** | `ai_engine/stream/edge_frame_server.py` | Loopback ASGI server on `127.0.0.1:8001` serving MJPEG streams. |
| **DVR Resolver** | `server/app/services/rtsp_resolver.py` | RTSP path template engine for Dahua, Hikvision, CP Plus. |
| **Backend Router** | `server/app/api/v1/router.py` | Central FastAPI router mounting all 12 feature suites. |
| **RBAC Security** | `server/app/core/permissions.py` | Multi-tenant role hierarchy and location scoping logic. |
| **Live CCTV Grid** | `client/src/pages/LiveMonitoring.tsx` | 1x1, 2x2, 3x3, 4x4 matrix view with Canvas overlays. |
| **Zone Editor** | `client/src/components/workstations/PolygonEditorCanvas.tsx` | Interactive SVG polygon calibration canvas. |
| **Face Enrollment**| `client/src/components/enrollment/FaceEnrollmentModal.tsx` | Biometric photo upload and live capture dialog. |

---

<p align="center">
  <b>Welcome to the team! If you have questions or encounter issues, refer to the documentation hub in <code>docs/</code> or consult an engineering lead.</b>
</p>
