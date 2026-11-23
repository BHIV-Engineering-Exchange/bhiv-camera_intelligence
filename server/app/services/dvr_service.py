import logging
from sqlalchemy import func, or_
from sqlalchemy.orm import Session
from fastapi import HTTPException, status

from app.models.dvr_device import DVRDevice
from app.models.camera import Camera
from app.models.location import Location
from app.models.user import User, user_locations
from app.models.workstation_zone import WorkstationZone
from app.models.detection_event import DetectionEvent
from app.models.alert import Alert
from app.models.presence_session import PresenceSession
from app.models.guest_visit import GuestVisit
from app.schemas.dvr_device import (
    DVRDeviceCreate,
    DVRDeviceUpdate,
    DVRDeviceResponse,
    DVRChannelCreate,
    DVRChannelUpdate,
    DVRChannelResponse,
)
from app.core.permissions import SystemRole, has_minimum_role
from app.api.deps import has_location_access

logger = logging.getLogger(__name__)


def list_dvr_devices(
    db: Session,
    user: User,
    page: int = 1,
    size: int = 20,
    location_id: int | None = None,
    vendor_profile: str | None = None,
    is_active: bool | None = None,
    search: str | None = None,
) -> tuple[list[DVRDevice], int]:
    """
    List DVR/NVR devices accessible to the current user with pagination and filters.
    - Scoping: super_admin has global view; other roles can only see devices in assigned locations.
    - Filters: location_id, vendor_profile, is_active, and search.
    """
    query = db.query(DVRDevice)

    # 1. Location-based authorization & filter
    if location_id is not None:
        if not has_location_access(db=db, user=user, location_id=location_id):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Access denied: You are not authorized for location ID {location_id}.",
            )
        query = query.filter(DVRDevice.location_id == location_id)
    else:
        if user.system_role != SystemRole.SUPER_ADMIN.value:
            accessible_location_ids = [
                row[0]
                for row in db.query(user_locations.c.location_id)
                .filter(user_locations.c.user_id == user.id)
                .all()
            ]
            query = query.filter(DVRDevice.location_id.in_(accessible_location_ids))

    # 2. Vendor profile filter
    if vendor_profile is not None:
        query = query.filter(DVRDevice.vendor_profile == vendor_profile)

    # 3. Active status filter
    if is_active is not None:
        query = query.filter(DVRDevice.is_active == is_active)

    # 4. Search filter (name, device_code, or host)
    if search and search.strip():
        term = f"%{search.strip()}%"
        query = query.filter(
            or_(
                DVRDevice.name.ilike(term),
                DVRDevice.device_code.ilike(term),
                DVRDevice.host.ilike(term),
            )
        )

    total = query.count()
    offset = (page - 1) * size
    items = (
        query.order_by(DVRDevice.created_at.desc(), DVRDevice.id.desc())
        .offset(offset)
        .limit(size)
        .all()
    )

    return items, total


def get_dvr_device_by_id(db: Session, dvr_id: int) -> DVRDevice | None:
    """Retrieve DVR device by primary key."""
    return db.query(DVRDevice).filter(DVRDevice.id == dvr_id).first()


def get_dvr_device_by_code(db: Session, device_code: str) -> DVRDevice | None:
    """Retrieve DVR device by unique code (case-insensitive)."""
    return (
        db.query(DVRDevice)
        .filter(func.lower(DVRDevice.device_code) == device_code.strip().lower())
        .first()
    )


def format_dvr_device(db: Session, dvr: DVRDevice) -> DVRDeviceResponse:
    """Format DVRDevice into safe public DVRDeviceResponse (excluding secrets)."""
    camera_count = (
        db.query(func.count(Camera.id))
        .filter(Camera.dvr_device_id == dvr.id)
        .scalar()
        or 0
    )

    return DVRDeviceResponse(
        id=dvr.id,
        location_id=dvr.location_id,
        device_code=dvr.device_code,
        name=dvr.name,
        vendor_profile=dvr.vendor_profile,
        host=dvr.host,
        rtsp_port=dvr.rtsp_port,
        http_port=dvr.http_port,
        rtsp_path_template=dvr.rtsp_path_template,
        channel_count=dvr.channel_count,
        substream_enabled=dvr.substream_enabled,
        is_active=dvr.is_active,
        created_at=dvr.created_at,
        updated_at=dvr.updated_at,
        location_name=dvr.location.name if dvr.location else None,
        camera_count=camera_count,
    )


