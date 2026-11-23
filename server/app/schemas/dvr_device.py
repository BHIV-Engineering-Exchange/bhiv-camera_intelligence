import re
from datetime import datetime
from enum import Enum
from pydantic import BaseModel, Field, field_validator


VALID_TEMPLATE_PLACEHOLDERS = {
    "channel",
    "channel_number",
    "channel_token",
    "stream_type",
    "subtype",
    "stream_id",
}


def validate_rtsp_template(template: str | None) -> str | None:
    """
    Validate that a custom RTSP template:
    - Starts with a leading slash '/'
    - Contains no protocol schemes (e.g. 'rtsp://') or credentials ('@')
    - Contains no directory traversal ('..' or '\')
    - Contains only supported placeholders
    """
    if template is None:
        return None
    s = template.strip()
    if not s:
        return None
    if not s.startswith("/"):
        raise ValueError("RTSP path template must start with a leading slash '/'.")
    if "://" in s or "@" in s:
        raise ValueError(
            "RTSP path template cannot specify protocol schemes (e.g. 'rtsp://') or credentials ('@'). Provide path and query parameters only."
        )
    if ".." in s or "\\" in s:
        raise ValueError("RTSP path template cannot contain directory traversal characters ('..' or '\\').")

    placeholders = re.findall(r"\{([^}]+)\}", s)
    for p in placeholders:
        if p not in VALID_TEMPLATE_PLACEHOLDERS:
            raise ValueError(
                f"Unsupported placeholder '{{{p}}}' in RTSP template. Allowed placeholders: {sorted(list(VALID_TEMPLATE_PLACEHOLDERS))}"
            )
    return s


class VendorProfile(str, Enum):
    HIKVISION = "hikvision"
    DAHUA = "dahua"
    UNIVIEW = "uniview"
    HANWHA = "hanwha"
    CUSTOM_RTSP = "custom_rtsp"
    ONVIF = "onvif"


class DVRDeviceBase(BaseModel):
    name: str = Field(..., min_length=1, max_length=150, description="Descriptive name for the DVR/NVR device")
    device_code: str = Field(..., min_length=1, max_length=100, description="Unique alphanumeric identifier for the DVR/NVR")
    location_id: int = Field(..., description="ID of location where the device is installed")
    vendor_profile: str = Field(
        "hikvision",
        pattern="^(hikvision|dahua|uniview|hanwha|custom_rtsp|onvif)$",
        description="Vendor dialect profile for stream paths",
    )
    host: str = Field(..., min_length=1, max_length=255, description="IP address or hostname of DVR/NVR")
    rtsp_port: int = Field(554, ge=1, le=65535, description="RTSP streaming port (1-65535)")
    http_port: int | None = Field(None, ge=1, le=65535, description="Optional HTTP management port (1-65535)")
    credential_secret_ref: str | None = Field(
        None,
        max_length=255,
        description="Vault pointer or environment variable reference key (never store plaintext credentials)",
    )
    rtsp_path_template: str | None = Field(
        None,
        max_length=255,
        description="Optional custom RTSP path template (required for 'custom_rtsp'). e.g. /live/{channel}/{stream_type}",
    )
    channel_count: int = Field(..., ge=1, le=128, description="Total physical camera channels supported (1-128)")
    substream_enabled: bool = Field(True, description="Whether to ingest low-bandwidth sub-streams for continuous AI")
    is_active: bool = Field(True, description="Active status")

    @field_validator("name", "device_code", "host")
    @classmethod
    def validate_not_blank(cls, v: str) -> str:
        s = v.strip()
        if not s:
            raise ValueError("Value cannot be empty or whitespace.")
        return s

    @field_validator("credential_secret_ref")
    @classmethod
    def validate_no_raw_credentials(cls, v: str | None) -> str | None:
        if v is None:
            return None
        s = v.strip()
        # Reject raw inline credentials like rtsp://user:pass@host or ://...:...@
        if re.search(r"://[^/]+:[^/]+@", s) or ("@" in s and ":" in s.split("@")[0]):
            raise ValueError(
                "Plaintext credentials or inline authentication (user:password@) are strictly prohibited in credential_secret_ref. Use a reference key or vault pointer instead."
            )
        return s if s else None

    @field_validator("rtsp_path_template")
    @classmethod
    def validate_template_format(cls, v: str | None) -> str | None:
        return validate_rtsp_template(v)


class DVRDeviceCreate(DVRDeviceBase):
    pass


