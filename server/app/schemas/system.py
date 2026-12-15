from datetime import datetime
from typing import Any
from pydantic import BaseModel, Field


class DatabaseSummaryResponse(BaseModel):
    database_healthy: bool
    locations_total: int = 0
    active_locations: int = 0
    cameras_total: int = 0
    cameras_active: int = 0
    cameras_online_db: int = 0
    zones_total: int = 0
    zones_active: int = 0
    enrolled_templates_active: int = 0
    events_last_24h: int = 0
    open_alerts: int = 0


class EdgeHardwareTelemetry(BaseModel):
    cuda_available: bool = False
    cuda_enabled: bool = False
    device_name: str = "Unknown"
    vram_allocated_mb: float | None = None
    vram_reserved_mb: float | None = None
    vram_total_mb: float | None = None
    sampling_fps: float | None = None
    models: dict[str, bool] = Field(default_factory=dict)


class EdgePipelineTelemetry(BaseModel):
    total_frames_processed: int = 0
    total_persons_detected: int = 0
    total_events_generated: int = 0
    avg_inference_latency_ms: float = 0.0
    enrolled_templates: int = 0


class EdgeDispatcherTelemetry(BaseModel):
    queue_size: int = 0
    total_enqueued: int = 0
    total_dispatched: int = 0
    total_retried: int = 0
    total_dropped: int = 0
    consecutive_failures: int = 0
    is_connected: bool = False
    queue_db_name: str | None = None


class EdgeTelemetryResponse(BaseModel):
    status: str
    service_status: str | None = None
    uptime_seconds: float | None = None
    started_at: float | None = None
    last_sync_at: float | None = None
    last_sync_error: str | None = None
    camera_count: int = 0
    online_count: int = 0
    active_viewers: dict[str, int] = Field(default_factory=dict)
    hardware: EdgeHardwareTelemetry | None = None
    pipeline: EdgePipelineTelemetry | None = None
    telemetry_dispatcher: EdgeDispatcherTelemetry | None = None
    cameras: list[dict[str, Any]] = Field(default_factory=list)
    workstations: list[dict[str, Any]] = Field(default_factory=list)
    error: str | None = None


class AIEngineStatusResponse(BaseModel):
    checked_at: datetime
    edge_online: bool
    edge_telemetry: EdgeTelemetryResponse
    database_summary: DatabaseSummaryResponse


class EdgeSyncResponse(BaseModel):
    status: str
    message: str
    cameras_synced: int | None = None
    zones_synced: int | None = None
    templates_synced: int | None = None
    details: dict[str, Any] = Field(default_factory=dict)


class AuthorizedLocationSummary(BaseModel):
    id: int
    name: str
    timezone: str
    is_active: bool


class SystemInfoResponse(BaseModel):
    app_name: str
    app_version: str
    app_env: str
    api_v1_prefix: str
    database_healthy: bool
    edge_frame_server_endpoint: str
    jwt_algorithm: str
    access_token_expire_minutes: int
    max_stream_viewers_per_camera: int
    cors_origins_count: int
    authorized_locations: list[AuthorizedLocationSummary] = Field(default_factory=list)
