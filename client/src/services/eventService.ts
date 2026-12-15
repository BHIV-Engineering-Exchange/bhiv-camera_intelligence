import apiClient from '@/api/client'
import type {
  Alert,
  AlertDetail,
  DetectionEvent,
  DetectionEventDetail,
  PaginatedResponse,
} from '@/types/api'

export interface EventQueryParams {
  location_id?: number
  camera_id?: number
  employee_id?: number
  workstation_zone_id?: number
  event_type?: string
  tracker_id?: string
  from_time?: string
  to_time?: string
  page?: number
  size?: number
}

export interface AlertQueryParams {
  location_id?: number
  camera_id?: number
  employee_id?: number
  workstation_zone_id?: number
  alert_type?: string
  severity?: string
  status?: string
  from_time?: string
  to_time?: string
  page?: number
  size?: number
}

export const eventService = {
  async getEvents(params?: EventQueryParams): Promise<PaginatedResponse<DetectionEvent>> {
    const response = await apiClient.get<PaginatedResponse<DetectionEvent>>('/api/v1/events', {
      params,
    })
    return response.data
  },

  async getEventById(eventId: number): Promise<DetectionEventDetail> {
    const response = await apiClient.get<DetectionEventDetail>(`/api/v1/events/${eventId}`)
    return response.data
  },

  async reconcileSessions(params?: {
    max_stale_seconds?: number
    offline_camera_grace_seconds?: number
    location_id?: number
    camera_id?: number
  }): Promise<{
    status: string
    reconciled_sessions_count: number
    reconciled_session_ids: number[]
  }> {
    const response = await apiClient.post('/api/v1/events/reconcile-sessions', null, {
      params,
    })
    return response.data
  },

  async getAlerts(params?: AlertQueryParams): Promise<PaginatedResponse<Alert>> {
    const response = await apiClient.get<PaginatedResponse<Alert>>('/api/v1/alerts', {
      params,
    })
    return response.data
  },

  async getAlertById(alertId: number): Promise<AlertDetail> {
    const response = await apiClient.get<AlertDetail>(`/api/v1/alerts/${alertId}`)
    return response.data
  },

  async acknowledgeAlert(alertId: number): Promise<Alert> {
    const response = await apiClient.post<Alert>(`/api/v1/alerts/${alertId}/acknowledge`)
    return response.data
  },

  async resolveAlert(
    alertId: number,
    payload: { resolution_notes?: string; is_false_positive?: boolean }
  ): Promise<Alert> {
    const response = await apiClient.post<Alert>(`/api/v1/alerts/${alertId}/resolve`, payload)
    return response.data
  },

  async updateAlert(
    alertId: number,
    payload: { title?: string; description?: string; severity?: string; resolution_notes?: string }
  ): Promise<Alert> {
    const response = await apiClient.patch<Alert>(`/api/v1/alerts/${alertId}`, payload)
    return response.data
  },
}
