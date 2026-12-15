from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Annotated, Any
from urllib.parse import urlparse

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.api.deps import require_operator, require_viewer
from app.core.config import settings
from app.core.permissions import SystemRole
from app.database.session import get_db
from app.models.alert import Alert
from app.models.camera import Camera
from app.models.detection_event import DetectionEvent
from app.models.employee import Employee
from app.models.employee_face_embedding import EmployeeFaceEmbedding
from app.models.location import Location
from app.models.user import User, user_locations
from app.models.workstation_zone import WorkstationZone
from app.schemas.system import (
    AIEngineStatusResponse,
    AuthorizedLocationSummary,
    DatabaseSummaryResponse,
    EdgeDispatcherTelemetry,
    EdgeHardwareTelemetry,
    EdgePipelineTelemetry,
    EdgeSyncResponse,
    EdgeTelemetryResponse,
    SystemInfoResponse,
)
from app.services.edge_bridge_service import edge_bridge_service
from app.services.rtsp_resolver import sanitize_rtsp_url

router = APIRouter()


def _get_accessible_location_ids(db: Session, user: User) -> list[int] | None:
    """Return None for global super_admin access, or list of assigned location IDs."""
    if user.system_role == SystemRole.SUPER_ADMIN.value:
        return None
    rows = (
        db.query(user_locations.c.location_id)
        .filter(user_locations.c.user_id == user.id)
        .all()
    )
    return [int(row[0]) for row in rows]


def _check_db_healthy(db: Session) -> bool:
    try:
        db.execute(text("SELECT 1"))
        return True
    except Exception:
        return False


def _sanitize_camera_health(cam: dict[str, Any]) -> dict[str, Any]:
    """Ensure camera health dict never exposes credentials or sensitive stream URLs."""
    sanitized = dict(cam)
    for key in ("stream_uri", "source_uri", "rtsp_url", "url"):
        val = sanitized.get(key)
        if isinstance(val, str) and val:
            sanitized[key] = sanitize_rtsp_url(val)
    return sanitized


def _mask_dispatcher_metrics(raw: dict[str, Any] | None) -> EdgeDispatcherTelemetry | None:
    if not raw or not isinstance(raw, dict):
        return None
    db_path = raw.get("queue_db_path")
    db_name = Path(str(db_path)).name if db_path else None
    return EdgeDispatcherTelemetry(
        queue_size=int(raw.get("queue_size", 0) or 0),
        total_enqueued=int(raw.get("total_enqueued", 0) or 0),
        total_dispatched=int(raw.get("total_dispatched", 0) or 0),
        total_retried=int(raw.get("total_retried", 0) or 0),
        total_dropped=int(raw.get("total_dropped", 0) or 0),
        consecutive_failures=int(raw.get("consecutive_failures", 0) or 0),
        is_connected=bool(raw.get("is_connected", False)),
        queue_db_name=db_name,
    )