def create_dvr_device(
    db: Session,
    data: DVRDeviceCreate,
    current_user: User,
) -> DVRDevice:
    """
    Create a new DVR/NVR device record with strict validation:
    - Validates caller role (location_admin or higher).
    - Validates location existence.
    - Validates caller location access.
    - Enforces uniqueness of device_code.
    - Sanitizes credential references (never stores plaintext passwords).
    """
    if not has_minimum_role(current_user.system_role, SystemRole.LOCATION_ADMIN.value):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Location administrative privileges required to create DVR devices.",
        )

    # 1. Verify location exists
    location = db.query(Location).filter(Location.id == data.location_id).first()
    if not location:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Location with ID {data.location_id} not found.",
        )

    # 2. Check location authorization
    if not has_location_access(db=db, user=current_user, location_id=data.location_id):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Access denied: You are not authorized to create DVR devices in location ID {data.location_id}.",
        )

    # 3. Check unique device_code
    clean_code = data.device_code.strip()
    existing = (
        db.query(DVRDevice)
        .filter(func.lower(DVRDevice.device_code) == clean_code.lower())
        .first()
    )
    if existing:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"DVR device code '{clean_code}' is already assigned to another device.",
        )

    dvr = DVRDevice(
        location_id=data.location_id,
        device_code=clean_code,
        name=data.name.strip(),
        vendor_profile=data.vendor_profile,
        host=data.host.strip(),
        rtsp_port=data.rtsp_port,
        http_port=data.http_port,
        credential_secret_ref=data.credential_secret_ref,
        rtsp_path_template=data.rtsp_path_template,
        channel_count=data.channel_count,
        substream_enabled=data.substream_enabled,
        is_active=data.is_active,
    )
    db.add(dvr)
    db.commit()
    db.refresh(dvr)
    logger.info(
        "Created DVR device '%s' (code=%s, location_id=%d, id=%d, channels=%d, has_secret_ref=%s)",
        dvr.name,
        dvr.device_code,
        dvr.location_id,
        dvr.id,
        dvr.channel_count,
        bool(dvr.credential_secret_ref),
    )
    return dvr


def update_dvr_device(
    db: Session,
    dvr: DVRDevice,
    data: DVRDeviceUpdate,
    current_user: User,
) -> DVRDevice:
    """
    Update DVR device configuration:
    - Enforces location authorization for current and target location.
    - Enforces uniqueness if device_code is modified.
    - Validates camera channel consistency if moving DVR between locations.
    """
    if not has_minimum_role(current_user.system_role, SystemRole.LOCATION_ADMIN.value):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Location administrative privileges required to update DVR devices.",
        )

    # 1. Verify caller access to DVR's current location
    if not has_location_access(db=db, user=current_user, location_id=dvr.location_id):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Access denied: You are not authorized to update DVR devices at location ID {dvr.location_id}.",
        )

    # 2. Validate device_code uniqueness if modified
    if data.device_code is not None:
        clean_code = data.device_code.strip()
        if clean_code.lower() != dvr.device_code.lower():
            existing = (
                db.query(DVRDevice)
                .filter(
                    func.lower(DVRDevice.device_code) == clean_code.lower(),
                    DVRDevice.id != dvr.id,
                )
                .first()
            )
            if existing:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail=f"DVR device code '{clean_code}' is already assigned to another device.",
                )
            dvr.device_code = clean_code

    # 3. Validate location transfer if modified
    if data.location_id is not None and data.location_id != dvr.location_id:
        target_loc = db.query(Location).filter(Location.id == data.location_id).first()
        if not target_loc:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Location with ID {data.location_id} not found.",
            )
        if not has_location_access(db=db, user=current_user, location_id=data.location_id):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Access denied: You are not authorized for new location ID {data.location_id}.",
            )
        # Check attached camera consistency
        cam_count = (
            db.query(func.count(Camera.id))
            .filter(Camera.dvr_device_id == dvr.id)
            .scalar()
            or 0
        )
        if cam_count > 0:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=(
                    f"Cannot move DVR device to a different location while {cam_count} "
                    "camera channel(s) are associated. Reassign or remove cameras first."
                ),
            )
        dvr.location_id = data.location_id

    # 4. Partial updates on remaining fields
    if data.name is not None:
        dvr.name = data.name.strip()

    if data.vendor_profile is not None:
        dvr.vendor_profile = data.vendor_profile

    if data.host is not None:
        dvr.host = data.host.strip()

    if data.rtsp_port is not None:
        dvr.rtsp_port = data.rtsp_port

    if data.http_port is not None:
        dvr.http_port = data.http_port

    if data.credential_secret_ref is not None:
        dvr.credential_secret_ref = data.credential_secret_ref

    if data.rtsp_path_template is not None:
        dvr.rtsp_path_template = data.rtsp_path_template

    if data.channel_count is not None:
        dvr.channel_count = data.channel_count

    if data.substream_enabled is not None:
        dvr.substream_enabled = data.substream_enabled

    if data.is_active is not None:
        dvr.is_active = data.is_active

    db.commit()
    db.refresh(dvr)
    logger.info("Updated DVR device '%s' (ID %d)", dvr.device_code, dvr.id)
    return dvr


