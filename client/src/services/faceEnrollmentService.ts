import apiClient from '@/api/client'
import type {
  FaceEnrollment,
  FaceEnrollmentDetail,
  FaceEnrollmentCreatePayload,
} from '@/types/api'

export const faceEnrollmentService = {
  async listEmployeeEnrollments(
    employeeId: number,
    params?: {
      is_template?: boolean
      is_active?: boolean
      model_name?: string
    }
  ): Promise<FaceEnrollment[]> {
    const response = await apiClient.get<FaceEnrollment[]>(
      `/api/v1/employees/${employeeId}/face-enrollments`,
      { params }
    )
    return response.data
  },

  async getEnrollmentById(embeddingId: number): Promise<FaceEnrollmentDetail> {
    const response = await apiClient.get<FaceEnrollmentDetail>(
      `/api/v1/face-enrollments/${embeddingId}`
    )
    return response.data
  },

  async enrollFaceTemplate(
    employeeId: number,
    data: FaceEnrollmentCreatePayload
  ): Promise<FaceEnrollmentDetail> {
    const response = await apiClient.post<FaceEnrollmentDetail>(
      `/api/v1/employees/${employeeId}/face-enrollments`,
      data
    )
    return response.data
  },

  async enrollFaceFromImage(
    employeeId: number,
    files: File | File[],
    options?: {
      is_template?: boolean
      sample_count?: number
      is_active?: boolean
    }
  ): Promise<FaceEnrollmentDetail> {
    const formData = new FormData()
    const fileList = Array.isArray(files) ? files : [files]
    if (fileList.length === 1) {
      formData.append('file', fileList[0])
    } else {
      fileList.forEach((f) => formData.append('files', f))
    }
    if (options?.is_template !== undefined) {
      formData.append('is_template', String(options.is_template))
    }
    if (options?.sample_count !== undefined) {
      formData.append('sample_count', String(options.sample_count))
    }
    if (options?.is_active !== undefined) {
      formData.append('is_active', String(options.is_active))
    }
    const response = await apiClient.post<FaceEnrollmentDetail>(
      `/api/v1/employees/${employeeId}/face-enrollments/upload`,
      formData,
      {
        headers: {
          'Content-Type': 'multipart/form-data',
        },
      }
    )
    return response.data
  },

  async deactivateEnrollment(embeddingId: number): Promise<FaceEnrollment> {
    const response = await apiClient.delete<FaceEnrollment>(
      `/api/v1/face-enrollments/${embeddingId}`
    )
    return response.data
  },

  async setPrimaryTemplate(embeddingId: number): Promise<FaceEnrollmentDetail> {
    const response = await apiClient.post<FaceEnrollmentDetail>(
      `/api/v1/face-enrollments/${embeddingId}/set-primary`
    )
    return response.data
  },
}