class DVRDeviceUpdate(BaseModel):
    name: str | None = Field(None, min_length=1, max_length=150)
    device_code: str | None = Field(None, min_length=1, max_length=100)
    location_id: int | None = None
    vendor_profile: str | None = Field(None, pattern="^(hikvision|dahua|uniview|hanwha|custom_rtsp|onvif)$")
    host: str | None = Field(None, min_length=1, max_length=255)
    rtsp_port: int | None = Field(None, ge=1, le=65535)
    http_port: int | None = Field(None, ge=1, le=65535)
    credential_secret_ref: str | None = Field(None, max_length=255)
    rtsp_path_template: str | None = Field(
        None,
        max_length=255,
        description="Optional custom RTSP path template override. e.g. /live/{channel}/{stream_type}",
    )
    channel_count: int | None = Field(None, ge=1, le=128)
    substream_enabled: bool | None = None
    is_active: bool | None = None

    @field_validator("name", "device_code", "host")
    @classmethod
    def validate_not_blank_if_set(cls, v: str | None) -> str | None:
        if v is None:
            return None
        s = v.strip()
        if not s:
            raise ValueError("Value cannot be empty or whitespace.")
        return s

    @field_validator("credential_secret_ref")
    @classmethod
    def validate_no_raw_credentials(cls, v: str | None) -> str | None:
        if v is None:
            return None
        s = v.strip()
        if re.search(r"://[^/]+:[^/]+@", s) or ("@" in s and ":" in s.split("@")[0]):
            raise ValueError(
                "Plaintext credentials or inline authentication (user:password@) are strictly prohibited in credential_secret_ref. Use a reference key or vault pointer instead."
            )
        return s if s else None

    @field_validator("rtsp_path_template")
    @classmethod
    def validate_template_format(cls, v: str | None) -> str | None:
        return validate_rtsp_template(v)


class DVRDeviceStatusUpdate(BaseModel):
    is_active: bool = Field(..., description="Activation flag (True=active, False=deactivated)")


class DVRDeviceResponse(BaseModel):
    """
    Public API response representation for a DVR/NVR device.
    Strictly excludes credential_secret_ref and plaintext credentials.
    """
    id: int
    location_id: int
    device_code: str
    name: str
    vendor_profile: str
    host: str
    rtsp_port: int
    http_port: int | None
    rtsp_path_template: str | None = None
    channel_count: int
    substream_enabled: bool
    is_active: bool
    created_at: datetime
    updated_at: datetime
    location_name: str | None = None
    camera_count: int = 0

    model_config = {"from_attributes": True}


class DVRChannelCreate(BaseModel):
    channel_number: int = Field(..., description="Channel number on the DVR device (1 to channel_count)")
    name: str = Field(..., min_length=1, max_length=150, description="Display name for this camera channel")
    camera_code: str | None = Field(
        None,
        min_length=1,
        max_length=100,
        description="Optional unique identifier. If omitted, auto-generated based on DVR device code and channel number.",
    )
    location_id: int | None = Field(
        None,
        description="Optional location ID. If provided, must match parent DVR device location ID.",
    )
    camera_role: str = Field(
        "general",
        pattern="^(entry_exit|workstation|perimeter|general)$",
        description="Functional camera role",
    )
    stream_type: str = Field(
        "rtsp",
        pattern="^(rtsp|webcam|file|onvif)$",
        description="Stream ingestion protocol",
    )
    stream_secret_ref: str | None = Field(
        None,
        max_length=255,
        description="Secret manager key or reference pointer (never store plaintext credentials)",
    )
    connection_status: str = Field(
        "unknown",
        pattern="^(online|offline|degraded|unknown)$",
        description="Health / connectivity status",
    )
    is_active: bool = Field(True, description="Active status")

    @field_validator("name")
    @classmethod
    def validate_name_not_blank(cls, v: str) -> str:
        s = v.strip()
        if not s:
            raise ValueError("Camera name cannot be empty or whitespace.")
        return s

    @field_validator("camera_code")
    @classmethod
    def validate_camera_code_not_blank(cls, v: str | None) -> str | None:
        if v is None:
            return None
        s = v.strip()
        if not s:
            raise ValueError("Camera code cannot be empty or whitespace.")
        return s

    @field_validator("channel_number")
    @classmethod
    def validate_channel_number_range(cls, v: int) -> int:
        if v < 1:
            raise ValueError("Channel number must be greater than or equal to 1.")
        if v > 128:
            raise ValueError("Channel number cannot exceed 128.")
        return v

    @field_validator("stream_secret_ref")
    @classmethod
    def validate_no_raw_credentials(cls, v: str | None) -> str | None:
        if v is None:
            return None
        s = v.strip()
        if re.search(r"://[^/]+:[^/]+@", s) or ("@" in s and ":" in s.split("@")[0]):
            raise ValueError(
                "Plaintext credentials or inline authentication (user:password@) are strictly prohibited in stream_secret_ref. Use a reference key or vault path instead."
            )
        return s if s else None