def set_dvr_device_active(
    db: Session,
    dvr: DVRDevice,
    is_active: bool,
    current_user: User,
) -> DVRDevice:
    """Activate or deactivate a DVR device."""
    if not has_minimum_role(current_user.system_role, SystemRole.LOCATION_ADMIN.value):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Location administrative privileges required to change DVR device status.",
        )

    if not has_location_access(db=db, user=current_user, location_id=dvr.location_id):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Access denied: You are not authorized for DVR device at location ID {dvr.location_id}.",
        )

    dvr.is_active = is_active
    db.commit()
    db.refresh(dvr)
    logger.info(
        "%s DVR device '%s' (ID %d)",
        "Activated" if is_active else "Deactivated",
        dvr.device_code,
        dvr.id,
    )
    return dvr


def delete_dvr_device(
    db: Session,
    dvr: DVRDevice,
    current_user: User,
) -> None:
    """
    Safely delete a DVR device.
    Strictly forbids deletion if associated camera channels exist (returns HTTP 409 Conflict).
    """
    if not has_minimum_role(current_user.system_role, SystemRole.LOCATION_ADMIN.value):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Location administrative privileges required to delete DVR devices.",
        )

    if not has_location_access(db=db, user=current_user, location_id=dvr.location_id):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Access denied: You are not authorized for DVR device at location ID {dvr.location_id}.",
        )

    # Check for child cameras referencing this DVR
    cam_count = (
        db.query(func.count(Camera.id))
        .filter(Camera.dvr_device_id == dvr.id)
        .scalar()
        or 0
    )
    if cam_count > 0:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                f"Cannot delete DVR device '{dvr.device_code}' because it has {cam_count} "
                "associated camera channel(s). Deactivate the device instead or reassign/remove associated cameras first."
            ),
        )

    dvr_code = dvr.device_code
    dvr_id = dvr.id
    db.delete(dvr)
    db.commit()
    logger.info("Deleted DVR device '%s' (ID %d)", dvr_code, dvr_id)


# -----------------------------------------------------------------------------
# DVR Channel Management Services
# -----------------------------------------------------------------------------

def format_dvr_channel(db: Session, camera: Camera) -> DVRChannelResponse:
    """Format Camera into safe DVRChannelResponse with dependency counts."""
    zone_count = (
        db.query(func.count(WorkstationZone.id))
        .filter(WorkstationZone.camera_id == camera.id)
        .scalar()
        or 0
    )
    event_count = (
        db.query(func.count(DetectionEvent.id))
        .filter(DetectionEvent.camera_id == camera.id)
        .scalar()
        or 0
    )
    alert_count = (
        db.query(func.count(Alert.id))
        .filter(Alert.camera_id == camera.id)
        .scalar()
        or 0
    )

    return DVRChannelResponse(
        id=camera.id,
        camera_code=camera.camera_code,
        name=camera.name,
        location_id=camera.location_id,
        dvr_device_id=camera.dvr_device_id,
        channel_number=camera.channel_number,
        camera_role=camera.camera_role,
        stream_type=camera.stream_type,
        stream_secret_ref=camera.stream_secret_ref,
        connection_status=camera.connection_status,
        last_heartbeat_at=camera.last_heartbeat_at,
        is_active=camera.is_active,
        created_at=camera.created_at,
        updated_at=camera.updated_at,
        location_name=camera.location.name if camera.location else None,
        dvr_device_code=camera.dvr_device.device_code if camera.dvr_device else None,
        dvr_device_name=camera.dvr_device.name if camera.dvr_device else None,
        workstation_zone_count=zone_count,
        detection_event_count=event_count,
        alert_count=alert_count,
    )


