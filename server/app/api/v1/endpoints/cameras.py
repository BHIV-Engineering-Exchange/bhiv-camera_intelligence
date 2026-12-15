import math
import os
from typing import Annotated
from urllib.parse import quote, urlparse, urlunparse
from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session

from app.database.session import get_db
from app.models.user import User
from app.models.camera import Camera
from app.schemas.camera import (
    CameraCreate,
    CameraUpdate,
    CameraResponse,
    CameraDetailResponse,
    WorkstationZoneSummary,
    CameraHeartbeat,
    CameraHeartbeatBatch,
    WebcamPreferencesUpdate,
    WebcamPreferencesResponse,
    CameraStartRequest,
    CameraControlResponse,
    CameraTestConnectionRequest,
    CameraTestConnectionResponse,
)
from app.schemas.common import PaginatedResponse
from app.api.deps import (
    require_viewer,
    require_operator,
    require_location_admin,
    has_location_access,
)
from app.services import camera_service, dvr_service
from app.services.rtsp_resolver import (
    resolve_dvr_channel_rtsp,
    RTSPResolverError,
    sanitize_rtsp_url,
)
from app.services.edge_bridge_service import edge_bridge_service

router = APIRouter()


@router.get(
    "",
    response_model=PaginatedResponse[CameraResponse],
    summary="List accessible cameras with pagination and filters",
    description="Retrieve paginated camera inventory within accessible locations. Supports filtering by location, role, stream type, status, active flag, and text search.",
)
def list_cameras(
    current_user: Annotated[User, Depends(require_viewer)],
    db: Annotated[Session, Depends(get_db)],
    page: Annotated[int, Query(ge=1, description="Page number (1-based)")] = 1,
    size: Annotated[int, Query(ge=1, le=100, description="Items per page")] = 20,
    location_id: Annotated[int | None, Query(description="Filter by location ID")] = None,
    camera_role: Annotated[str | None, Query(description="Filter by camera role")] = None,
    stream_type: Annotated[str | None, Query(description="Filter by stream ingestion type")] = None,
    connection_status: Annotated[str | None, Query(description="Filter by connection status")] = None,
    is_active: Annotated[bool | None, Query(description="Filter by active status")] = None,
    search: Annotated[str | None, Query(description="Search by name or camera code")] = None,
) -> PaginatedResponse[CameraResponse]:
    items, total = camera_service.list_cameras(
        db=db,
        user=current_user,
        page=page,
        size=size,
        location_id=location_id,
        camera_role=camera_role,
        stream_type=stream_type,
        connection_status=connection_status,
        is_active=is_active,
        search=search,
    )

    pages = math.ceil(total / size) if total > 0 else 0

    return PaginatedResponse[CameraResponse](
        items=[CameraResponse.model_validate(c) for c in items],
        total=total,
        page=page,
        size=size,
        pages=pages,
    )


@router.post(
    "",
    response_model=CameraDetailResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Register camera",
    description="Register a new CCTV camera. Validates camera code uniqueness, location authorization, and sanitizes stream credentials.",
)
def create_camera(
    data: CameraCreate,
    current_user: Annotated[User, Depends(require_location_admin)],
    db: Annotated[Session, Depends(get_db)],
) -> CameraDetailResponse:
    camera = camera_service.create_camera(
        db=db, data=data, current_user=current_user
    )
    return camera_service.format_camera_detail(db=db, camera=camera)


