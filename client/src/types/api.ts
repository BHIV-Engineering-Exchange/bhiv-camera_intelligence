export interface User {
  id: number
  email: string
  full_name: string
  system_role: 'super_admin' | 'location_admin' | 'operator' | 'viewer'
  is_active: boolean
  employee_id?: number | null
  last_login_at?: string | null
  created_at: string
}

export interface LoginRequest {
  email: string
  password: string
}

export interface TokenResponse {
  access_token: string
  token_type: string
  expires_in: number
  expires_at: string
  user: User
}

export interface Location {
  id: number
  name: string
  address?: string | null
  timezone: string
  is_active: boolean
  created_at: string
  updated_at: string
}

export interface LocationDetail extends Location {
  department_count: number
  employee_count: number
  camera_count: number
}

export interface LocationCreatePayload {
  name: string
  address?: string | null
  timezone?: string
  is_active?: boolean
}

export interface LocationUpdatePayload {
  name?: string
  address?: string | null
  timezone?: string
  is_active?: boolean
}

export interface LocationSchedule {
  id: number
  location_id: number
  day_of_week: number
  day_name: string
  is_working_day: boolean
  open_time?: string | null
  close_time?: string | null
  after_hours_grace_minutes: number
  is_overnight: boolean
  created_at: string
  updated_at: string
}

export interface LocationScheduleListResponse {
  location_id: number
  location_name: string
  timezone: string
  schedules: LocationSchedule[]
}

export interface LocationScheduleCreatePayload {
  day_of_week: number
  is_working_day: boolean
  open_time?: string | null
  close_time?: string | null
  after_hours_grace_minutes?: number
}

export interface LocationScheduleUpdatePayload {
  is_working_day?: boolean
  open_time?: string | null
  close_time?: string | null
  after_hours_grace_minutes?: number
}

export interface Department {
  id: number
  name: string
  code?: string | null
  location_id: number
  is_active: boolean
  employee_count?: number
  created_at: string
  updated_at: string
}

export type CameraRole = 'entry_exit' | 'workstation' | 'perimeter' | 'general'
export type StreamType = 'rtsp' | 'webcam' | 'file' | 'onvif'
export type ConnectionStatus = 'online' | 'offline' | 'degraded' | 'unknown'

export interface Camera {
  id: number
  camera_code: string
  name: string
  location_id: number
  dvr_device_id?: number | null
  channel_number?: number | null
  camera_role: CameraRole
  stream_type: StreamType
  stream_secret_ref?: string | null
  connection_status: ConnectionStatus
  last_heartbeat_at?: string | null
  is_active: boolean
  created_at: string
  updated_at: string
}

export interface WorkstationZoneSummary {
  id: number
  zone_code: string
  name: string
  location_id: number
  camera_id: number
  is_active: boolean
}

export interface CameraDetail extends Camera {
  location_name?: string | null
  workstation_zones: WorkstationZoneSummary[]
  detection_event_count: number
  alert_count: number
}

export interface CameraCreatePayload {
  name: string
  camera_code: string
  location_id: number
  camera_role: CameraRole
  stream_type: StreamType
  stream_secret_ref?: string | null
  connection_status?: ConnectionStatus
  is_active?: boolean
}

export interface CameraUpdatePayload {
  name?: string
  camera_code?: string
  location_id?: number
  camera_role?: CameraRole
  stream_type?: StreamType
  stream_secret_ref?: string | null
  connection_status?: ConnectionStatus
  is_active?: boolean
}

export interface CameraQueryParams {
  page?: number
  size?: number
  location_id?: number
  camera_role?: string
  stream_type?: string
  connection_status?: string
  is_active?: boolean
  search?: string
}

export interface WebcamRuntimeStatus {
  camera_id: number
  camera_code: string
  name?: string | null
  status: string
  is_active: boolean
  is_capturing: boolean
  fps_captured: number
  last_frame_age_seconds?: number | null
  last_error?: string | null
}