def create_dvr_channel(
    db: Session,
    dvr_id: int,
    data: DVRChannelCreate,
    current_user: User,
) -> Camera:
    """
    Create an individual camera channel belonging to a registered DVR/NVR device.
    - Requires location_admin privileges or higher.
    - Verifies parent DVR device exists and is active.
    - Verifies user has access to parent DVR device's location.
    - Enforces channel_number within 1 and dvr.channel_count.
    - Rejects duplicate channel numbers on the same DVR.
    - Aligns channel location with DVR location (rejects differing location_id).
    - Generates or validates unique camera_code.
    """
    if not has_minimum_role(current_user.system_role, SystemRole.LOCATION_ADMIN.value):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Location administrative privileges required to create DVR channels.",
        )

    # 1. Verify parent DVR exists
    dvr = db.query(DVRDevice).filter(DVRDevice.id == dvr_id).first()
    if not dvr:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"DVR device with ID {dvr_id} not found.",
        )

    # 2. Check location authorization
    if not has_location_access(db=db, user=current_user, location_id=dvr.location_id):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Access denied: You are not authorized for DVR device location ID {dvr.location_id}.",
        )

    # 3. Verify DVR is active
    if not dvr.is_active:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Cannot add channels to inactive DVR device '{dvr.device_code}'. Activate the device first.",
        )

    # 4. Validate channel number bounds against DVR configuration
    if data.channel_number < 1 or data.channel_number > dvr.channel_count:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                f"Channel number {data.channel_number} is invalid. "
                f"Must be between 1 and {dvr.channel_count} for DVR '{dvr.device_code}'."
            ),
        )

    # 5. Check duplicate channel on this DVR
    existing_channel = (
        db.query(Camera)
        .filter(
            Camera.dvr_device_id == dvr.id,
            Camera.channel_number == data.channel_number,
        )
        .first()
    )
    if existing_channel:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                f"Channel number {data.channel_number} is already assigned on "
                f"DVR device '{dvr.device_code}' (Camera ID {existing_channel.id})."
            ),
        )

    # 6. Reject mismatched location_id if specified
    if data.location_id is not None and data.location_id != dvr.location_id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                f"Channel location ID ({data.location_id}) does not match parent DVR device "
                f"location ID ({dvr.location_id}). Channels must reside in the parent DVR's location."
            ),
        )

    # 7. Generate or validate camera_code
    if data.camera_code and data.camera_code.strip():
        clean_code = data.camera_code.strip()
        code_conflict = (
            db.query(Camera)
            .filter(func.lower(Camera.camera_code) == clean_code.lower())
            .first()
        )
        if code_conflict:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Camera code '{clean_code}' is already assigned to another camera.",
            )
    else:
        # Auto-generate following conventions: {dvr_code}-CH{channel:02d}
        base_code = f"{dvr.device_code}-CH{data.channel_number:02d}"
        candidate_code = base_code
        counter = 1
        while (
            db.query(Camera)
            .filter(func.lower(Camera.camera_code) == candidate_code.lower())
            .first()
        ):
            candidate_code = f"{base_code}-{counter}"
            counter += 1
        clean_code = candidate_code

    clean_name = data.name.strip()
    if not clean_name:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Camera name cannot be empty.",
        )

    camera = Camera(
        name=clean_name,
        camera_code=clean_code,
        location_id=dvr.location_id,
        dvr_device_id=dvr.id,
        channel_number=data.channel_number,
        camera_role=data.camera_role,
        stream_type=data.stream_type,
        stream_secret_ref=data.stream_secret_ref or dvr.credential_secret_ref,
        connection_status=data.connection_status,
        is_active=data.is_active,
    )
    db.add(camera)
    db.commit()
    db.refresh(camera)
    logger.info(
        "Created DVR channel camera '%s' (code=%s, dvr_id=%d, ch=%d, camera_id=%d)",
        camera.name,
        camera.camera_code,
        dvr.id,
        camera.channel_number,
        camera.id,
    )
    return camera


