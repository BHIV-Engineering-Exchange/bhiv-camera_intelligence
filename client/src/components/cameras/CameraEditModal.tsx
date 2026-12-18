import React, { useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import {
  X,
  Edit2,
  ShieldAlert,
  AlertCircle,
  Check,
  Building2,
  Lock,
  Wifi,
  RefreshCw,
  CheckCircle2,
} from 'lucide-react'
import { cameraService } from '@/services/cameraService'
import { locationService } from '@/services/locationService'
import type {
  Camera,
  CameraDetail,
  CameraRole,
  StreamType,
  ConnectionStatus,
  CameraTestConnectionResponse,
} from '@/types/api'

interface CameraEditModalProps {
  camera: CameraDetail | Camera | null
  isOpen: boolean
  onClose: () => void
  onSuccess: () => void
}

interface CameraEditFormProps {
  camera: CameraDetail | Camera
  onClose: () => void
  onSuccess: () => void
}

const CameraEditForm: React.FC<CameraEditFormProps> = ({ camera, onClose, onSuccess }) => {
  const [name, setName] = useState(camera.name)
  const [cameraCode, setCameraCode] = useState(camera.camera_code)
  const [locationId, setLocationId] = useState<number | ''>(camera.location_id)
  const [cameraRole, setCameraRole] = useState<CameraRole>(camera.camera_role)
  const [streamType, setStreamType] = useState<StreamType>(camera.stream_type)
  const [streamSecretRef, setStreamSecretRef] = useState(camera.stream_secret_ref || '')
  const [connectionStatus, setConnectionStatus] = useState<ConnectionStatus>(camera.connection_status)
  const [isActive, setIsActive] = useState(camera.is_active)

  const [formError, setFormError] = useState<string | null>(null)
  const [isSubmitting, setIsSubmitting] = useState(false)
  const [isTesting, setIsTesting] = useState(false)
  const [testResult, setTestResult] = useState<CameraTestConnectionResponse | null>(null)

  // Fetch available locations
  const { data: locations = [] } = useQuery({
    queryKey: ['locations'],
    queryFn: () => locationService.getLocations({ is_active: true }),
  })

  // Check if camera has attached workstation zones
  const hasAttachedZones =
    Boolean('workstation_zones' in camera && camera.workstation_zones && camera.workstation_zones.length > 0)

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault()
    setFormError(null)

    const cleanName = name.trim()
    const cleanCode = cameraCode.trim()
    const cleanSecretRef = streamSecretRef.trim()

    if (!cleanName) {
      setFormError('Camera name cannot be empty.')
      return
    }

    if (!cleanCode) {
      setFormError('Camera code cannot be empty.')
      return
    }

    if (!locationId || typeof locationId !== 'number') {
      setFormError('Please select a facility location.')
      return
    }

    // Security check: Reject plaintext inline credentials
    if (
      cleanSecretRef &&
      (/:\/\/[^/]+:[^/]+@/.test(cleanSecretRef) ||
        (cleanSecretRef.includes('@') && cleanSecretRef.split('@')[0].includes(':')))
    ) {
      setFormError(
        'Plaintext credentials or inline authentication (user:pass@) are strictly prohibited. Provide a secret key reference or vault pointer instead.'
      )
      return
    }

    setIsSubmitting(true)

    try {
      await cameraService.updateCamera(camera.id, {
        name: cleanName,
        camera_code: cleanCode,
        location_id: locationId,
        camera_role: cameraRole,
        stream_type: streamType,
        stream_secret_ref: cleanSecretRef ? cleanSecretRef : null,
        connection_status: connectionStatus,
        is_active: isActive,
      })

      if (isActive) {
        try {
          const isDirectUri = /^(rtsp|http|https|onvif):\/\//i.test(cleanSecretRef)
          await cameraService.startCamera(
            camera.id,
            false,
            isDirectUri ? cleanSecretRef : undefined
          )
        } catch {
          // Best-effort Edge sync & reconnect; DB update already succeeded
        }
      }

      onSuccess()
      onClose()
    } catch (err: any) {
      const detail = err.response?.data?.detail
      if (typeof detail === 'string') {
        setFormError(detail)
      } else if (Array.isArray(detail)) {
        setFormError(detail.map((d: any) => d.msg || JSON.stringify(d)).join(', '))
      } else {
        setFormError('Failed to update camera configuration.')
      }
    } finally {
      setIsSubmitting(false)
    }
  }

  const handleTestConnection = async () => {
    setFormError(null)
    setTestResult(null)
    const cleanRef = streamSecretRef.trim()
    const isDirectUri = /^(rtsp|http|https|onvif):\/\//i.test(cleanRef)
    const isWebcamIdx = streamType === 'webcam' && /^\d+$/.test(cleanRef || '0')

    if (!isDirectUri && !isWebcamIdx) {
      setFormError('Enter a direct stream URL (rtsp:// or http://) or webcam index to test live connectivity.')
      return
    }

    setIsTesting(true)
    try {
      const res = await cameraService.testConnection({
        camera_type: streamType === 'file' ? 'rtsp' : streamType,
        stream_url: isDirectUri ? cleanRef : undefined,
        webcam_index: isWebcamIdx ? Number.parseInt(cleanRef || '0', 10) : undefined,
      })
      setTestResult(res)
    } catch (err: any) {
      setFormError(err.response?.data?.detail || 'Connection test failed.')
    } finally {
      setIsTesting(false)
    }
  }

  return (
    <form onSubmit={handleSubmit} className="flex flex-1 flex-col min-h-0 text-xs font-mono">
      <div className="flex-1 overflow-y-auto p-6 space-y-5">
      {formError && (
        <div className="flex items-start gap-2.5 rounded-lg border border-rose-500/30 bg-rose-500/10 p-3 text-rose-300">
          <AlertCircle className="h-4 w-4 shrink-0 mt-0.5 text-rose-400" />
          <div className="text-[11px] leading-relaxed">{formError}</div>
        </div>
      )}

      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
        {/* Camera Name */}
        <div>
          <label className="block text-[11px] font-semibold text-slate-300 uppercase tracking-wider mb-1">
            Camera Name <span className="text-rose-400">*</span>
          </label>
          <input
            type="text"
            required
            maxLength={150}
            value={name}
            onChange={(e) => setName(e.target.value)}
            className="w-full rounded-md border border-[#243044] bg-[#111722] px-3 py-2 text-slate-100 placeholder-slate-500 focus:border-cyan-500 focus:outline-none focus:ring-1 focus:ring-cyan-500 transition-colors"
          />
        </div>

        {/* Camera Code */}
        <div>
          <label className="block text-[11px] font-semibold text-slate-300 uppercase tracking-wider mb-1">
            Camera Code (Unique) <span className="text-rose-400">*</span>
          </label>
          <input
            type="text"
            required
            maxLength={100}
            value={cameraCode}
            onChange={(e) => setCameraCode(e.target.value)}
            className="w-full rounded-md border border-[#243044] bg-[#111722] px-3 py-2 text-slate-100 placeholder-slate-500 focus:border-cyan-500 focus:outline-none focus:ring-1 focus:ring-cyan-500 transition-colors"
          />
        </div>

        {/* Facility Location */}
        <div>
          <label className="block text-[11px] font-semibold text-slate-300 uppercase tracking-wider mb-1">
            Facility Location <span className="text-rose-400">*</span>
          </label>
          <select
            required
            disabled={hasAttachedZones}
            value={locationId}
            onChange={(e) => setLocationId(e.target.value ? Number(e.target.value) : '')}
            className="w-full rounded-md border border-[#243044] bg-[#111722] px-3 py-2 text-slate-100 focus:border-cyan-500 focus:outline-none focus:ring-1 focus:ring-cyan-500 disabled:opacity-50 disabled:cursor-not-allowed transition-colors"
          >
            <option value="">Select location...</option>
            {locations.map((loc) => (
              <option key={loc.id} value={loc.id}>
                {loc.name} (ID: {loc.id})
              </option>
            ))}
          </select>
          {hasAttachedZones && (
            <p className="mt-1 text-[10px] text-amber-400/90 flex items-center gap-1">
              <Building2 className="h-3 w-3 shrink-0" />
              Cannot move location while workstation zones are attached.
            </p>
          )}
        </div>

        {/* Camera Role */}
        <div>
          <label className="block text-[11px] font-semibold text-slate-300 uppercase tracking-wider mb-1">
            Functional Role <span className="text-rose-400">*</span>
          </label>
          <select
            value={cameraRole}
            onChange={(e) => setCameraRole(e.target.value as CameraRole)}
            className="w-full rounded-md border border-[#243044] bg-[#111722] px-3 py-2 text-slate-100 focus:border-cyan-500 focus:outline-none focus:ring-1 focus:ring-cyan-500 transition-colors"
          >
            <option value="general">General Surveillance</option>
            <option value="entry_exit">Entry / Exit Gate (Attendance)</option>
            <option value="workstation">Workstation Occupancy</option>
            <option value="perimeter">Perimeter Boundary</option>
          </select>
        </div>

        {/* Stream Protocol */}
        <div>
          <label className="block text-[11px] font-semibold text-slate-300 uppercase tracking-wider mb-1">
            Stream Protocol <span className="text-rose-400">*</span>
          </label>
          <select
            value={streamType}
            onChange={(e) => setStreamType(e.target.value as StreamType)}
            className="w-full rounded-md border border-[#243044] bg-[#111722] px-3 py-2 text-slate-100 focus:border-cyan-500 focus:outline-none focus:ring-1 focus:ring-cyan-500 transition-colors"
          >
            <option value="rtsp">RTSP (Real-Time Streaming Protocol)</option>
            <option value="webcam">USB / Local Webcam</option>
            <option value="file">Local Video File Source</option>
            <option value="onvif">ONVIF IP Camera Profile</option>
          </select>
        </div>

        {/* Connection Status */}
        <div>
          <label className="block text-[11px] font-semibold text-slate-300 uppercase tracking-wider mb-1">
            Connection Status
          </label>
          <select
            value={connectionStatus}
            onChange={(e) =>
              setConnectionStatus(e.target.value as ConnectionStatus)
            }
            className="w-full rounded-md border border-[#243044] bg-[#111722] px-3 py-2 text-slate-100 focus:border-cyan-500 focus:outline-none focus:ring-1 focus:ring-cyan-500 transition-colors"
          >
            <option value="unknown">Unknown</option>
            <option value="online">Online</option>
            <option value="offline">Offline</option>
            <option value="degraded">Degraded</option>
          </select>
        </div>
      </div>

      {/* Stream Secret Reference Pointer */}
      <div>
        <div className="flex items-center justify-between mb-1">
          <label className="block text-[11px] font-semibold text-slate-300 uppercase tracking-wider flex items-center gap-1.5">
            <Lock className="h-3 w-3 text-cyan-400" />
            Stream URL or Secret Reference
          </label>
          <span className="text-[10px] text-slate-500">RTSP / HTTP URL OR SECRET KEY</span>
        </div>
        <div className="flex gap-2">
          <input
            type="text"
            maxLength={255}
            placeholder="e.g. rtsp://192.168.1.106:8554 or SECRET_CAM_LOBBY_RTSP"
            value={streamSecretRef}
            onChange={(e) => {
              setStreamSecretRef(e.target.value)
              setTestResult(null)
            }}
            className="flex-1 rounded-md border border-[#243044] bg-[#111722] px-3 py-2 text-slate-100 placeholder-slate-500 focus:border-cyan-500 focus:outline-none focus:ring-1 focus:ring-cyan-500 transition-colors"
          />
          <button
            type="button"
            onClick={handleTestConnection}
            disabled={isTesting}
            className="flex shrink-0 items-center gap-1.5 rounded-md border border-cyan-500/30 bg-cyan-500/10 px-3 py-2 text-[11px] font-semibold text-cyan-300 hover:bg-cyan-500/20 disabled:opacity-50 transition-colors"
          >
            {isTesting ? (
              <RefreshCw className="h-3.5 w-3.5 animate-spin" />
            ) : (
              <Wifi className="h-3.5 w-3.5" />
            )}
            <span>Test</span>
          </button>
        </div>
        {testResult && (
          <div
            className={`mt-2 flex items-center gap-2 rounded-md border px-3 py-2 text-[11px] ${
              testResult.connected
                ? 'border-emerald-500/30 bg-emerald-500/10 text-emerald-300'
                : 'border-amber-500/30 bg-amber-500/10 text-amber-300'
            }`}
          >
            {testResult.connected ? (
              <CheckCircle2 className="h-3.5 w-3.5 shrink-0 text-emerald-400" />
            ) : (
              <AlertCircle className="h-3.5 w-3.5 shrink-0 text-amber-400" />
            )}
            <span>{testResult.message}</span>
          </div>
        )}
        <p className="mt-1.5 text-[10px] text-slate-400 flex items-start gap-1">
          <ShieldAlert className="h-3 w-3 text-amber-400 shrink-0 mt-0.5" />
          <span>
            <strong>Security Policy:</strong> Never store plaintext passwords. Provide an environment variable name or vault key.
          </span>
        </p>
      </div>

      {/* Active Status Toggle */}
      <div className="flex items-center justify-between rounded-lg border border-[#1e2633] bg-[#0f141d] p-3">
        <div>
          <p className="text-xs font-semibold text-slate-200">Active Sensor Status</p>
          <p className="text-[11px] text-slate-400">
            Determines whether AI Engine ingests frames and logs detection events
          </p>
        </div>
        <label className="relative inline-flex items-center cursor-pointer">
          <input
            type="checkbox"
            checked={isActive}
            onChange={(e) => setIsActive(e.target.checked)}
            className="sr-only peer"
          />
          <div className="w-11 h-6 bg-slate-700 peer-focus:outline-none rounded-full peer peer-checked:after:translate-x-full peer-checked:after:border-white after:content-[''] after:absolute after:top-[2px] after:start-[2px] after:bg-white after:border-slate-300 after:border after:rounded-full after:h-5 after:w-5 after:transition-all peer-checked:bg-cyan-600"></div>
        </label>
      </div>

      </div>

      {/* Footer Actions */}
      <div className="flex shrink-0 items-center justify-end gap-3 border-t border-[#1b2331] bg-[#090d14] px-6 py-4">
        <button
          type="button"
          onClick={onClose}
          disabled={isSubmitting}
          className="rounded-md border border-[#243044] bg-[#111722] px-4 py-2 text-xs font-medium text-slate-300 hover:bg-[#18202d] hover:text-white transition-colors"
        >
          Cancel
        </button>
        <button
          type="submit"
          disabled={isSubmitting}
          className="flex items-center gap-1.5 rounded-md bg-cyan-600 px-4 py-2 text-xs font-semibold text-white hover:bg-cyan-500 disabled:opacity-50 disabled:cursor-not-allowed transition-colors"
        >
          {isSubmitting ? (
            <>
              <span className="h-3.5 w-3.5 animate-spin rounded-full border-2 border-white border-t-transparent" />
              <span>Saving Changes...</span>
            </>
          ) : (
            <>
              <Check className="h-3.5 w-3.5" />
              <span>Update Camera</span>
            </>
          )}
        </button>
      </div>
    </form>
  )
}