export interface WebcamPreferencesResponse {
  consent_granted: boolean
  auto_start_enabled: boolean
  updated_at?: string | null
  edge_online: boolean
  webcams: WebcamRuntimeStatus[]
}

export interface WebcamPreferencesUpdatePayload {
  consent_granted?: boolean
  auto_start_enabled?: boolean
}

export interface CameraControlResponse {
  status: string
  camera_id: number
  camera_code?: string | null
  detail?: string | null
  connection_status?: string | null
  last_error?: string | null
  edge_online?: boolean | null
}

export type QuickCameraType = 'rtsp' | 'webcam' | 'onvif' | 'dvr' | 'file'

export interface CameraTestConnectionPayload {
  camera_type: QuickCameraType
  stream_url?: string | null
  webcam_index?: number | null
  stream_secret_ref?: string | null
  username?: string | null
  password?: string | null
  dvr_device_id?: number | null
  channel_number?: number | null
  stream_variant?: 'mainstream' | 'substream'
}

export interface CameraTestConnectionResponse {
  connected: boolean
  edge_online: boolean
  status: string
  message: string
  safe_target?: string | null
  resolution?: string | null
}

export type DVRVendorProfile =
  | 'hikvision'
  | 'dahua'
  | 'uniview'
  | 'hanwha'
  | 'custom_rtsp'
  | 'onvif'

export interface DVRDevice {
  id: number
  location_id: number
  device_code: string
  name: string
  vendor_profile: DVRVendorProfile
  host: string
  rtsp_port: number
  http_port?: number | null
  rtsp_path_template?: string | null
  channel_count: number
  substream_enabled: boolean
  is_active: boolean
  created_at: string
  updated_at: string
  location_name?: string | null
  camera_count: number
}

export interface DVRDeviceCreatePayload {
  name: string
  device_code: string
  location_id: number
  vendor_profile: DVRVendorProfile
  host: string
  rtsp_port?: number
  http_port?: number | null
  credential_secret_ref?: string | null
  rtsp_path_template?: string | null
  channel_count: number
  substream_enabled?: boolean
  is_active?: boolean
}

export interface DVRChannelCreatePayload {
  channel_number: number
  name: string
  camera_code?: string | null
  location_id?: number | null
  camera_role?: CameraRole
  stream_type?: StreamType
  stream_secret_ref?: string | null
  connection_status?: ConnectionStatus
  is_active?: boolean
}

export interface DVRChannelResponse extends Camera {
  location_name?: string | null
  dvr_device_code?: string | null
  dvr_device_name?: string | null
  workstation_zone_count: number
  detection_event_count: number
  alert_count: number
}

export interface DVRChannelRTSPConfigResponse {
  dvr_id: number
  channel_id: number
  camera_code: string
  channel_number: number
  stream_type: string
  vendor_profile: string
  host: string
  rtsp_port: number
  rtsp_path: string
  safe_rtsp_url: string
  substream_available: boolean
  has_credential_configured: boolean
  is_active: boolean
}

export interface WorkstationZone {
  id: number
  zone_code: string
  name: string
  location_id: number
  camera_id: number
  polygon_points: [number, number][]
  assigned_employee_id?: number | null
  department_id?: number | null
  inactivity_threshold_seconds: number
  is_active: boolean
  created_at: string
  updated_at: string
}

export interface WorkstationZoneDetail extends WorkstationZone {
  location_name?: string | null
  camera_name?: string | null
  camera_code?: string | null
  assigned_employee_name?: string | null
  department_name?: string | null
}

export interface WorkstationZoneCreatePayload {
  zone_code: string
  name: string
  location_id: number
  camera_id: number
  polygon_points: [number, number][]
  assigned_employee_id?: number | null
  department_id?: number | null
  inactivity_threshold_seconds?: number
  is_active?: boolean
}

export interface WorkstationZoneUpdatePayload {
  name?: string
  zone_code?: string
  camera_id?: number
  polygon_points?: [number, number][]
  assigned_employee_id?: number | null
  department_id?: number | null
  inactivity_threshold_seconds?: number
  is_active?: boolean
}