def list_dvr_channels(
    db: Session,
    dvr_id: int,
    current_user: User,
    is_active: bool | None = None,
) -> list[Camera]:
    """
    List all camera channels mapped to a specific DVR/NVR device.
    - Requires viewer privileges or higher.
    - Verifies parent DVR device exists.
    - Verifies user has access to parent DVR device's location.
    - Returns channels ordered by channel_number ascending.
    """
    # 1. Verify DVR exists
    dvr = db.query(DVRDevice).filter(DVRDevice.id == dvr_id).first()
    if not dvr:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"DVR device with ID {dvr_id} not found.",
        )

    # 2. Location authorization
    if not has_location_access(db=db, user=current_user, location_id=dvr.location_id):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Access denied: You are not authorized for DVR device location ID {dvr.location_id}.",
        )

    query = db.query(Camera).filter(Camera.dvr_device_id == dvr.id)
    if is_active is not None:
        query = query.filter(Camera.is_active == is_active)

    return query.order_by(Camera.channel_number.asc(), Camera.id.asc()).all()


def get_dvr_channel(
    db: Session,
    dvr_id: int,
    channel_id: int,
    current_user: User,
) -> Camera:
    """
    Retrieve details for an individual camera channel belonging to a DVR device.
    - Verifies parent DVR device exists (404 if not).
    - Verifies user has access to DVR location (403 if unauthorized).
    - Verifies camera exists and belongs to specified DVR (404 if not found or belongs to another DVR).
    """
    # 1. Verify DVR exists
    dvr = db.query(DVRDevice).filter(DVRDevice.id == dvr_id).first()
    if not dvr:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"DVR device with ID {dvr_id} not found.",
        )

    # 2. Location authorization
    if not has_location_access(db=db, user=current_user, location_id=dvr.location_id):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Access denied: You are not authorized for DVR device location ID {dvr.location_id}.",
        )

    # 3. Retrieve channel camera
    camera = db.query(Camera).filter(Camera.id == channel_id).first()
    if not camera or camera.dvr_device_id != dvr.id:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Channel camera with ID {channel_id} not found on DVR device ID {dvr_id}.",
        )

    return camera


def update_dvr_channel(
    db: Session,
    dvr_id: int,
    channel_id: int,
    data: DVRChannelUpdate,
    current_user: User,
) -> Camera:
    """
    Update configuration of an individual DVR camera channel.
    - Requires location_admin privileges or higher.
    - Verifies parent DVR device exists.
    - Verifies user has access to DVR location.
    - Verifies camera belongs to specified DVR.
    - Forbids changing parent DVR device or location.
    - Validates channel_number bounds and uniqueness if updated.
    - Validates camera_code uniqueness if updated.
    """
    if not has_minimum_role(current_user.system_role, SystemRole.LOCATION_ADMIN.value):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Location administrative privileges required to update DVR channels.",
        )

    # 1. Verify parent DVR exists
    dvr = db.query(DVRDevice).filter(DVRDevice.id == dvr_id).first()
    if not dvr:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"DVR device with ID {dvr_id} not found.",
        )

    # 2. Location authorization
    if not has_location_access(db=db, user=current_user, location_id=dvr.location_id):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Access denied: You are not authorized for DVR device location ID {dvr.location_id}.",
        )

    # 3. Retrieve channel camera and verify ownership
    camera = db.query(Camera).filter(Camera.id == channel_id).first()
    if not camera or camera.dvr_device_id != dvr.id:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Channel camera with ID {channel_id} not found on DVR device ID {dvr_id}.",
        )

    # 4. Forbid changing parent DVR or location
    if data.dvr_device_id is not None and data.dvr_device_id != dvr.id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Cannot change parent DVR device of a channel camera.",
        )

    if data.location_id is not None and data.location_id != dvr.location_id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Cannot change location of a DVR channel independently of its parent DVR device.",
        )

    # 5. Validate channel_number change if requested
    if data.channel_number is not None and data.channel_number != camera.channel_number:
        if data.channel_number < 1 or data.channel_number > dvr.channel_count:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=(
                    f"Channel number {data.channel_number} is out of bounds for DVR "
                    f"'{dvr.device_code}' (max {dvr.channel_count})."
                ),
            )
        dup = (
            db.query(Camera)
            .filter(
                Camera.dvr_device_id == dvr.id,
                Camera.channel_number == data.channel_number,
                Camera.id != camera.id,
            )
            .first()
        )
        if dup:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Channel number {data.channel_number} is already assigned on DVR device ID {dvr.id}.",
            )
        camera.channel_number = data.channel_number

    # 6. Validate camera_code change if requested
    if data.camera_code is not None:
        clean_code = data.camera_code.strip()
        if clean_code.lower() != camera.camera_code.lower():
            dup_code = (
                db.query(Camera)
                .filter(
                    func.lower(Camera.camera_code) == clean_code.lower(),
                    Camera.id != camera.id,
                )
                .first()
            )
            if dup_code:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail=f"Camera code '{clean_code}' is already assigned to another camera.",
                )
            camera.camera_code = clean_code

    if data.name is not None:
        clean_name = data.name.strip()
        if not clean_name:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Camera name cannot be empty.",
            )
        camera.name = clean_name

    if data.camera_role is not None:
        camera.camera_role = data.camera_role

    if data.stream_type is not None:
        camera.stream_type = data.stream_type

    if data.stream_secret_ref is not None:
        camera.stream_secret_ref = data.stream_secret_ref

    if data.connection_status is not None:
        camera.connection_status = data.connection_status

    if data.is_active is not None:
        camera.is_active = data.is_active

    db.commit()
    db.refresh(camera)
    logger.info("Updated DVR channel camera '%s' (ID %d)", camera.camera_code, camera.id)
    return camera