class DVRChannelUpdate(BaseModel):
    name: str | None = Field(None, min_length=1, max_length=150)
    camera_code: str | None = Field(None, min_length=1, max_length=100)
    channel_number: int | None = Field(None, description="Channel number on the DVR device")
    camera_role: str | None = Field(None, pattern="^(entry_exit|workstation|perimeter|general)$")
    stream_type: str | None = Field(None, pattern="^(rtsp|webcam|file|onvif)$")
    stream_secret_ref: str | None = Field(None, max_length=255)
    connection_status: str | None = Field(None, pattern="^(online|offline|degraded|unknown)$")
    is_active: bool | None = None
    location_id: int | None = Field(None, description="Cannot differ from parent DVR location")
    dvr_device_id: int | None = Field(None, description="Cannot differ from parent DVR ID")

    @field_validator("name", "camera_code")
    @classmethod
    def validate_not_blank(cls, v: str | None) -> str | None:
        if v is not None:
            s = v.strip()
            if not s:
                raise ValueError("Value cannot be empty or whitespace.")
            return s
        return v

    @field_validator("channel_number")
    @classmethod
    def validate_channel_number_range(cls, v: int | None) -> int | None:
        if v is not None:
            if v < 1:
                raise ValueError("Channel number must be greater than or equal to 1.")
            if v > 128:
                raise ValueError("Channel number cannot exceed 128.")
        return v

    @field_validator("stream_secret_ref")
    @classmethod
    def validate_no_raw_credentials(cls, v: str | None) -> str | None:
        if v is None:
            return None
        s = v.strip()
        if re.search(r"://[^/]+:[^/]+@", s) or ("@" in s and ":" in s.split("@")[0]):
            raise ValueError(
                "Plaintext credentials or inline authentication (user:password@) are strictly prohibited in stream_secret_ref. Use a reference key or vault path instead."
            )
        return s if s else None


class DVRChannelResponse(BaseModel):
    id: int
    camera_code: str
    name: str
    location_id: int
    dvr_device_id: int
    channel_number: int
    camera_role: str
    stream_type: str
    stream_secret_ref: str | None = None
    connection_status: str
    last_heartbeat_at: datetime | None = None
    is_active: bool
    created_at: datetime
    updated_at: datetime
    location_name: str | None = None
    dvr_device_code: str | None = None
    dvr_device_name: str | None = None
    workstation_zone_count: int = 0
    detection_event_count: int = 0
    alert_count: int = 0

    model_config = {"from_attributes": True}


class DVRChannelRTSPConfigResponse(BaseModel):
    """
    Safe public response schema for a DVR channel's resolved RTSP stream configuration.
    Strictly excludes plaintext credentials, passwords, and secret reference tokens.
    """
    dvr_id: int = Field(..., description="Parent DVR/NVR device ID")
    channel_id: int = Field(..., description="Camera channel ID")
    camera_code: str = Field(..., description="Camera identifier code")
    channel_number: int = Field(..., description="Physical channel number on DVR (1-based)")
    stream_type: str = Field(..., description="Resolved stream type ('mainstream' or 'substream')")
    vendor_profile: str = Field(..., description="DVR vendor dialect profile used for resolution")
    host: str = Field(..., description="DVR IP address or hostname")
    rtsp_port: int = Field(..., description="RTSP streaming port")
    rtsp_path: str = Field(..., description="Resolved vendor RTSP path with tokens substituted")
    safe_rtsp_url: str = Field(..., description="Safe RTSP URL suitable for display and client configuration (no credentials)")
    substream_available: bool = Field(..., description="Whether substream ingestion is supported and enabled on the DVR")
    has_credential_configured: bool = Field(..., description="Whether a credential secret reference is configured for this device")
    is_active: bool = Field(..., description="Whether both the DVR and camera channel are active")

    model_config = {"from_attributes": True}
