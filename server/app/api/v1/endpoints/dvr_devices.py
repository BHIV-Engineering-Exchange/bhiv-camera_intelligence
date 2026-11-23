import math
from typing import Annotated
from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlalchemy.orm import Session

from app.database.session import get_db
from app.models.user import User
from app.models.camera import Camera
from app.schemas.dvr_device import (
    DVRDeviceCreate,
    DVRDeviceUpdate,
    DVRDeviceStatusUpdate,
    DVRDeviceResponse,
    DVRChannelCreate,
    DVRChannelUpdate,
    DVRChannelResponse,
    DVRChannelRTSPConfigResponse,
)
from app.schemas.common import PaginatedResponse
from app.api.deps import (
    require_viewer,
    require_location_admin,
    has_location_access,
)
from app.services import dvr_service
from app.services.rtsp_resolver import (
    resolve_dvr_channel_rtsp,
    RTSPConfigurationError,
    RTSPResolverError,
    CredentialResolutionError,
)

router = APIRouter()


@router.get(
    "",
    response_model=PaginatedResponse[DVRDeviceResponse],
    summary="List accessible DVR/NVR devices with pagination and filters",
    description="Retrieve paginated DVR/NVR device inventory within accessible locations. Supports filtering by location, vendor profile, active status, and text search.",
)
def list_dvr_devices(
    current_user: Annotated[User, Depends(require_viewer)],
    db: Annotated[Session, Depends(get_db)],
    page: Annotated[int, Query(ge=1, description="Page number (1-based)")] = 1,
    size: Annotated[int, Query(ge=1, le=100, description="Items per page")] = 20,
    location_id: Annotated[int | None, Query(description="Filter by location ID")] = None,
    vendor_profile: Annotated[str | None, Query(description="Filter by vendor dialect profile")] = None,
    is_active: Annotated[bool | None, Query(description="Filter by active status")] = None,
    search: Annotated[str | None, Query(description="Search by name, device code, or host IP")] = None,
) -> PaginatedResponse[DVRDeviceResponse]:
    items, total = dvr_service.list_dvr_devices(
        db=db,
        user=current_user,
        page=page,
        size=size,
        location_id=location_id,
        vendor_profile=vendor_profile,
        is_active=is_active,
        search=search,
    )

    pages = math.ceil(total / size) if total > 0 else 0

    return PaginatedResponse[DVRDeviceResponse](
        items=[dvr_service.format_dvr_device(db=db, dvr=d) for d in items],
        total=total,
        page=page,
        size=size,
        pages=pages,
    )


@router.post(
    "",
    response_model=DVRDeviceResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Register DVR/NVR device",
    description="Register a new physical DVR/NVR device. Enforces device code uniqueness, location authorization, and sanitizes credential references.",
)
def create_dvr_device(
    data: DVRDeviceCreate,
    current_user: Annotated[User, Depends(require_location_admin)],
    db: Annotated[Session, Depends(get_db)],
) -> DVRDeviceResponse:
    dvr = dvr_service.create_dvr_device(db=db, data=data, current_user=current_user)
    return dvr_service.format_dvr_device(db=db, dvr=dvr)


@router.get(
    "/{dvr_id}",
    response_model=DVRDeviceResponse,
    summary="Get DVR/NVR device details",
    description="Retrieve DVR/NVR device configuration and metadata. Requires access to the device's location.",
)
def get_dvr_device(
    dvr_id: int,
    current_user: Annotated[User, Depends(require_viewer)],
    db: Annotated[Session, Depends(get_db)],
) -> DVRDeviceResponse:
    dvr = dvr_service.get_dvr_device_by_id(db=db, dvr_id=dvr_id)
    if not dvr:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"DVR device with ID {dvr_id} not found.",
        )

    if not has_location_access(db=db, user=current_user, location_id=dvr.location_id):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Access denied: You are not authorized for DVR device location ID {dvr.location_id}.",
        )

    return dvr_service.format_dvr_device(db=db, dvr=dvr)