@router.get(
    "/ai-engine/status",
    response_model=AIEngineStatusResponse,
    status_code=status.HTTP_200_OK,
    summary="Get AI Engine & Edge Runtime Telemetry",
    description=(
        "Returns real-time Edge AI Engine runtime status, CUDA/model readiness, pipeline inference stats, "
        "persistent telemetry dispatcher queue metrics, and location-scoped operational database counts."
    ),
)
async def get_ai_engine_status(
    current_user: Annotated[User, Depends(require_viewer)],
    db: Annotated[Session, Depends(get_db)],
) -> AIEngineStatusResponse:
    db_healthy = _check_db_healthy(db)
    location_ids = _get_accessible_location_ids(db, current_user)

    # Scoped DB metrics
    loc_q = db.query(Location)
    cam_q = db.query(Camera)
    zone_q = db.query(WorkstationZone)
    emb_q = (
        db.query(EmployeeFaceEmbedding)
        .join(Employee, Employee.id == EmployeeFaceEmbedding.employee_id)
        .filter(
            EmployeeFaceEmbedding.is_template.is_(True),
            EmployeeFaceEmbedding.is_active.is_(True),
        )
    )
    now_utc = datetime.now(timezone.utc)
    event_q = db.query(DetectionEvent).filter(
        DetectionEvent.occurred_at >= now_utc - timedelta(hours=24)
    )
    alert_q = db.query(Alert).filter(Alert.status.in_(["open", "acknowledged"]))

    if location_ids is not None:
        if not location_ids:
            db_summary = DatabaseSummaryResponse(database_healthy=db_healthy)
            allowed_cam_ids: set[int] = set()
            allowed_zone_ids: set[int] = set()
        else:
            loc_q = loc_q.filter(Location.id.in_(location_ids))
            cam_q = cam_q.filter(Camera.location_id.in_(location_ids))
            zone_q = zone_q.filter(WorkstationZone.location_id.in_(location_ids))
            emb_q = emb_q.filter(Employee.location_id.in_(location_ids))
            event_q = event_q.filter(DetectionEvent.location_id.in_(location_ids))
            alert_q = alert_q.filter(Alert.location_id.in_(location_ids))

            allowed_cam_ids = {int(c[0]) for c in cam_q.with_entities(Camera.id).all()}
            allowed_zone_ids = {int(z[0]) for z in zone_q.with_entities(WorkstationZone.id).all()}
            db_summary = DatabaseSummaryResponse(
                database_healthy=db_healthy,
                locations_total=loc_q.count(),
                active_locations=loc_q.filter(Location.is_active.is_(True)).count(),
                cameras_total=cam_q.count(),
                cameras_active=cam_q.filter(Camera.is_active.is_(True)).count(),
                cameras_online_db=cam_q.filter(
                    Camera.is_active.is_(True),
                    Camera.connection_status == "online",
                ).count(),
                zones_total=zone_q.count(),
                zones_active=zone_q.filter(WorkstationZone.is_active.is_(True)).count(),
                enrolled_templates_active=emb_q.count(),
                events_last_24h=event_q.count(),
                open_alerts=alert_q.count(),
            )
    else:
        allowed_cam_ids = set()
        allowed_zone_ids = set()
        db_summary = DatabaseSummaryResponse(
            database_healthy=db_healthy,
            locations_total=loc_q.count(),
            active_locations=loc_q.filter(Location.is_active.is_(True)).count(),
            cameras_total=cam_q.count(),
            cameras_active=cam_q.filter(Camera.is_active.is_(True)).count(),
            cameras_online_db=cam_q.filter(
                Camera.is_active.is_(True),
                Camera.connection_status == "online",
            ).count(),
            zones_total=zone_q.count(),
            zones_active=zone_q.filter(WorkstationZone.is_active.is_(True)).count(),
            enrolled_templates_active=emb_q.count(),
            events_last_24h=event_q.count(),
            open_alerts=alert_q.count(),
        )

    raw_edge = await edge_bridge_service.get_edge_health()
    edge_status_str = str(raw_edge.get("status", "unreachable"))
    edge_online = edge_status_str == "healthy"

    # Scope camera and workstation telemetry for non-super_admin users
    raw_cameras = raw_edge.get("cameras") or []
    scoped_cameras: list[dict[str, Any]] = []
    for cam in raw_cameras:
        cam_id = cam.get("camera_id")
        if location_ids is None or (cam_id is not None and int(cam_id) in allowed_cam_ids):
            scoped_cameras.append(_sanitize_camera_health(cam))

    raw_zones = raw_edge.get("workstations") or []
    scoped_zones: list[dict[str, Any]] = []
    for z in raw_zones:
        z_id = z.get("zone_id")
        if location_ids is None or (z_id is not None and int(z_id) in allowed_zone_ids):
            scoped_zones.append(dict(z))

    raw_viewers = raw_edge.get("active_viewers") or {}
    scoped_viewers: dict[str, int] = {}
    for k, v in raw_viewers.items():
        try:
            if location_ids is None or int(k) in allowed_cam_ids:
                scoped_viewers[str(k)] = int(v)
        except (TypeError, ValueError):
            continue

    raw_hw = raw_edge.get("hardware")
    hardware_model = EdgeHardwareTelemetry(**raw_hw) if isinstance(raw_hw, dict) else None

    raw_pipe = raw_edge.get("pipeline")
    pipeline_model = EdgePipelineTelemetry(**raw_pipe) if isinstance(raw_pipe, dict) and raw_pipe else None

    dispatcher_model = _mask_dispatcher_metrics(raw_edge.get("telemetry_dispatcher"))

    online_count = sum(1 for c in scoped_cameras if c.get("status") == "online")
    camera_count = len(scoped_cameras)

    if location_ids is None and edge_online:
        camera_count = int(raw_edge.get("camera_count", len(scoped_cameras)) or 0)
        online_count = int(raw_edge.get("online_count", online_count) or 0)

    edge_telemetry = EdgeTelemetryResponse(
        status=edge_status_str,
        service_status=raw_edge.get("service_status"),
        uptime_seconds=raw_edge.get("uptime_seconds"),
        started_at=raw_edge.get("started_at"),
        last_sync_at=raw_edge.get("last_sync_at"),
        last_sync_error=raw_edge.get("last_sync_error"),
        camera_count=camera_count,
        online_count=online_count,
        active_viewers=scoped_viewers,
        hardware=hardware_model,
        pipeline=pipeline_model,
        telemetry_dispatcher=dispatcher_model,
        cameras=scoped_cameras,
        workstations=scoped_zones,
        error=raw_edge.get("error") if not edge_online else None,
    )

    return AIEngineStatusResponse(
        checked_at=now_utc,
        edge_online=edge_online,
        edge_telemetry=edge_telemetry,
        database_summary=db_summary,
    )