export interface WorkstationZoneQueryParams {
  page?: number
  size?: number
  location_id?: number
  camera_id?: number
  assigned_employee_id?: number
  is_active?: boolean
  search?: string
}

export type DetectionEventType =
  | 'employee_recognized'
  | 'unknown_person'
  | 'workstation_active'
  | 'workstation_idle'
  | 'after_hours_employee'
  | 'after_hours_intrusion'
  | 'guest_entry'
  | 'guest_exit'

export interface DetectionEvent {
  id: number
  camera_id: number
  location_id: number
  event_type: DetectionEventType
  occurred_at: string
  confidence?: number | null
  employee_id?: number | null
  workstation_zone_id?: number | null
  presence_session_id?: number | null
  guest_visit_id?: number | null
  tracker_id?: string | null
  snapshot_ref?: string | null
  metadata_json?: Record<string, any> | null
  created_at?: string
}

export interface DetectionEventDetail extends DetectionEvent {
  location_name?: string | null
  camera_name?: string | null
  camera_code?: string | null
  employee_name?: string | null
  employee_code?: string | null
  zone_name?: string | null
  alert_ids: number[]
}

export type AlertType =
  | 'employee_inactivity'
  | 'after_hours_intrusion'
  | 'after_hours_employee'
  | 'unknown_guest'
  | 'camera_offline'

export type AlertSeverity = 'low' | 'medium' | 'high' | 'critical'
export type AlertStatus = 'open' | 'acknowledged' | 'resolved' | 'false_positive'

export interface Alert {
  id: number
  location_id: number
  camera_id?: number | null
  alert_type: AlertType | string
  severity: AlertSeverity | 'info'
  status: AlertStatus
  title: string
  description?: string | null
  employee_id?: number | null
  workstation_zone_id?: number | null
  presence_session_id?: number | null
  guest_visit_id?: number | null
  detection_event_id?: number | null
  triggered_at?: string
  acknowledged_by_user_id?: number | null
  acknowledged_at?: string | null
  resolved_by_user_id?: number | null
  resolved_at?: string | null
  resolution_notes?: string | null
  created_at: string
  updated_at?: string
}

export interface AlertDetail extends Alert {
  location_name?: string | null
  camera_name?: string | null
  camera_code?: string | null
  employee_name?: string | null
  employee_code?: string | null
  zone_name?: string | null
  acknowledged_by_user_email?: string | null
  resolved_by_user_email?: string | null
}

export type EnrollmentStatus = 'pending' | 'enrolled' | 'needs_re_enroll' | 'revoked'

export interface Role {
  id: number
  name: string
  code: string
  description?: string | null
  is_active: boolean
  created_at?: string
  updated_at?: string
}

export interface Employee {
  id: number
  employee_code: string
  full_name: string
  email?: string | null
  department_id?: number | null
  location_id?: number | null
  enrollment_status: EnrollmentStatus
  is_active: boolean
  created_at: string
  updated_at: string
  roles: Role[]
}

export interface EmployeeDetail extends Employee {
  department_name?: string | null
  location_name?: string | null
}

export interface EmployeeCreatePayload {
  employee_code: string
  full_name: string
  email?: string | null
  department_id?: number | null
  location_id?: number | null
  enrollment_status?: EnrollmentStatus
  is_active?: boolean
  role_ids?: number[]
}

export interface EmployeeUpdatePayload {
  full_name?: string
  email?: string | null
  department_id?: number | null
  location_id?: number | null
  enrollment_status?: EnrollmentStatus
  is_active?: boolean
  role_ids?: number[]
}

export interface EmployeeQueryParams {
  page?: number
  size?: number
  location_id?: number
  department_id?: number
  is_active?: boolean
  enrollment_status?: string
  search?: string
}