export const CameraEditModal: React.FC<CameraEditModalProps> = ({
  camera,
  isOpen,
  onClose,
  onSuccess,
}) => {
  if (!isOpen || !camera) return null

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/80 backdrop-blur-sm p-4">
      <div className="relative flex flex-col max-h-[90vh] w-full max-w-2xl rounded-xl border border-[#222d3f] bg-[#0c1017] shadow-2xl overflow-hidden">
        {/* Header */}
        <div className="flex shrink-0 items-center justify-between border-b border-[#1b2331] px-6 py-4 bg-[#090d14]">
          <div className="flex items-center gap-2.5">
            <div className="flex h-8 w-8 items-center justify-center rounded-lg border border-cyan-500/30 bg-cyan-500/10 text-cyan-400">
              <Edit2 className="h-4 w-4" />
            </div>
            <div>
              <h2 className="text-base font-bold text-slate-100 font-mono tracking-wide">
                CONFIGURE CAMERA: {camera.camera_code}
              </h2>
              <p className="text-xs text-slate-400">
                Update stream endpoints, roles, and location bindings
              </p>
            </div>
          </div>
          <button
            onClick={onClose}
            className="rounded-lg p-1.5 text-slate-400 hover:bg-[#1a2230] hover:text-white transition-colors"
          >
            <X className="h-5 w-5" />
          </button>
        </div>

        {/* Remounted Form with clean initial state */}
        <CameraEditForm
          key={camera.id}
          camera={camera}
          onClose={onClose}
          onSuccess={onSuccess}
        />
      </div>
    </div>
  )
}