def delete_dvr_channel(
    db: Session,
    dvr_id: int,
    channel_id: int,
    current_user: User,
) -> None:
    """
    Safely delete an unreferenced DVR channel camera.
    - Requires location_admin privileges or higher.
    - Verifies parent DVR device exists.
    - Verifies user has access to DVR location.
    - Verifies camera belongs to specified DVR.
    - Forbids deletion (HTTP 409 Conflict) if historical records or active references exist:
        * Workstation zones
        * Detection events
        * Alerts
        * Presence sessions
        * Guest visits
    - Recommends deactivation if historical records exist.
    """
    if not has_minimum_role(current_user.system_role, SystemRole.LOCATION_ADMIN.value):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Location administrative privileges required to delete DVR channels.",
        )

    # 1. Verify parent DVR exists
    dvr = db.query(DVRDevice).filter(DVRDevice.id == dvr_id).first()
    if not dvr:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"DVR device with ID {dvr_id} not found.",
        )

    # 2. Location authorization
    if not has_location_access(db=db, user=current_user, location_id=dvr.location_id):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Access denied: You are not authorized for DVR device location ID {dvr.location_id}.",
        )

    # 3. Retrieve channel camera and verify ownership
    camera = db.query(Camera).filter(Camera.id == channel_id).first()
    if not camera or camera.dvr_device_id != dvr.id:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Channel camera with ID {channel_id} not found on DVR device ID {dvr_id}.",
        )

    # 4. Check dependencies
    zone_count = (
        db.query(func.count(WorkstationZone.id))
        .filter(WorkstationZone.camera_id == camera.id)
        .scalar()
        or 0
    )
    event_count = (
        db.query(func.count(DetectionEvent.id))
        .filter(DetectionEvent.camera_id == camera.id)
        .scalar()
        or 0
    )
    alert_count = (
        db.query(func.count(Alert.id))
        .filter(Alert.camera_id == camera.id)
        .scalar()
        or 0
    )
    session_count = (
        db.query(func.count(PresenceSession.id))
        .filter(
            or_(
                PresenceSession.entry_camera_id == camera.id,
                PresenceSession.exit_camera_id == camera.id,
            )
        )
        .scalar()
        or 0
    )
    guest_count = (
        db.query(func.count(GuestVisit.id))
        .filter(
            or_(
                GuestVisit.entry_camera_id == camera.id,
                GuestVisit.exit_camera_id == camera.id,
            )
        )
        .scalar()
        or 0
    )

    conflict_reasons = []
    if zone_count > 0:
        conflict_reasons.append(f"{zone_count} workstation zone(s)")
    if event_count > 0:
        conflict_reasons.append(f"{event_count} detection event(s)")
    if alert_count > 0:
        conflict_reasons.append(f"{alert_count} alert(s)")
    if session_count > 0:
        conflict_reasons.append(f"{session_count} presence session(s)")
    if guest_count > 0:
        conflict_reasons.append(f"{guest_count} guest visit(s)")

    if conflict_reasons:
        reasons_str = ", ".join(conflict_reasons)
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                f"Cannot delete channel camera '{camera.camera_code}' because it has "
                f"associated historical or operational dependencies ({reasons_str}). "
                "Deactivate the channel instead."
            ),
        )

    cam_code = camera.camera_code
    cam_id = camera.id
    db.delete(camera)
    db.commit()
    logger.info("Deleted DVR channel camera '%s' (ID %d)", cam_code, cam_id)