export interface FaceEnrollment {
  id: number
  employee_id: number
  is_template: boolean
  model_name: string
  model_version: string
  sample_count: number
  quality_score?: number | null
  source_image_ref?: string | null
  enrolled_by_user_id?: number | null
  is_active: boolean
  created_at: string
  updated_at: string
  embedding_dim: number
}

export interface FaceEnrollmentDetail extends FaceEnrollment {
  employee_code?: string | null
  employee_name?: string | null
  location_id?: number | null
  location_name?: string | null
  department_name?: string | null
  enrolled_by_user_name?: string | null
}

export interface FaceEnrollmentCreatePayload {
  embedding: number[]
  model_name?: string
  model_version?: string
  is_template?: boolean
  sample_count?: number
  quality_score?: number | null
  source_image_ref?: string | null
  is_active?: boolean
}

export interface PaginatedResponse<T> {
  items: T[]
  total: number
  page: number
  size: number
  pages: number
}

export interface HealthCheckResponse {
  status: string
  application: string
  environment: string
  version: string
}

export interface DatabaseSummaryTelemetry {
  database_healthy: boolean
  locations_total: number
  active_locations: number
  cameras_total: number
  cameras_active: number
  cameras_online_db: number
  zones_total: number
  zones_active: number
  enrolled_templates_active: number
  events_last_24h: number
  open_alerts: number
}

export interface EdgeHardwareTelemetry {
  cuda_available: boolean
  cuda_enabled: boolean
  device_name: string
  vram_allocated_mb?: number | null
  vram_reserved_mb?: number | null
  vram_total_mb?: number | null
  sampling_fps?: number | null
  models: Record<string, boolean>
}

export interface EdgePipelineTelemetry {
  total_frames_processed: number
  total_persons_detected: number
  total_events_generated: number
  avg_inference_latency_ms: number
  enrolled_templates: number
}

export interface EdgeDispatcherTelemetry {
  queue_size: number
  total_enqueued: number
  total_dispatched: number
  total_retried: number
  total_dropped: number
  consecutive_failures: number
  is_connected: boolean
  queue_db_name?: string | null
}

export interface EdgeCameraRuntimeHealth {
  camera_id: number
  camera_code?: string
  name?: string
  status: string
  fps_captured?: number
  fps_sampled?: number
  total_frames_captured?: number
  total_reconnects?: number
  last_error?: string | null
  last_frame_age_seconds?: number | null
}

export interface EdgeWorkstationRuntimeSummary {
  zone_id: number
  zone_code?: string
  name?: string
  camera_id?: number
  state?: string
  occupied?: boolean
  occupant_employee_id?: number | null
  idle_seconds?: number
}

export interface EdgeTelemetryPayload {
  status: string
  service_status?: string | null
  uptime_seconds?: number | null
  started_at?: number | null
  last_sync_at?: number | null
  last_sync_error?: string | null
  camera_count: number
  online_count: number
  active_viewers: Record<string, number>
  hardware?: EdgeHardwareTelemetry | null
  pipeline?: EdgePipelineTelemetry | null
  telemetry_dispatcher?: EdgeDispatcherTelemetry | null
  cameras: EdgeCameraRuntimeHealth[]
  workstations: EdgeWorkstationRuntimeSummary[]
  error?: string | null
}

export interface AIEngineStatusResponse {
  checked_at: string
  edge_online: boolean
  edge_telemetry: EdgeTelemetryPayload
  database_summary: DatabaseSummaryTelemetry
}

export interface EdgeSyncResponse {
  status: string
  message: string
  cameras_synced?: number | null
  zones_synced?: number | null
  templates_synced?: number | null
  details?: Record<string, any>
}

export interface SystemInfoResponse {
  app_name: string
  app_version: string
  app_env: string
  api_v1_prefix: string
  database_healthy: boolean
  edge_frame_server_endpoint: string
  jwt_algorithm: string
  access_token_expire_minutes: number
  max_stream_viewers_per_camera: number
  cors_origins_count: number
  authorized_locations: Array<{
    id: number
    name: string
    timezone: string
    is_active: boolean
  }>
}