@router.patch(
    "/{dvr_id}",
    response_model=DVRDeviceResponse,
    summary="Update DVR/NVR device configuration",
    description="Update DVR/NVR device properties, name, host, ports, or location. Enforces unique codes and location authorization.",
)
def update_dvr_device(
    dvr_id: int,
    data: DVRDeviceUpdate,
    current_user: Annotated[User, Depends(require_location_admin)],
    db: Annotated[Session, Depends(get_db)],
) -> DVRDeviceResponse:
    dvr = dvr_service.get_dvr_device_by_id(db=db, dvr_id=dvr_id)
    if not dvr:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"DVR device with ID {dvr_id} not found.",
        )

    updated = dvr_service.update_dvr_device(
        db=db, dvr=dvr, data=data, current_user=current_user
    )
    return dvr_service.format_dvr_device(db=db, dvr=updated)


@router.patch(
    "/{dvr_id}/status",
    response_model=DVRDeviceResponse,
    summary="Activate or deactivate DVR/NVR device",
    description="Change the active operational status of a DVR/NVR device.",
)
def set_dvr_device_status(
    dvr_id: int,
    data: DVRDeviceStatusUpdate,
    current_user: Annotated[User, Depends(require_location_admin)],
    db: Annotated[Session, Depends(get_db)],
) -> DVRDeviceResponse:
    dvr = dvr_service.get_dvr_device_by_id(db=db, dvr_id=dvr_id)
    if not dvr:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"DVR device with ID {dvr_id} not found.",
        )

    updated = dvr_service.set_dvr_device_active(
        db=db, dvr=dvr, is_active=data.is_active, current_user=current_user
    )
    return dvr_service.format_dvr_device(db=db, dvr=updated)


@router.delete(
    "/{dvr_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Safely delete DVR/NVR device",
    description="Safely delete a DVR/NVR device. Forbids deletion (HTTP 409) if camera channels are associated.",
)
def delete_dvr_device(
    dvr_id: int,
    current_user: Annotated[User, Depends(require_location_admin)],
    db: Annotated[Session, Depends(get_db)],
) -> Response:
    dvr = dvr_service.get_dvr_device_by_id(db=db, dvr_id=dvr_id)
    if not dvr:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"DVR device with ID {dvr_id} not found.",
        )

    dvr_service.delete_dvr_device(db=db, dvr=dvr, current_user=current_user)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# -----------------------------------------------------------------------------
# DVR Channel Management Endpoints
# -----------------------------------------------------------------------------

@router.post(
    "/{dvr_id}/channels",
    response_model=DVRChannelResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Add channel to DVR/NVR device",
    description="Register an individual camera channel for a DVR/NVR device. Enforces channel bounds, uniqueness, and location alignment.",
)
def create_dvr_channel(
    dvr_id: int,
    data: DVRChannelCreate,
    current_user: Annotated[User, Depends(require_location_admin)],
    db: Annotated[Session, Depends(get_db)],
) -> DVRChannelResponse:
    camera = dvr_service.create_dvr_channel(
        db=db, dvr_id=dvr_id, data=data, current_user=current_user
    )
    return dvr_service.format_dvr_channel(db=db, camera=camera)


@router.get(
    "/{dvr_id}/channels",
    response_model=list[DVRChannelResponse],
    summary="List channels for a DVR/NVR device",
    description="Retrieve all camera channels mapped to the specified DVR/NVR device.",
)
def list_dvr_channels(
    dvr_id: int,
    current_user: Annotated[User, Depends(require_viewer)],
    db: Annotated[Session, Depends(get_db)],
    is_active: Annotated[bool | None, Query(description="Filter by active status")] = None,
) -> list[DVRChannelResponse]:
    channels = dvr_service.list_dvr_channels(
        db=db, dvr_id=dvr_id, current_user=current_user, is_active=is_active
    )
    return [dvr_service.format_dvr_channel(db=db, camera=c) for c in channels]


@router.get(
    "/{dvr_id}/channels/{channel_id}",
    response_model=DVRChannelResponse,
    summary="Get DVR channel details",
    description="Retrieve details for a specific camera channel belonging to the DVR/NVR device.",
)
def get_dvr_channel(
    dvr_id: int,
    channel_id: int,
    current_user: Annotated[User, Depends(require_viewer)],
    db: Annotated[Session, Depends(get_db)],
) -> DVRChannelResponse:
    camera = dvr_service.get_dvr_channel(
        db=db, dvr_id=dvr_id, channel_id=channel_id, current_user=current_user
    )
    return dvr_service.format_dvr_channel(db=db, camera=camera)