@router.post(
    "/test-connection",
    response_model=CameraTestConnectionResponse,
    summary="Test camera stream connectivity before or after registration",
    description="Probes webcam, RTSP, ONVIF, DVR channel, or video file connectivity via Edge without storing plaintext credentials.",
)
async def test_camera_connection(
    payload: CameraTestConnectionRequest,
    current_user: Annotated[User, Depends(require_location_admin)],
    db: Annotated[Session, Depends(get_db)],
) -> CameraTestConnectionResponse:
    target_uri: str | None = None
    webcam_idx: int | None = payload.webcam_index

    if payload.camera_type == "webcam":
        if webcam_idx is None:
            webcam_idx = 0
    elif payload.camera_type == "dvr":
        if not payload.dvr_device_id or not payload.channel_number:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="DVR device ID and channel number are required to test a DVR/NVR channel.",
            )
        dvr = dvr_service.get_dvr_device_by_id(db=db, dvr_id=payload.dvr_device_id)
        if not dvr:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"DVR device with ID {payload.dvr_device_id} not found.",
            )
        if not has_location_access(db=db, user=current_user, location_id=dvr.location_id):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Access denied: You are not authorized for DVR location ID {dvr.location_id}.",
            )
        synthetic_channel = Camera(
            id=0,
            camera_code=f"{dvr.device_code}-CH{payload.channel_number:02d}",
            name="Probe Channel",
            location_id=dvr.location_id,
            dvr_device_id=dvr.id,
            channel_number=payload.channel_number,
            is_active=True,
        )
        try:
            resolved = resolve_dvr_channel_rtsp(
                dvr=dvr,
                channel=synthetic_channel,
                stream_type=payload.stream_variant,
            )
            target_uri = resolved.connection_uri or resolved.safe_rtsp_url
        except RTSPResolverError as e:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=str(e),
            )
    else:
        raw_url = (payload.stream_url or "").strip()
        if not raw_url and payload.stream_secret_ref:
            env_val = os.getenv(payload.stream_secret_ref.strip())
            if env_val:
                raw_url = env_val.strip()
            elif "://" in payload.stream_secret_ref or payload.camera_type == "file":
                raw_url = payload.stream_secret_ref.strip()

        if not raw_url:
            return CameraTestConnectionResponse(
                connected=False,
                edge_online=False,
                status="invalid",
                message="Provide a valid stream URL or secret reference key to test.",
            )

        if payload.username and payload.username.strip() and "://" in raw_url:
            parsed = urlparse(raw_url)
            if parsed.hostname:
                user_q = quote(payload.username.strip(), safe="")
                pass_q = quote(payload.password or "", safe="")
                netloc = f"{user_q}:{pass_q}@{parsed.hostname}"
                if parsed.port:
                    netloc = f"{netloc}:{parsed.port}"
                target_uri = urlunparse(
                    (parsed.scheme, netloc, parsed.path, parsed.params, parsed.query, parsed.fragment)
                )
        if target_uri is None:
            target_uri = raw_url

    result = await edge_bridge_service.test_connection(
        camera_type=payload.camera_type,
        stream_uri=target_uri,
        webcam_index=webcam_idx,
    )
    if result.get("safe_target") is None and target_uri:
        result["safe_target"] = sanitize_rtsp_url(target_uri)
    return CameraTestConnectionResponse.model_validate(result)


@router.get(
    "/webcam-preferences",
    response_model=WebcamPreferencesResponse,
    summary="Get webcam consent and auto-start preferences",
    description="Retrieve persisted webcam consent/auto-start state and runtime webcam capture status.",
)
async def get_webcam_preferences(
    current_user: Annotated[User, Depends(require_viewer)],
) -> WebcamPreferencesResponse:
    data = await edge_bridge_service.get_webcam_preferences()
    return WebcamPreferencesResponse.model_validate(data)


@router.post(
    "/webcam-preferences",
    response_model=WebcamPreferencesResponse,
    summary="Update webcam consent and auto-start preferences",
    description="Grant/revoke explicit webcam capture consent and configure auto-start on Edge startup.",
)
async def update_webcam_preferences(
    payload: WebcamPreferencesUpdate,
    current_user: Annotated[User, Depends(require_operator)],
) -> WebcamPreferencesResponse:
    data = await edge_bridge_service.update_webcam_preferences(
        consent_granted=payload.consent_granted,
        auto_start_enabled=payload.auto_start_enabled,
    )
    return WebcamPreferencesResponse.model_validate(data)


@router.get(
    "/{camera_id}",
    response_model=CameraDetailResponse,
    summary="Get camera details",
    description="Retrieve camera metadata and configuration details. Requires access to the camera's location.",
)
def get_camera(
    camera_id: int,
    current_user: Annotated[User, Depends(require_viewer)],
    db: Annotated[Session, Depends(get_db)],
) -> CameraDetailResponse:
    camera = camera_service.get_camera_by_id(db=db, camera_id=camera_id)
    if not camera:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Camera with ID {camera_id} not found.",
        )

    if not has_location_access(db=db, user=current_user, location_id=camera.location_id):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Access denied: You are not authorized for camera location ID {camera.location_id}.",
        )

    return camera_service.format_camera_detail(db=db, camera=camera)


@router.patch(
    "/{camera_id}",
    response_model=CameraDetailResponse,
    summary="Update camera configuration",
    description="Update camera configuration, role, status, or location. Enforces unique codes and location authorization.",
)
def update_camera(
    camera_id: int,
    data: CameraUpdate,
    current_user: Annotated[User, Depends(require_location_admin)],
    db: Annotated[Session, Depends(get_db)],
) -> CameraDetailResponse:
    camera = camera_service.get_camera_by_id(db=db, camera_id=camera_id)
    if not camera:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Camera with ID {camera_id} not found.",
        )

    updated = camera_service.update_camera(
        db=db, camera=camera, data=data, current_user=current_user
    )
    return camera_service.format_camera_detail(db=db, camera=updated)


