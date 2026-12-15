import apiClient from '@/api/client'
import type {
  DVRDevice,
  DVRDeviceCreatePayload,
  DVRChannelCreatePayload,
  DVRChannelResponse,
  DVRChannelRTSPConfigResponse,
  PaginatedResponse,
} from '@/types/api'

export const dvrService = {
  async getDvrDevices(params?: {
    page?: number
    size?: number
    location_id?: number
    is_active?: boolean
  }): Promise<PaginatedResponse<DVRDevice>> {
    const response = await apiClient.get<PaginatedResponse<DVRDevice>>('/api/v1/dvr-devices', {
      params,
    })
    return response.data
  },

  async createDvrDevice(payload: DVRDeviceCreatePayload): Promise<DVRDevice> {
    const response = await apiClient.post<DVRDevice>('/api/v1/dvr-devices', payload)
    return response.data
  },

  async listChannels(dvrId: number, isActive?: boolean): Promise<DVRChannelResponse[]> {
    const response = await apiClient.get<DVRChannelResponse[]>(
      `/api/v1/dvr-devices/${dvrId}/channels`,
      { params: isActive !== undefined ? { is_active: isActive } : undefined }
    )
    return response.data
  },

  async createChannel(
    dvrId: number,
    payload: DVRChannelCreatePayload
  ): Promise<DVRChannelResponse> {
    const response = await apiClient.post<DVRChannelResponse>(
      `/api/v1/dvr-devices/${dvrId}/channels`,
      payload
    )
    return response.data
  },

  async getChannelRtspConfig(
    dvrId: number,
    channelId: number,
    streamType: 'mainstream' | 'substream' = 'mainstream'
  ): Promise<DVRChannelRTSPConfigResponse> {
    const response = await apiClient.get<DVRChannelRTSPConfigResponse>(
      `/api/v1/dvr-devices/${dvrId}/channels/${channelId}/rtsp-config`,
      { params: { stream_type: streamType } }
    )
    return response.data
  },
}