@router.patch(
    "/{dvr_id}/channels/{channel_id}",
    response_model=DVRChannelResponse,
    summary="Update DVR channel",
    description="Update channel properties (name, role, status, channel number). Prevents unauthorized location or parent DVR changes.",
)
def update_dvr_channel(
    dvr_id: int,
    channel_id: int,
    data: DVRChannelUpdate,
    current_user: Annotated[User, Depends(require_location_admin)],
    db: Annotated[Session, Depends(get_db)],
) -> DVRChannelResponse:
    camera = dvr_service.update_dvr_channel(
        db=db, dvr_id=dvr_id, channel_id=channel_id, data=data, current_user=current_user
    )
    return dvr_service.format_dvr_channel(db=db, camera=camera)


@router.delete(
    "/{dvr_id}/channels/{channel_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Safely delete DVR channel",
    description="Safely delete an unreferenced DVR channel camera. Returns HTTP 409 Conflict if historical dependencies exist.",
)
def delete_dvr_channel(
    dvr_id: int,
    channel_id: int,
    current_user: Annotated[User, Depends(require_location_admin)],
    db: Annotated[Session, Depends(get_db)],
) -> Response:
    dvr_service.delete_dvr_channel(
        db=db, dvr_id=dvr_id, channel_id=channel_id, current_user=current_user
    )
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get(
    "/{dvr_id}/channels/{channel_id}/rtsp-config",
    response_model=DVRChannelRTSPConfigResponse,
    summary="Resolve RTSP stream configuration for DVR channel",
    description="Resolve safe RTSP URL and vendor-specific stream configuration for a specific DVR camera channel without exposing credentials.",
)
def get_dvr_channel_rtsp_config(
    dvr_id: int,
    channel_id: int,
    current_user: Annotated[User, Depends(require_viewer)],
    db: Annotated[Session, Depends(get_db)],
    stream_type: Annotated[str, Query(pattern="^(mainstream|substream)$", description="Stream type: mainstream or substream")] = "mainstream",
) -> DVRChannelRTSPConfigResponse:
    # 1. Verify DVR exists
    dvr = dvr_service.get_dvr_device_by_id(db=db, dvr_id=dvr_id)
    if not dvr:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"DVR device with ID {dvr_id} not found.",
        )

    # 2. Location authorization check
    if not has_location_access(db=db, user=current_user, location_id=dvr.location_id):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Access denied: You are not authorized for DVR device location ID {dvr.location_id}.",
        )

    # 3. Verify channel exists
    camera = db.query(Camera).filter(Camera.id == channel_id).first()
    if not camera:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Camera with ID {channel_id} not found.",
        )

    # 4. Verify channel belongs to this DVR
    if camera.dvr_device_id != dvr.id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Camera with ID {channel_id} does not belong to DVR device ID {dvr.id}.",
        )

    # 5. Verify active statuses
    if not dvr.is_active:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"DVR device '{dvr.device_code}' is inactive.",
        )
    if not camera.is_active:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Camera channel '{camera.camera_code}' is inactive.",
        )

    # 6. Resolve RTSP stream configuration
    try:
        resolved = resolve_dvr_channel_rtsp(
            dvr=dvr,
            channel=camera,
            stream_type=stream_type,
        )
    except (RTSPConfigurationError, RTSPResolverError, CredentialResolutionError) as e:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(e),
        )

    return DVRChannelRTSPConfigResponse(
        dvr_id=resolved.dvr_id,
        channel_id=resolved.channel_id,
        camera_code=resolved.camera_code,
        channel_number=resolved.channel_number,
        stream_type=resolved.stream_type,
        vendor_profile=resolved.vendor_profile,
        host=resolved.host,
        rtsp_port=resolved.rtsp_port,
        rtsp_path=resolved.rtsp_path,
        safe_rtsp_url=resolved.safe_rtsp_url,
        substream_available=resolved.substream_available,
        has_credential_configured=resolved.has_credential_configured,
        is_active=resolved.is_active,
    )
