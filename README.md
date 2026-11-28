# Camera Intelligence 🎥⚡

> **Enterprise-grade, AI-powered CCTV surveillance, biometric attendance, workstation occupancy analytics, and multi-channel DVR/NVR monitoring platform.**

[![FastAPI](https://img.shields.io/badge/FastAPI-0.115+-009688.svg?logo=fastapi&logoColor=white)](https://fastapi.tiangolo.com)
[![React](https://img.shields.io/badge/React-19-61DAFB.svg?logo=react&logoColor=black)](https://react.dev)
[![TypeScript](https://img.shields.io/badge/TypeScript-5.x-3178C6.svg?logo=typescript&logoColor=white)](https://www.typescriptlang.org)
[![Tailwind CSS](https://img.shields.io/badge/Tailwind_CSS-v4-38B2AC.svg?logo=tailwind-css&logoColor=white)](https://tailwindcss.com)
[![PyTorch](https://img.shields.io/badge/PyTorch-2.x-EE4C2C.svg?logo=pytorch&logoColor=white)](https://pytorch.org)
[![YOLO11](https://img.shields.io/badge/YOLO11-Ultralytics-00599C.svg)](https://docs.ultralytics.com)
[![ONNX Runtime](https://img.shields.io/badge/ONNX_Runtime-AuraFace-005CED.svg?logo=onnx&logoColor=white)](https://onnxruntime.ai)
[![PostgreSQL](https://img.shields.io/badge/PostgreSQL-16-4169E1.svg?logo=postgresql&logoColor=white)](https://www.postgresql.org)
[![Alembic](https://img.shields.io/badge/Alembic-Migrations-red.svg)](https://alembic.sqlalchemy.org)
[![License](https://img.shields.io/badge/License-Proprietary-blue.svg)](#)

---

## 📖 Table of Contents

1. [Executive Summary](#-executive-summary)
2. [Key Platform Features](#-key-platform-features)
3. [System Architecture](#-system-architecture)
4. [Repository Structure](#-repository-structure)
5. [Tech Stack & Dependencies](#-tech-stack--dependencies)
6. [Day 1 Quickstart (Run Locally)](#-day-1-quickstart-run-locally)
7. [The Master CLI (`run.ps1`)](#-the-master-cli-runps1)
8. [AI Pipeline & Computer Vision Subsystem](#-ai-pipeline--computer-vision-subsystem)
9. [Backend APIs & Multi-Tenant Security](#-backend-apis--multi-tenant-security)
10. [Frontend Command Center](#-frontend-command-center)
11. [Testing & Verification](#-testing--verification)
12. [Documentation Hub](#-documentation-hub)

---

## 🎯 Executive Summary

Modern enterprise facilities possess dozens or hundreds of passive CCTV cameras connected via direct IP streams or multi-channel DVR/NVR recorders (Dahua, Hikvision, CP Plus, Uniview). Traditionally, these cameras merely record video passively to hard drives, requiring manual review after incidents happen.

**Camera Intelligence** transforms standard CCTV infrastructure into an active, intelligent, real-time command-and-control platform. Operating as a distributed edge-and-cloud architecture, Camera Intelligence continuously analyzes video feeds to deliver:

- **Automated Attendance & Identity Verification**: Recognizing registered employees at entry/exit gates without manual badge swiping or biometric fingerprint hardware.
- **Workstation & Zone Occupancy Analytics**: Calibrated geometric polygons track who is occupying which desk or workstation, recording exact presence sessions and flags for unauthorized access.
- **Inactivity & Idle Detection**: Distinguishes active working presence from abandoned workstations or idle periods using computer vision movement analysis.
- **Unified Multi-Vendor DVR/NVR Stream Management**: Ingests multi-channel DVR/NVR devices through automated channel-to-RTSP resolution and credential encryption.
- **Zero-Loss Edge Resilience**: An offline SQLite-backed persistent spooler guarantees that even during cloud or network outages, operational detection events, sessions, and security alerts are safely preserved and re-transmitted upon reconnection.
- **Real-Time Live Command Center**: Modern Web UI displaying low-latency live camera feeds in 1x1, 2x2, 3x3, and 4x4 matrix grids with dynamic bounding boxes, biometric badges, and zone boundaries.

---

## ⚡ Key Platform Features

| Capability | Technical Realization | Business Value |
|---|---|---|
| **Real-time Person Detection** | YOLO11s tensor inference (`0.45` conf) running at $\sim 5 \text{ FPS}$ per stream. | High-precision human localization resilient to shadows, lighting variations, and occlusions. |
| **Multi-Object Tracking** | ByteTrack with Kalman filtering and spatial intersection association. | Assigns continuous tracker IDs to individuals moving through camera fields of view. |
| **Face Detection & Alignment** | RetinaFace ResNet-34 detector + 5-point landmark affine transformation to $112\times 112$. | Canonical face alignment enabling accurate biometrics even when subjects walk or tilt their heads. |
| **Biometric Recognition** | AuraFace GlintR100 ONNX engine generating 512-dimensional $L_2$-normalized vectors. | Sub-millisecond cosine similarity match ($\ge 0.60$) against database employee templates. |
| **Geometric Zone Analytics** | Vectorized Ray-Casting Point-in-Polygon (PIP) testing in normalized $[0.0, 1.0]$ coordinate space. | Workstations, restricted security areas, and cashier counters monitored with pixel-perfect boundaries. |
| **Occupancy Debouncing** | Multi-state machine with entry delay ($2\text{s}$) and exit grace periods ($5\text{s}$). | Eliminates false session splits caused by transient occlusions or someone briefly walking past a desk. |
| **Inactivity Tracking** | Bounding box jitter analysis & optical flow motion energy scoring. | Automatically records when an employee leaves their desk unattended or becomes idle beyond thresholds. |
| **DVR / NVR Multi-Channel** | Dynamic URI resolution engine (`rtsp_resolver.py`) supporting Dahua, Hikvision, CP Plus, Uniview. | Single IP/port registration pulls individual camera feeds across 4, 8, 16, or 32 physical DVR channels. |
| **Zero-Loss Spooler** | Transactional SQLite offline queue (`runs/telemetry_queue.db`) with exponential backoff. | Prevents event data loss during network disconnection or server maintenance. |
| **Role-Based Access Control** | Argon2id password hashing, JWT access tokens, and location-scoped tenancy permissions. | Multi-tier RBAC (`super_admin`, `location_admin`, `operator`, `viewer`) enforcing strict facility boundaries. |
| **Live Stream Matrix** | Zero-copy MJPEG frame bridge (`127.0.0.1:8001`) with HTML5 Canvas overlays. | Operators monitor up to 16 simultaneous camera feeds in real time directly from their web browsers. |

---

## 🏗 System Architecture

Camera Intelligence uses a high-performance **3-Tier Edge-to-Cloud Architecture**:

```mermaid
flowchart TD
    subgraph Physical["Physical Surveillance Infrastructure"]
        IPC["IP Cameras (Direct RTSP)"]
        DVR["DVR / NVR Recorders<br/>(Dahua / Hikvision / Uniview / CP Plus)"]
        VID["Pre-recorded MP4 / Video Files"]
    end

    subgraph Edge["AI Engine (Edge Ingestion Worker)"]
        RTSP["RTSP Worker Pool<br/>(Thread-safe Ring Buffer)"]
        YOLO["Person Detector<br/>(YOLO11s PyTorch)"]
        TRACK["Multi-Object Tracker<br/>(ByteTrack Kalman Filter)"]
        RETINA["Face Detector & Aligner<br/>(RetinaFace R34 + 5-Point Affine)"]
        AURA["Biometric Embedding Engine<br/>(AuraFace GlintR100 ONNX 512D)"]
        ZONE["Occupancy & Inactivity Analytics<br/>(Ray-Casting PIP + Debounce State)"]
        BRIDGE["Edge Frame Server<br/>(MJPEG Live Stream on :8001)"]
        QUEUE["Persistent Dispatcher<br/>(SQLite Queue runs/telemetry_queue.db)"]
    end

    subgraph Backend["Core Backend Server (FastAPI on :8000)"]
        ROUTER["FastAPI REST API v1"]
        AUTH["JWT & Argon2id RBAC Engine"]
        RESOLVER["DVR RTSP Path Template Resolver"]
        SERVICES["Business Services<br/>(Cameras, Zones, Employees, Events, Alerts)"]
        DB[(PostgreSQL 16 Database)]
    end

    subgraph Frontend["Web Command Center (React 19 on :5173)"]
        UI_AUTH["Auth Context & Route Guards"]
        OVERVIEW["Executive Overview & Metrics"]
        LIVE["Live Monitoring Grid (1x1 to 4x4)"]
        CAM_MGR["Camera & DVR Fleet Manager"]
        ZONE_CANVAS["Interactive SVG Zone Polygon Canvas"]
        ENROLL["Biometric Face Enrollment Modal"]
    end

    %% Data Connections
    IPC -->|H.264 / H.265 RTSP| RTSP
    DVR -->|Multi-Channel RTSP| RTSP
    VID -->|Local File Stream| RTSP

    RTSP --> YOLO --> TRACK --> ZONE
    TRACK --> RETINA --> AURA --> ZONE

    RTSP -.->|Processed RGB Frames| BRIDGE
    ZONE -->|Detection Events & Sessions| QUEUE
    BRIDGE -.->|MJPEG HTTP Stream| ROUTER

    QUEUE -->|HTTP REST / Exponential Backoff| ROUTER
    ROUTER --> AUTH --> SERVICES --> DB
    SERVICES --> RESOLVER

    ROUTER <-->|REST JSON APIs| Frontend
    ROUTER -.->|Proxied Live Stream| LIVE
```

---

## 📁 Repository Structure

```text
camera_intelligence/
├── client/                     # Modern React 19 + TypeScript + Vite + Tailwind CSS v4 Frontend
│   ├── src/
│   │   ├── api/                # Axios instance with JWT interceptors
│   │   ├── components/         # Reusable UI widgets, Modals, Layouts, Live Grid, Overlays
│   │   │   ├── auth/           # ProtectedRoute component
│   │   │   ├── cameras/        # Register, edit, detail modals & deactivate dialogs
│   │   │   ├── employees/      # Employee management modals & forms
│   │   │   ├── enrollment/     # Biometric face template upload & capture modal
│   │   │   ├── layout/         # Header, Sidebar, DashboardLayout
│   │   │   ├── live/           # CameraTile, LiveEventPanel, LiveControlToolbar, Overlays
│   │   │   ├── locations/      # Location CRUD & weekly operating schedule matrix
│   │   │   └── workstations/   # PolygonEditorCanvas (SVG interactive calibration)
│   │   ├── context/            # AuthContext & useAuth hook
│   │   ├── hooks/              # useMjpegStream with reconnect logic
│   │   ├── pages/              # Overview, LiveMonitoring, Cameras, Locations, Workstations, ...
│   │   ├── services/           # Typed API service wrappers (cameras, zones, events, auth)
│   │   └── types/              # Comprehensive TypeScript interfaces for API schemas
│   ├── package.json            # Node dependencies
│   └── vite.config.ts          # Vite build config with path aliases (@/ -> src/)
│
├── server/                     # Production-ready FastAPI + PostgreSQL Backend
│   ├── app/
│   │   ├── api/                # API router & dependency injection
│   │   │   ├── deps.py         # DB session, current_user, RBAC role & location guards
│   │   │   └── v1/             # Feature routers (auth, cameras, dvr, employees, zones, ...)
│   │   ├── core/               # App configuration, security (Argon2, JWT), permissions
│   │   ├── database/           # SQLAlchemy 2.0 engine & session maker
│   │   ├── models/             # 16 SQLAlchemy ORM models (User, Camera, DVR, Zone, Event, ...)
│   │   ├── schemas/            # Pydantic v2 validation and serialization schemas
│   │   └── services/           # Core business logic (auth, cameras, dvr, rtsp_resolver, ...)
│   ├── migrations/             # Alembic database migrations
│   │   └── versions/           # Migration revision scripts (schema, DVR support, templates)
│   ├── scripts/                # Utility scripts (bootstrap_admin.py)
│   ├── requirements.txt        # Backend Python dependencies
│   └── alembic.ini             # Alembic configuration
│
├── ai_engine/                  # Edge Computer Vision, Ingestion & Analytics Engine
│   ├── analytics/              # Workstation zone occupancy, Ray-Casting PIP, inactivity detector
│   ├── client/                 # Persistent SQLite dispatcher, backend sync, heartbeat
│   ├── models/                 # AI model weights (tracked via Git LFS: YOLO11, RetinaFace, AuraFace)
│   ├── pipeline/               # PersonDetector, ByteTrack tracker, FaceProcessingPipeline
│   ├── stream/                 # Multi-stream RTSP worker, thread-safe buffers, EdgeFrameServer
│   ├── third_party/            # Submodules (retinaface-pytorch)
│   ├── utils/                  # Stream URI sanitizers and security helpers
│   ├── config.py               # Validated AI engine thresholds and canonical constants
│   └── service.py              # EdgeIngestionService master coordinator
│
├── docs/                       # Complete project documentation hub
│   ├── NEW_JOINER_GUIDE.md     # Deep-dive Onboarding & Engineering Reference manual
│   ├── handover/               # 12 legacy architectural handoff manuals (DB, AI, API, Setup)
│   └── reports/                # 24 formal engineering reports, phase audits, and test logs
│
├── tests/                      # Automated test suites (33 test modules covering backend, AI, APIs)
├── runs/                       # Local runtime outputs (SQLite queue, logs, biometric caches)
├── run.ps1                     # Unified master PowerShell controller for dev & ops
├── start_edge.py               # Standalone runner for the Edge Ingestion Service
├── COMMANDS.md                 # Complete CLI command cheatsheet
├── .gitattributes              # Git LFS configuration for .onnx, .pth, .pt, and .mp4 files
└── .gitmodules                 # Submodule configuration for third-party libraries
```

---

## 🛠 Tech Stack & Dependencies

### Backend
- **Python 3.12+**
- **FastAPI 0.115+** with ASGI Uvicorn
- **SQLAlchemy 2.0** ORM
- **Alembic** migration engine
- **PostgreSQL 16** with indexed foreign keys and JSONB polygon storage
- **Pydantic v2** validation and serialization
- **Argon2-cffi** for secure password hashing
- **PyJWT** for stateless JWT token creation and verification

### AI Engine & Computer Vision
- **PyTorch 2.x** with CUDA 12 support
- **Ultralytics YOLO11s** for human detection
- **RetinaFace ResNet-34** for facial landmark localization
- **AuraFace GlintR100 ONNX Runtime** for 512-dimensional facial biometric embeddings
- **OpenCV (cv2)** for RTSP frame capture, colorspace conversions, and affine warps
- **ByteTrack** for persistent multi-object tracking
- **SQLite3** for offline-resilient local telemetry queuing

### Frontend Client
- **React 19** with strict TypeScript
- **Vite 6** build tool
- **Tailwind CSS v4** with custom enterprise dark mode theme
- **TanStack React Query v5** for server-state caching and invalidation
- **React Router v7** for single-page client routing
- **Lucide React** for enterprise iconography
- **Recharts** for real-time analytics graphs

---

## 🚀 Day 1 Quickstart (Run Locally)

### Prerequisites

Ensure you have the following installed on your machine:
1. **Python 3.12+**
2. **Node.js 20+** and **npm** (or pnpm)
3. **PostgreSQL 16** (running locally or via Docker)
4. **Git** and **Git LFS**

```powershell
# Verify Git LFS is installed and pull binary model weights
git lfs install
git lfs pull
git submodule update --init --recursive
```

---

### Step 1: Configure Environment Variables

Create the server environment file at `server/.env`:

```ini
APP_NAME="Camera Intelligence"
APP_ENV="development"
APP_VERSION="1.0.0"
API_V1_PREFIX="/api/v1"

# PostgreSQL connection string
DATABASE_URL="postgresql://postgres:postgres@localhost:5432/camera_intelligence"

# JWT configuration (minimum 32 characters)
JWT_SECRET_KEY="dev-insecure-jwt-secret-key-camera-intelligence-change-in-prod-2026"
JWT_ALGORITHM="HS256"
ACCESS_TOKEN_EXPIRE_MINUTES=1440

# CORS whitelist
CORS_ORIGINS=["http://localhost:5173"]

# Edge streaming bridge
EDGE_FRAME_SERVER_URL="http://127.0.0.1:8001"
```

Create the client environment file at `client/.env`:

```ini
VITE_API_URL="http://localhost:8000/api/v1"
```

---

### Step 2: Database Setup & Admin Bootstrap

You can start a PostgreSQL container or use an existing local PostgreSQL service:

```powershell
# Using the master controller script:
.\run.ps1 docker-pg-start   # Starts a local PostgreSQL 16 container (if using Docker)
.\run.ps1 db-check          # Verifies PostgreSQL connection
.\run.ps1 migrate           # Applies all Alembic database migrations
.\run.ps1 seed-admin         # Bootstraps the default Super Admin account
```

Default Super Admin Credentials:
- **Email**: `admin@cameraintelligence.local`
- **Password**: `Admin@123456`
- **Role**: `super_admin`

---

### Step 3: Run the Full Platform

Open separate terminals or use the background commands:

#### Terminal 1 — Backend API
```powershell
.\run.ps1 backend
# FastAPI running at http://localhost:8000
# Interactive Swagger docs: http://localhost:8000/docs
```

#### Terminal 2 — Frontend Client
```powershell
.\run.ps1 frontend-install  # First time only: installs npm dependencies
.\run.ps1 frontend          # Starts Vite dev server
# Web Dashboard running at http://localhost:5173
```

#### Terminal 3 — Edge AI Engine
```powershell
python start_edge.py
# Or activate the AI virtual environment and start:
.\run.ps1 activate-ai
python start_edge.py
# Edge ingestion running; frame bridge on http://127.0.0.1:8001
```

Now open [http://localhost:5173](http://localhost:5173) in your browser and log in!

---

## 💻 The Master CLI (`run.ps1`)

The repository includes a comprehensive PowerShell controller (`run.ps1`) for running, testing, and managing every service.

| Command | Action |
|---|---|
| `.\run.ps1 backend` | Starts FastAPI with auto-reload on `localhost:8000` |
| `.\run.ps1 backend-prod` | Runs production multi-worker Uvicorn |
| `.\run.ps1 backend-health`| Performs an automated curl/health check against `http://localhost:8000/health` |
| `.\run.ps1 frontend` | Launches Vite React client on `localhost:5173` |
| `.\run.ps1 frontend-install`| Installs frontend dependencies with npm |
| `.\run.ps1 frontend-build`| Typechecks and builds production frontend bundle |
| `.\run.ps1 db-check` | Tests live PostgreSQL connectivity |
| `.\run.ps1 migrate` | Applies all pending Alembic migrations |
| `.\run.ps1 migrate-status` | Displays current database revision and Alembic heads |
| `.\run.ps1 seed-admin` | Seeds the initial super_admin account |
| `.\run.ps1 test-all` | Runs all 33 automated backend, API, and AI test suites |
| `.\run.ps1 test-auth` | Runs JWT authentication & RBAC unit tests |
| `.\run.ps1 test-cameras` | Runs Camera & DVR channel CRUD test suite |
| `.\run.ps1 test-zones` | Runs Workstation Zone & polygon tests |
| `.\run.ps1 test-enrollment`| Runs Face Biometrics enrollment API tests |
| `.\run.ps1 ai-eval` | Runs face recognition benchmarks on test datasets |
| `.\run.ps1 docker-pg-start`| Spawns a background PostgreSQL 16 container |
| `.\run.ps1 docker-pg-stop` | Stops the background PostgreSQL container |

---

## 🧠 AI Pipeline & Computer Vision Subsystem

### 1. Model Weights & Locations
All binary weights are tracked using **Git LFS**:
- **YOLO11s Person Detector**: `ai_engine/models/detection/yolo11s.pt` (21.5 MB)
- **RetinaFace ResNet-34 Face Detector**: `ai_engine/models/face/retinaface_r34.pth` (84.6 MB)
- **AuraFace GlintR100 Biometric Extractor**: `ai_engine/models/face/auraface_v1_glintr100.onnx` (248.6 MB)
- **Fallback MobileNetV1 Face Detector**: `ai_engine/third_party/retinaface-pytorch/weights/mobilenetv1_025.pretrained` (1.95 MB)

### 2. The 5-Stage Face Recognition Pipeline

```mermaid
flowchart LR
    F[Raw Video Frame] --> D[RetinaFace R34<br/>Face Detection]
    D --> Q{Quality Check<br/>Blur & Size}
    Q -- Failed --> X[Discard / Ignore]
    Q -- Passed --> A[5-Point Landmark Affine<br/>112x112 ArcFace Warp]
    A --> E[AuraFace GlintR100<br/>512D ONNX Extraction]
    E --> N[L2 Normalization]
    N --> S{Cosine Similarity<br/>Matrix Search}
    S -- S >= 0.60 --> M[Verified Employee]
    S -- 0.45 <= S < 0.60 --> U[Ambiguous]
    S -- S < 0.45 --> K[Unknown Guest]
```

### 3. Workstation Zone Geometry & Ray-Casting
Workstation zones are stored as lists of normalized vertices $[(x_1, y_1), (x_2, y_2), \dots]$ where $x, y \in [0.0, 1.0]$.
When an individual is tracked, the AI engine tests their ground center point $(x_{\text{center}}, y_{\text{bottom}})$ against the polygon using the **Ray-Casting algorithm**:

$$\text{inside} = \bigoplus_{i=1}^{n} \left( (y_i > y) \neq (y_j > y) \land x < \frac{(x_j - x_i)(y - y_i)}{y_j - y_i} + x_i \right)$$

### 4. Debounced Occupancy State Machine
To avoid fluttering sessions when an employee turns their head or briefly leans outside a boundary:
- **Arrival Debounce**: Requires $2.0\text{ seconds}$ of continuous presence before firing a `session_start` event.
- **Departure Grace Period**: Maintains active state for $5.0\text{ seconds}$ after an individual steps away. If they return within $5\text{s}$, the session continues unbroken.
- **Inactivity Detection**: Evaluates bounding box centroid displacement $\Delta d$ over a sliding window. If $\Delta d < \tau_{\text{motion}}$ for longer than `inactivity_timeout_seconds`, an `inactivity_start` event is triggered.

---

## 🔒 Backend APIs & Multi-Tenant Security

### 1. Database Entity-Relationship Model (15 Tables)
- **Authentication & RBAC**: `users`, `roles`, `user_locations`, `employee_roles`
- **Organizational Structure**: `locations`, `departments`, `employees`, `employee_face_embeddings`
- **Camera Infrastructure**: `dvr_devices`, `cameras`, `location_schedules`
- **Analytics & Geometry**: `workstation_zones`, `detection_events`, `presence_sessions`, `guest_visits`, `alerts`

### 2. Role-Based Access Control (RBAC) Matrix
- **`super_admin`**: Global system access, user administration, system configuration, all locations.
- **`location_admin`**: Full CRUD operations restricted to assigned physical locations.
- **`operator`**: Operational live monitoring, alert acknowledgment, camera inspection for assigned locations.
- **`viewer`**: Read-only dashboard and event log inspection for assigned locations.

### 3. Core REST Endpoints

| Category | Endpoint Prefix | Key Capabilities |
|---|---|---|
| **Auth** | `/api/v1/auth` | Login (token issuance), current user profile `/me`, password changes |
| **Locations** | `/api/v1/locations` | Facility CRUD, operating hours, active camera counts |
| **Cameras** | `/api/v1/cameras` | Camera fleet CRUD, RTSP stream verification, live preview, soft-delete |
| **DVR Devices** | `/api/v1/dvr-devices` | Multi-channel DVR registration, brand templates, channel mapping |
| **Zones** | `/api/v1/zones` | Workstation polygon CRUD, primary employee binding, thresholds |
| **Employees** | `/api/v1/employees` | Employee records, department assignment, role mapping |
| **Biometrics** | `/api/v1/employees/{id}/face-enrollments` | Biometric face enrollment, primary template selection, deactivation |
| **Events** | `/api/v1/events` | Telemetry ingestion, event pagination, camera/zone filters |
| **Alerts** | `/api/v1/alerts` | Security alert generation, acknowledgment workflow, resolution |

---

## 🖥 Frontend Command Center

The web dashboard is built for responsive, low-latency enterprise operations:
- **Live Monitoring Grid**: Seamless switching between 1-camera, 4-camera (2x2), 9-camera (3x3), and 16-camera (4x4) matrix layouts.
- **Interactive SVG Polygon Editor**: Draw, adjust, and calibrate workstation zones directly on top of real-time camera snapshots.
- **Biometric Enrollment Modal**: Upload or capture employee face photos with instant visual feedback on resolution, lighting, and landmark alignment.
- **Live Event Ticker**: Real-time side panel showing employee arrivals, unknown person detections, and security alerts as they happen.

---

## 🧪 Testing & Verification

The codebase includes **33 automated test suites** guaranteeing zero regression across all layers:

```powershell
# Run all tests using the master runner:
.\run.ps1 test-all

# Or run pytest directly inside server/.venv:
pytest tests/test_auth_api.py
pytest tests/test_camera_apis.py
pytest tests/test_dvr_device_apis.py
pytest tests/test_dvr_rtsp_resolver.py
pytest tests/test_workstation_session_lifecycle.py
pytest tests/test_edge_service_dispatcher.py
```

### Test Highlights
- **117+ Passing Backend Tests**: Complete coverage of authentication, authorization, role hierarchy, location boundaries, and all 12 API modules.
- **DVR RTSP Resolver Test Suite**: 870+ lines of comprehensive tests validating path templates for Dahua, Hikvision, CP Plus, and Uniview.
- **Biometric Recognition Metrics**: Evaluated against real image pairs verifying FAR (False Acceptance Rate) $< 0.1\%$ at cosine threshold $0.60$.
- **Edge Resilience Tests**: Validates SQLite transactional queuing during simulated backend dropouts.

---

## 📚 Documentation Hub

For detailed architectural specifications, phase audits, and engineering guides, refer to:

- 📘 **[New Joiner Complete Engineering Guide](file:///docs/NEW_JOINER_GUIDE.md)**: The definitive, comprehensive guide for onboarding engineers.
- 📋 **[Master Handover Package](file:///docs/handover/)**:
  - `PROJECT_MASTER_CONTEXT.md` — Core concepts, CCTV pipeline, and persona definitions.
  - `DATABASE_GUIDE.md` — Full schema dictionary, indexes, constraints, and migrations.
  - `AI_ENGINE_GUIDE.md` — Deep mathematical review of YOLO11s, RetinaFace, and AuraFace.
  - `API_REFERENCE.md` — Complete HTTP request/response schemas and error codes.
  - `NEW_MACHINE_SETUP.md` — Windows setup, CUDA acceleration, and environment troubleshooting.
- 📑 **[Engineering Phase Reports](file:///docs/reports/)**:
  - Detailed audit reports for Frontend Phases 1–5, Live Monitoring (Phase 6), DVR Compatibility, and Workstation Sessions.

---

<p align="center">
  <b>Camera Intelligence Platform</b> &bull; Built with FastAPI, PyTorch, React, and OpenCV.
</p>