@router.delete(
    "/{camera_id}",
    response_model=CameraResponse,
    summary="Deactivate camera",
    description="Soft-deactivate camera (sets is_active=False). Requires location_admin privileges for the camera's location.",
)
def deactivate_camera(
    camera_id: int,
    current_user: Annotated[User, Depends(require_location_admin)],
    db: Annotated[Session, Depends(get_db)],
) -> CameraResponse:
    camera = camera_service.get_camera_by_id(db=db, camera_id=camera_id)
    if not camera:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Camera with ID {camera_id} not found.",
        )

    deactivated = camera_service.deactivate_camera(
        db=db, camera=camera, current_user=current_user
    )
    return CameraResponse.model_validate(deactivated)


@router.post(
    "/{camera_id}/zones/{zone_id}",
    response_model=CameraDetailResponse,
    summary="Associate workstation zone with camera",
    description="Associate an existing workstation zone with this camera. Validates that camera and workstation zone belong to the same location.",
)
def associate_workstation_zone(
    camera_id: int,
    zone_id: int,
    current_user: Annotated[User, Depends(require_location_admin)],
    db: Annotated[Session, Depends(get_db)],
) -> CameraDetailResponse:
    camera = camera_service.get_camera_by_id(db=db, camera_id=camera_id)
    if not camera:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Camera with ID {camera_id} not found.",
        )

    camera_service.associate_workstation_zone(
        db=db, camera=camera, zone_id=zone_id, current_user=current_user
    )
    return camera_service.format_camera_detail(db=db, camera=camera)


@router.get(
    "/{camera_id}/zones",
    response_model=list[WorkstationZoneSummary],
    summary="List camera workstation zones",
    description="Retrieve all workstation zones currently linked to this camera.",
)
def list_camera_zones(
    camera_id: int,
    current_user: Annotated[User, Depends(require_viewer)],
    db: Annotated[Session, Depends(get_db)],
) -> list[WorkstationZoneSummary]:
    camera = camera_service.get_camera_by_id(db=db, camera_id=camera_id)
    if not camera:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Camera with ID {camera_id} not found.",
        )

    if not has_location_access(db=db, user=current_user, location_id=camera.location_id):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Access denied: You are not authorized for camera location ID {camera.location_id}.",
        )

    return [WorkstationZoneSummary.model_validate(z) for z in camera.workstation_zones]


@router.post(
    "/heartbeat/batch",
    status_code=status.HTTP_200_OK,
    summary="Batch update camera connectivity heartbeats",
    description="Receive batched camera heartbeat telemetry from Edge Ingestion Service and update PostgreSQL connection statuses.",
)
def batch_camera_heartbeat(
    batch_data: CameraHeartbeatBatch,
    current_user: Annotated[User, Depends(require_operator)],
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, int]:
    updated_count = camera_service.record_batch_heartbeats(db=db, batch_data=batch_data)
    return {"updated": updated_count}


@router.post(
    "/{camera_id}/heartbeat",
    response_model=CameraResponse,
    summary="Update camera connectivity heartbeat",
    description="Receive connection state and telemetry from Edge Ingestion Service, updating connection status and heartbeat timestamp.",
)
def camera_heartbeat(
    camera_id: int,
    heartbeat_data: CameraHeartbeat,
    current_user: Annotated[User, Depends(require_operator)],
    db: Annotated[Session, Depends(get_db)],
) -> CameraResponse:
    camera = camera_service.get_camera_by_id(db=db, camera_id=camera_id)
    if not camera:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Camera with ID {camera_id} not found.",
        )
    updated = camera_service.record_camera_heartbeat(
        db=db, camera_id=camera_id, heartbeat_data=heartbeat_data
    )
    return CameraResponse.model_validate(updated)


@router.get(
    "/{camera_id}/snapshot",
    summary="Retrieve live JPEG camera snapshot",
    description="Fetch a fresh decoded JPEG frame from the Edge Ingestion Service buffer. Enforces location RBAC and verifies active status without opening a duplicate RTSP connection.",
    responses={
        200: {"content": {"image/jpeg": {}}, "description": "Fresh camera JPEG snapshot"},
        400: {"description": "Camera is deactivated"},
        403: {"description": "Location access denied"},
        404: {"description": "Camera not found"},
        503: {"description": "Camera stream is offline or edge service is unreachable"},
    },
)
async def get_camera_snapshot(
    camera_id: int,
    current_user: Annotated[User, Depends(require_viewer)],
    db: Annotated[Session, Depends(get_db)],
    quality: Annotated[int, Query(ge=30, le=100, description="JPEG compression quality")] = 80,
    max_age: Annotated[float, Query(ge=0.5, le=30.0, description="Max frame age in seconds")] = 5.0,
):
    camera = camera_service.get_camera_by_id(db=db, camera_id=camera_id)
    if not camera:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Camera with ID {camera_id} not found.",
        )

    if not has_location_access(db=db, user=current_user, location_id=camera.location_id):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Access denied: You are not authorized for camera location ID {camera.location_id}.",
        )

    if not camera.is_active:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Camera '{camera.camera_code}' is deactivated. Activate camera to retrieve snapshots.",
        )

    jpeg_bytes, headers = await edge_bridge_service.get_snapshot(
        camera_id=camera_id,
        quality=quality,
        max_age=max_age,
    )

    return Response(content=jpeg_bytes, media_type="image/jpeg", headers=headers)