@router.post(
    "/ai-engine/sync",
    response_model=EdgeSyncResponse,
    status_code=status.HTTP_200_OK,
    summary="Trigger Edge AI Configuration Sync",
    description="Instruct the Edge AI Engine to pull updated camera streams, zones, and face templates immediately.",
)
async def trigger_ai_engine_sync(
    current_user: Annotated[User, Depends(require_operator)],
) -> EdgeSyncResponse:
    result = await edge_bridge_service.trigger_sync()
    if result is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Edge Ingestion Service is offline or unreachable. Start it via .\\run.ps1 edge before syncing.",
        )

    return EdgeSyncResponse(
        status=str(result.get("status", "success")),
        message=str(result.get("message", "Edge configuration synchronized successfully.")),
        cameras_synced=result.get("cameras_synced"),
        zones_synced=result.get("zones_synced"),
        templates_synced=result.get("templates_synced"),
        details={k: v for k, v in result.items() if k not in {"status", "message"}},
    )


@router.get(
    "/info",
    response_model=SystemInfoResponse,
    status_code=status.HTTP_200_OK,
    summary="Sanitized Runtime System Information",
    description="Retrieve non-sensitive backend runtime settings and the authenticated user's authorized locations.",
)
def get_system_info(
    current_user: Annotated[User, Depends(require_viewer)],
    db: Annotated[Session, Depends(get_db)],
) -> SystemInfoResponse:
    db_healthy = _check_db_healthy(db)
    location_ids = _get_accessible_location_ids(db, current_user)

    loc_q = db.query(Location).order_by(Location.name.asc())
    if location_ids is not None:
        if not location_ids:
            authorized_locs = []
        else:
            authorized_locs = [
                AuthorizedLocationSummary(
                    id=loc.id,
                    name=loc.name,
                    timezone=loc.timezone,
                    is_active=loc.is_active,
                )
                for loc in loc_q.filter(Location.id.in_(location_ids)).all()
            ]
    else:
        authorized_locs = [
            AuthorizedLocationSummary(
                id=loc.id,
                name=loc.name,
                timezone=loc.timezone,
                is_active=loc.is_active,
            )
            for loc in loc_q.all()
        ]

    parsed_edge = urlparse(settings.EDGE_FRAME_SERVER_URL)
    safe_edge_endpoint = (
        f"{parsed_edge.scheme}://{parsed_edge.hostname}"
        + (f":{parsed_edge.port}" if parsed_edge.port else "")
        if parsed_edge.hostname
        else "127.0.0.1:8001"
    )

    return SystemInfoResponse(
        app_name=settings.APP_NAME,
        app_version=settings.APP_VERSION,
        app_env=settings.APP_ENV,
        api_v1_prefix=settings.API_V1_PREFIX,
        database_healthy=db_healthy,
        edge_frame_server_endpoint=safe_edge_endpoint,
        jwt_algorithm=settings.JWT_ALGORITHM,
        access_token_expire_minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES,
        max_stream_viewers_per_camera=settings.MAX_STREAM_VIEWERS_PER_CAMERA,
        cors_origins_count=len(settings.CORS_ORIGINS),
        authorized_locations=authorized_locs,
    )
