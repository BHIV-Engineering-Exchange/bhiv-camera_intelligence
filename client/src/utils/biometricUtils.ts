/**
 * Biometric image validation utilities for AuraFace v1 enrollment uploads.
 * All 512D L2-normalized embeddings are extracted server-side via RetinaFace + AuraFace ONNX.
 */

export function validateVectorL2Norm(vector: number[]): { isValid: boolean; norm: number } {
  if (!vector || vector.length !== 512) {
    return { isValid: false, norm: 0 }
  }

  let sumSq = 0
  for (let i = 0; i < 512; i++) {
    const val = vector[i]
    if (isNaN(val) || !isFinite(val)) {
      return { isValid: false, norm: 0 }
    }
    sumSq += val * val
  }

  const norm = Math.sqrt(sumSq)
  const isValid = norm >= 0.95 && norm <= 1.05
  return { isValid, norm }
}

export const SUPPORTED_IMAGE_TYPES = ['image/jpeg', 'image/png', 'image/webp']
export const MAX_IMAGE_SIZE_BYTES = 5 * 1024 * 1024 // 5MB
