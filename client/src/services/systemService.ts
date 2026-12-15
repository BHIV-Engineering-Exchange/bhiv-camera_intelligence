import apiClient from '@/api/client'
import type {
  AIEngineStatusResponse,
  EdgeSyncResponse,
  HealthCheckResponse,
  SystemInfoResponse,
} from '@/types/api'

export const systemService = {
  async getHealth(): Promise<HealthCheckResponse> {
    const response = await apiClient.get<HealthCheckResponse>('/health')
    return response.data
  },

  async getAIEngineStatus(): Promise<AIEngineStatusResponse> {
    const response = await apiClient.get<AIEngineStatusResponse>('/api/v1/system/ai-engine/status')
    return response.data
  },

  async triggerEdgeSync(): Promise<EdgeSyncResponse> {
    const response = await apiClient.post<EdgeSyncResponse>('/api/v1/system/ai-engine/sync')
    return response.data
  },

  async getSystemInfo(): Promise<SystemInfoResponse> {
    const response = await apiClient.get<SystemInfoResponse>('/api/v1/system/info')
    return response.data
  },

  async changePassword(payload: {
    current_password: string
    new_password: string
  }): Promise<{ status: string; message: string }> {
    const response = await apiClient.post<{ status: string; message: string }>(
      '/api/v1/auth/change-password',
      payload
    )
    return response.data
  },
}