@router.get(
    "/{camera_id}/stream",
    summary="Live MJPEG video stream",
    description="Streams multipart/x-mixed-replace JPEG frames directly from the Edge Ingestion Service. Reuses decoded RTSP worker frames without duplicating connections.",
    responses={
        200: {"content": {"multipart/x-mixed-replace; boundary=frame": {}}, "description": "MJPEG video stream"},
        400: {"description": "Camera is deactivated"},
        403: {"description": "Location access denied"},
        404: {"description": "Camera not found"},
        429: {"description": "Maximum concurrent stream viewers exceeded"},
        503: {"description": "Camera stream is offline or edge service unreachable"},
    },
)
async def get_camera_stream(
    camera_id: int,
    current_user: Annotated[User, Depends(require_viewer)],
    db: Annotated[Session, Depends(get_db)],
    fps: Annotated[int, Query(ge=1, le=30, description="Target frame rate")] = 15,
    quality: Annotated[int, Query(ge=30, le=95, description="JPEG quality")] = 75,
    max_frames: Annotated[int | None, Query(ge=1, description="Optional max frames limit")] = None,
):
    camera = camera_service.get_camera_by_id(db=db, camera_id=camera_id)
    if not camera:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Camera with ID {camera_id} not found.",
        )

    if not has_location_access(db=db, user=current_user, location_id=camera.location_id):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Access denied: You are not authorized for camera location ID {camera.location_id}.",
        )

    if not camera.is_active:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Camera '{camera.camera_code}' is deactivated. Activate camera to view live stream.",
        )

    headers = {
        "Cache-Control": "no-cache, no-store, must-revalidate",
        "Pragma": "no-cache",
        "X-Camera-ID": str(camera.id),
        "X-Camera-Code": camera.camera_code,
    }

    return StreamingResponse(
        edge_bridge_service.stream_mjpeg(camera_id=camera_id, fps=fps, quality=quality, max_frames=max_frames),
        media_type="multipart/x-mixed-replace; boundary=frame",
        headers=headers,
    )


@router.post(
    "/{camera_id}/start",
    response_model=CameraControlResponse,
    summary="Start live capture for camera",
    description="Start Edge capture worker for the specified camera (requires explicit consent for webcams).",
)
async def start_camera_capture(
    camera_id: int,
    current_user: Annotated[User, Depends(require_operator)],
    db: Annotated[Session, Depends(get_db)],
    payload: CameraStartRequest | None = None,
) -> CameraControlResponse:
    camera = camera_service.get_camera_by_id(db=db, camera_id=camera_id)
    if not camera:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Camera with ID {camera_id} not found.",
        )
    if not has_location_access(db=db, user=current_user, location_id=camera.location_id):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Access denied: You are not authorized for camera location ID {camera.location_id}.",
        )
    if not camera.is_active:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Camera '{camera.camera_code}' is deactivated.",
        )

    res = await edge_bridge_service.start_camera(
        camera_id=camera_id,
        grant_consent=bool(payload.grant_consent) if payload else False,
        stream_uri=payload.stream_uri if payload else None,
    )
    edge_status = res.get("connection_status")
    if edge_status in ("online", "offline", "degraded"):
        camera_service.record_camera_heartbeat(
            db=db,
            camera_id=camera_id,
            heartbeat_data=CameraHeartbeat(
                connection_status=edge_status,
                last_error=res.get("last_error"),
            ),
        )
    return CameraControlResponse.model_validate(res)


@router.post(
    "/{camera_id}/stop",
    response_model=CameraControlResponse,
    summary="Stop live capture for camera",
    description="Immediately stop Edge capture worker and release hardware capture resources.",
)
async def stop_camera_capture(
    camera_id: int,
    current_user: Annotated[User, Depends(require_operator)],
    db: Annotated[Session, Depends(get_db)],
) -> CameraControlResponse:
    camera = camera_service.get_camera_by_id(db=db, camera_id=camera_id)
    if not camera:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Camera with ID {camera_id} not found.",
        )
    if not has_location_access(db=db, user=current_user, location_id=camera.location_id):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Access denied: You are not authorized for camera location ID {camera.location_id}.",
        )

    res = await edge_bridge_service.stop_camera(camera_id=camera_id)
    camera_service.record_camera_heartbeat(
        db=db,
        camera_id=camera_id,
        heartbeat_data=CameraHeartbeat(connection_status="offline", last_error="Stopped by operator"),
    )
    return CameraControlResponse.model_validate(res)


