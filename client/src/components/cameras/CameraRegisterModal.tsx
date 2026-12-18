import React, { useState, useMemo } from 'react'
import { useNavigate } from 'react-router-dom'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import {
  X,
  Camera,
  Video,
  Webcam,
  Radio,
  HardDrive,
  FileVideo,
  Plus,
  ChevronDown,
  ChevronRight,
  CheckCircle2,
  AlertCircle,
  AlertTriangle,
  RefreshCw,
  Wifi,
  ExternalLink,
  MapPin,
  Shield,
} from 'lucide-react'
import { cameraService } from '@/services/cameraService'
import { locationService } from '@/services/locationService'
import { dvrService } from '@/services/dvrService'
import { cn } from '@/lib/utils'
import type {
  CameraDetail,
  CameraRole,
  DVRVendorProfile,
  QuickCameraType,
  CameraTestConnectionResponse,
} from '@/types/api'

interface CameraRegisterModalProps {
  isOpen: boolean
  onClose: () => void
  onSuccess: () => void
}

type AuthMode = 'none' | 'credentials' | 'secret_ref'

interface ActivationResult {
  camera: CameraDetail
  locationName: string
  status: 'online' | 'connecting' | 'offline' | 'error' | 'consent_required'
  message: string
  edgeOnline: boolean
  transientStreamUri?: string | null
  grantConsent?: boolean
}

const CAMERA_TYPES: {
  id: QuickCameraType
  label: string
  hint: string
  icon: React.ElementType
}[] = [
  { id: 'rtsp', label: 'RTSP / IP', hint: 'Network camera stream', icon: Video },
  { id: 'webcam', label: 'Webcam', hint: 'USB or built-in camera', icon: Webcam },
  { id: 'onvif', label: 'ONVIF', hint: 'Standard ONVIF profile', icon: Radio },
  { id: 'dvr', label: 'DVR / NVR', hint: 'Recorder channel', icon: HardDrive },
  { id: 'file', label: 'Video File', hint: 'Local test video', icon: FileVideo },
]

const VENDOR_PROFILES: { value: DVRVendorProfile; label: string }[] = [
  { value: 'hikvision', label: 'Hikvision' },
  { value: 'dahua', label: 'Dahua / CP Plus' },
  { value: 'uniview', label: 'Uniview' },
  { value: 'hanwha', label: 'Hanwha' },
  { value: 'onvif', label: 'ONVIF' },
  { value: 'custom_rtsp', label: 'Custom RTSP Template' },
]

const COMMON_TIMEZONES = [
  'UTC',
  'Asia/Kolkata',
  'America/New_York',
  'America/Chicago',
  'America/Los_Angeles',
  'Europe/London',
  'Europe/Berlin',
  'Asia/Dubai',
  'Asia/Singapore',
  'Asia/Tokyo',
]

function detectBrowserTimezone(): string {
  try {
    const tz = Intl.DateTimeFormat().resolvedOptions().timeZone
    if (tz) return tz
  } catch {
    // Fallback below
  }
  return 'UTC'
}

function slugCode(prefix: string, input: string): string {
  const cleaned = input
    .toUpperCase()
    .replace(/[^A-Z0-9]+/g, '-')
    .replace(/^-+|-+$/g, '')
    .slice(0, 24)
  return cleaned ? `${prefix}-${cleaned}` : `${prefix}-01`
}

function buildStreamUriWithCreds(baseUrl: string, username: string, password: string): string {
  const cleanUrl = baseUrl.trim()
  if (!username.trim() || !cleanUrl.includes('://')) return cleanUrl
  try {
    const u = new URL(cleanUrl)
    u.username = username.trim()
    u.password = password
    return u.toString()
  } catch {
    const [scheme, rest] = cleanUrl.split('://', 2)
    return `${scheme}://${encodeURIComponent(username.trim())}:${encodeURIComponent(password)}@${rest}`
  }
}

function parseErrorMessage(err: unknown, fallback: string): string {
  const apiErr = err as { response?: { data?: { detail?: unknown } }; message?: string }
  const detail = apiErr?.response?.data?.detail
  if (typeof detail === 'string') return detail
  if (Array.isArray(detail)) {
    return detail
      .map((item) => {
        if (typeof item === 'object' && item !== null && 'msg' in item) {
          return String((item as { msg?: unknown }).msg ?? '')
        }
        return JSON.stringify(item)
      })
      .filter(Boolean)
      .join(', ')
  }
  if (apiErr?.message) return apiErr.message
  return fallback
}

export const CameraRegisterModal: React.FC<CameraRegisterModalProps> = ({
  isOpen,
  onClose,
  onSuccess,
}) => {
  const navigate = useNavigate()
  const queryClient = useQueryClient()

  // Core camera identity
  const [name, setName] = useState('')
  const [cameraType, setCameraType] = useState<QuickCameraType>('rtsp')
  const [cameraCode, setCameraCode] = useState('')
  const [codeEditedManually, setCodeEditedManually] = useState(false)

  // Location & inline location creation
  const [selectedLocationId, setSelectedLocationId] = useState<number | ''>('')
  const [showInlineLocation, setShowInlineLocation] = useState(false)
  const [newLocName, setNewLocName] = useState('')
  const [newLocTimezone, setNewLocTimezone] = useState<string>(() => detectBrowserTimezone())
  const [newLocAddress, setNewLocAddress] = useState('')
  const [createdInlineLocationId, setCreatedInlineLocationId] = useState<number | null>(null)

  // RTSP / ONVIF / File config
  const [streamUrl, setStreamUrl] = useState('')
  const [onvifHost, setOnvifHost] = useState('')
  const [onvifPort, setOnvifPort] = useState('554')
  const [onvifPath, setOnvifPath] = useState('/stream1')
  const [authMode, setAuthMode] = useState<AuthMode>('none')
  const [username, setUsername] = useState('')
  const [password, setPassword] = useState('')
  const [secretRef, setSecretRef] = useState('')
  const [filePath, setFilePath] = useState('')

  // Webcam config
  const [webcamSelection, setWebcamSelection] = useState('0')
  const [customWebcamIndex, setCustomWebcamIndex] = useState('0')
  const [grantWebcamConsent, setGrantWebcamConsent] = useState(true)

  // DVR / NVR config
  const [selectedDvrId, setSelectedDvrId] = useState<number | ''>('')
  const [showInlineDvr, setShowInlineDvr] = useState(false)
  const [createdInlineDvrId, setCreatedInlineDvrId] = useState<number | null>(null)
  const [newDvrName, setNewDvrName] = useState('')
  const [newDvrVendor, setNewDvrVendor] = useState<DVRVendorProfile>('hikvision')
  const [newDvrHost, setNewDvrHost] = useState('')
  const [newDvrRtspPort, setNewDvrRtspPort] = useState('554')
  const [newDvrChannelCount, setNewDvrChannelCount] = useState('8')
  const [newDvrCredRef, setNewDvrCredRef] = useState('')
  const [newDvrPathTemplate, setNewDvrPathTemplate] = useState('')
  const [dvrChannelNumber, setDvrChannelNumber] = useState<number>(1)
  const [dvrStreamVariant, setDvrStreamVariant] = useState<'substream' | 'mainstream'>('substream')

  // Collapsed Advanced Settings
  const [showAdvanced, setShowAdvanced] = useState(false)
  const [cameraRole, setCameraRole] = useState<CameraRole>('general')
  const [isActive, setIsActive] = useState(true)

  // Form & Lifecycle state
  const [formError, setFormError] = useState<string | null>(null)
  const [isTesting, setIsTesting] = useState(false)
  const [testResult, setTestResult] = useState<CameraTestConnectionResponse | null>(null)
  const [isSubmitting, setIsSubmitting] = useState(false)
  const [isRetryingStart, setIsRetryingStart] = useState(false)
  const [activation, setActivation] = useState<ActivationResult | null>(null)

  // Fetch active locations
  const { data: locations = [], isLoading: locationsLoading } = useQuery({
    queryKey: ['locations', 'quick-add'],
    queryFn: () => locationService.getLocations({ is_active: true }),
    enabled: isOpen,
  })

  // Fetch accessible DVR/NVR devices when DVR camera type is selected
  const { data: dvrData, isLoading: dvrLoading } = useQuery({
    queryKey: ['dvr-devices', 'quick-add', selectedLocationId],
    queryFn: () =>
      dvrService.getDvrDevices({
        page: 1,
        size: 100,
        is_active: true,
        location_id:
          !showInlineLocation && typeof selectedLocationId === 'number'
            ? selectedLocationId
            : undefined,
      }),
    enabled: isOpen && cameraType === 'dvr',
  })

  const dvrDevices = useMemo(() => dvrData?.items ?? [], [dvrData])

  // Derived defaults eliminate cascading setState-in-effect warnings
  const effectiveShowInlineLocation =
    showInlineLocation || (!locationsLoading && locations.length === 0)
  const effectiveLocationId: number | '' =
    selectedLocationId !== '' ? selectedLocationId : (locations[0]?.id ?? '')

  const effectiveShowInlineDvr =
    showInlineDvr || (!dvrLoading && dvrDevices.length === 0 && createdInlineDvrId === null)
  const effectiveDvrSelectionId: number | '' =
    selectedDvrId !== '' ? selectedDvrId : (dvrDevices[0]?.id ?? '')

  // Fetch assigned channels for selected DVR so occupied channels cannot be picked accidentally
  const effectiveDvrId =
    typeof effectiveDvrSelectionId === 'number' ? effectiveDvrSelectionId : createdInlineDvrId
  const { data: existingDvrChannels = [] } = useQuery({
    queryKey: ['dvr-channels', effectiveDvrId],
    queryFn: () => dvrService.listChannels(effectiveDvrId!),
    enabled: isOpen && cameraType === 'dvr' && !effectiveShowInlineDvr && effectiveDvrId !== null,
  })

  const usedChannelNumbers = useMemo(
    () => new Set(existingDvrChannels.map((c) => c.channel_number).filter(Boolean)),
    [existingDvrChannels]
  )

  const selectedDvr = useMemo(
    () => dvrDevices.find((d) => d.id === effectiveDvrSelectionId) || null,
    [dvrDevices, effectiveDvrSelectionId]
  )

  const effectiveDvrChannel = useMemo(() => {
    if (!selectedDvr || !usedChannelNumbers.has(dvrChannelNumber)) return dvrChannelNumber
    for (let ch = 1; ch <= selectedDvr.channel_count; ch += 1) {
      if (!usedChannelNumbers.has(ch)) return ch
    }
    return dvrChannelNumber
  }, [selectedDvr, usedChannelNumbers, dvrChannelNumber])

  if (!isOpen) return null

  const resetAll = () => {
    setName('')
    setCameraType('rtsp')
    setCameraCode('')
    setCodeEditedManually(false)
    setSelectedLocationId(locations.length > 0 ? locations[0].id : '')
    setShowInlineLocation(locations.length === 0)
    setNewLocName('')
    setNewLocTimezone(detectBrowserTimezone())
    setNewLocAddress('')
    setCreatedInlineLocationId(null)
    setStreamUrl('')
    setOnvifHost('')
    setOnvifPort('554')
    setOnvifPath('/stream1')
    setAuthMode('none')
    setUsername('')
    setPassword('')
    setSecretRef('')
    setFilePath('')
    setWebcamSelection('0')
    setCustomWebcamIndex('0')
    setGrantWebcamConsent(true)
    setSelectedDvrId('')
    setShowInlineDvr(false)
    setCreatedInlineDvrId(null)
    setNewDvrName('')
    setNewDvrVendor('hikvision')
    setNewDvrHost('')
    setNewDvrRtspPort('554')
    setNewDvrChannelCount('8')
    setNewDvrCredRef('')
    setNewDvrPathTemplate('')
    setDvrChannelNumber(1)
    setDvrStreamVariant('substream')
    setShowAdvanced(false)
    setCameraRole('general')
    setIsActive(true)
    setFormError(null)
    setTestResult(null)
    setActivation(null)
  }

  const handleClose = () => {
    if (isSubmitting || isRetryingStart) return
    resetAll()
    onClose()
  }

  const effectiveWebcamIndex = (): number => {
    const raw = webcamSelection === 'custom' ? customWebcamIndex : webcamSelection
    const parsed = Number.parseInt(raw, 10)
    return Number.isFinite(parsed) && parsed >= 0 ? parsed : 0
  }

  const resolvedNetworkUrl = (): string => {
    if (cameraType === 'rtsp') {
      return streamUrl.trim()
    }
    if (cameraType === 'onvif') {
      const host = onvifHost.trim()
      if (!host) return ''
      if (host.includes('://')) return host
      const port = onvifPort.trim() || '554'
      const path = onvifPath.trim().startsWith('/') ? onvifPath.trim() : `/${onvifPath.trim()}`
      return `rtsp://${host}:${port}${path}`
    }
    if (cameraType === 'file') {
      return filePath.trim()
    }
    return ''
  }

  const containsInlineCredentials = (val: string): boolean => {
    return /:\/\/[^/]+:[^/]+@/.test(val) || (val.includes('@') && val.split('@')[0].includes(':'))
  }

  // Handle pasted rtsp://user:pass@host cleanly by separating into URL + credentials
  const handleStreamUrlChange = (val: string) => {
    const trimmed = val.trim()
    if (/^([a-zA-Z]+):\/\/([^:/@]+):([^@]+)@(.+)$/.test(trimmed)) {
      const match = trimmed.match(/^([a-zA-Z]+):\/\/([^:/@]+):([^@]+)@(.+)$/)
      if (match) {
        setStreamUrl(`${match[1]}://${match[4]}`)
        setAuthMode('credentials')
        setUsername(decodeURIComponent(match[2]))
        setPassword(decodeURIComponent(match[3]))
        setTestResult(null)
        return
      }
    }
    setStreamUrl(val)
    setTestResult(null)
  }

  const buildComputedCode = (): string => {
    const manual = cameraCode.trim()
    if (manual) return manual
    const base = slugCode(cameraType === 'dvr' ? 'DVR' : 'CAM', name || 'SENSOR')
    return `${base}-${Math.floor(100 + Math.random() * 900)}`
  }

  const buildSecretRefAndRuntimeUri = (finalCode: string): {
    secretRefToSave: string | null
    runtimeUri: string | null
  } => {
    if (cameraType === 'webcam') {
      const idx = effectiveWebcamIndex()
      return { secretRefToSave: String(idx), runtimeUri: String(idx) }
    }
    if (cameraType === 'file') {
      const cleanPath = filePath.trim()
      return { secretRefToSave: cleanPath || null, runtimeUri: cleanPath || null }
    }
    if (cameraType === 'rtsp' || cameraType === 'onvif') {
      const baseUrl = resolvedNetworkUrl()
      if (authMode === 'secret_ref') {
        return { secretRefToSave: secretRef.trim() || null, runtimeUri: null }
      }
      if (authMode === 'credentials') {
        const safeKey =
          secretRef.trim() ||
          `${finalCode.toUpperCase().replace(/[^A-Z0-9]+/g, '_')}_URI`
        const fullUri =
          baseUrl && username.trim()
            ? buildStreamUriWithCreds(baseUrl, username, password)
            : baseUrl || null
        return { secretRefToSave: safeKey, runtimeUri: fullUri }
      }
      // Open stream without credentials: store sanitized URL in stream_secret_ref when within 255 chars
      const safeKey = `${finalCode.toUpperCase().replace(/[^A-Z0-9]+/g, '_')}_URI`
      const cleanRef =
        secretRef.trim() ||
        (baseUrl && !containsInlineCredentials(baseUrl)
          ? baseUrl.length <= 255
            ? baseUrl
            : safeKey
          : null)
      return { secretRefToSave: cleanRef, runtimeUri: baseUrl || null }
    }
    return { secretRefToSave: secretRef.trim() || null, runtimeUri: null }
  }

  const validateMainForm = (): string | null => {
    if (!name.trim()) return 'Camera name is required.'

    if (effectiveShowInlineLocation) {
      if (!newLocName.trim()) return 'New location name is required.'
    } else if (!effectiveLocationId && createdInlineLocationId === null) {
      return 'Select a facility location or create one inline.'
    }

    if (cameraType === 'webcam') {
      const raw = webcamSelection === 'custom' ? customWebcamIndex : webcamSelection
      const idx = Number.parseInt(raw, 10)
      if (!Number.isFinite(idx) || idx < 0 || idx > 16) {
        return 'Webcam device index must be an integer between 0 and 16.'
      }
    } else if (cameraType === 'rtsp') {
      if (authMode === 'secret_ref') {
        if (!secretRef.trim() && !streamUrl.trim()) {
          return 'Enter an RTSP stream URL or a secret reference key.'
        }
      } else if (!streamUrl.trim()) {
        return 'Stream URL is required for RTSP / IP cameras (e.g. rtsp://192.168.1.50:554/stream1).'
      }
      if (authMode === 'credentials' && !username.trim()) {
        return 'Username is required when credential authentication is selected.'
      }
      if (containsInlineCredentials(secretRef)) {
        return 'Plaintext credentials (user:password@) are not allowed inside a Secret Reference Key.'
      }
    } else if (cameraType === 'onvif') {
      if (authMode === 'secret_ref' && !secretRef.trim() && !onvifHost.trim()) {
        return 'Enter the ONVIF device host/URL or a secret reference key.'
      } else if (authMode !== 'secret_ref' && !onvifHost.trim()) {
        return 'ONVIF device host IP or RTSP URL is required.'
      }
      if (authMode === 'credentials' && !username.trim()) {
        return 'Username is required when credential authentication is selected.'
      }
    } else if (cameraType === 'file') {
      if (!filePath.trim()) {
        return 'Local video file path is required.'
      }
    } else if (cameraType === 'dvr') {
      if (effectiveShowInlineDvr) {
        if (!newDvrName.trim()) return 'DVR/NVR device name is required.'
        if (!newDvrHost.trim()) return 'DVR/NVR host IP or hostname is required.'
        const chCount = Number.parseInt(newDvrChannelCount, 10)
        if (!Number.isFinite(chCount) || chCount < 1 || chCount > 128) {
          return 'DVR/NVR channel count must be between 1 and 128.'
        }
        if (effectiveDvrChannel < 1 || effectiveDvrChannel > chCount) {
          return `Selected channel (${effectiveDvrChannel}) exceeds DVR channel count (${chCount}).`
        }
        if (newDvrVendor === 'custom_rtsp' && !newDvrPathTemplate.trim()) {
          return 'Custom RTSP template path (e.g. /live/{channel}/{stream_type}) is required.'
        }
        if (containsInlineCredentials(newDvrCredRef)) {
          return 'Plaintext credentials are prohibited in DVR credential secret reference.'
        }
      } else if (!effectiveDvrSelectionId && createdInlineDvrId === null) {
        return 'Select an existing DVR/NVR device or register one inline.'
      } else if (usedChannelNumbers.has(effectiveDvrChannel)) {
        return `Channel ${effectiveDvrChannel} is already assigned on the selected DVR device.`
      }
    }

    return null
  }

  const handleTestConnection = async () => {
    setFormError(null)
    setTestResult(null)

    if (cameraType === 'dvr' && effectiveShowInlineDvr) {
      setTestResult({
        connected: false,
        edge_online: false,
        status: 'invalid',
        message: 'Register or select an existing DVR device first, or test after creation.',
      })
      return
    }

    setIsTesting(true)
    try {
      const payload =
        cameraType === 'webcam'
          ? { camera_type: cameraType, webcam_index: effectiveWebcamIndex() }
          : cameraType === 'dvr'
          ? {
              camera_type: cameraType,
              dvr_device_id:
                typeof effectiveDvrSelectionId === 'number'
                  ? effectiveDvrSelectionId
                  : createdInlineDvrId,
              channel_number: effectiveDvrChannel,
              stream_variant: dvrStreamVariant,
            }
          : {
              camera_type: cameraType,
              stream_url: resolvedNetworkUrl() || null,
              stream_secret_ref: secretRef.trim() || null,
              username: authMode === 'credentials' ? username.trim() || null : null,
              password: authMode === 'credentials' ? password || null : null,
            }

      const res = await cameraService.testConnection(payload)
      setTestResult(res)
    } catch (err) {
      setTestResult({
        connected: false,
        edge_online: false,
        status: 'error',
        message: parseErrorMessage(err, 'Connection probe failed.'),
      })
    } finally {
      setIsTesting(false)
    }
  }

  const activateOnEdge = async (
    cam: CameraDetail,
    locName: string,
    runtimeUri: string | null,
    consent: boolean
  ) => {
    try {
      const startRes = await cameraService.startCamera(cam.id, consent, runtimeUri)
      const conn = startRes.connection_status
      if (conn === 'online') {
        setActivation({
          camera: cam,
          locationName: locName,
          status: 'online',
          message: 'Stream connected and actively ingesting frames on Edge.',
          edgeOnline: true,
          transientStreamUri: runtimeUri,
          grantConsent: consent,
        })
      } else if (conn === 'offline' || conn === 'error') {
        setActivation({
          camera: cam,
          locationName: locName,
          status: 'offline',
          message:
            startRes.last_error ||
            'Camera registered, but Edge could not open the video source.',
          edgeOnline: true,
          transientStreamUri: runtimeUri,
          grantConsent: consent,
        })
      } else {
        setActivation({
          camera: cam,
          locationName: locName,
          status: 'connecting',
          message:
            startRes.last_error ||
            'Camera registered and synced to Edge. Stream is initializing.',
          edgeOnline: true,
          transientStreamUri: runtimeUri,
          grantConsent: consent,
        })
      }
    } catch (err) {
      const msg = parseErrorMessage(
        err,
        'Camera registered, but Edge Ingestion Service could not start the stream.'
      )
      const isOffline =
        msg.toLowerCase().includes('offline') || msg.toLowerCase().includes('unreachable')
      const isConsent = msg.toLowerCase().includes('consent')
      setActivation({
        camera: cam,
        locationName: locName,
        status: isConsent ? 'consent_required' : isOffline ? 'offline' : 'error',
        message: msg,
        edgeOnline: !isOffline,
        transientStreamUri: runtimeUri,
        grantConsent: consent,
      })
    }
  }

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault()
    setFormError(null)

    const validationError = validateMainForm()
    if (validationError) {
      setFormError(validationError)
      return
    }

    setIsSubmitting(true)
    try {
      // Step 1: Resolve or create location inline (no duplicate creation if retrying)
      let targetLocationId: number
      let resolvedLocationName = ''

      if (effectiveShowInlineLocation) {
        if (createdInlineLocationId !== null) {
          targetLocationId = createdInlineLocationId
          resolvedLocationName = newLocName.trim()
        } else {
          const createdLoc = await locationService.createLocation({
            name: newLocName.trim(),
            address: newLocAddress.trim() || null,
            timezone: newLocTimezone.trim() || 'UTC',
            is_active: true,
          })
          targetLocationId = createdLoc.id
          resolvedLocationName = createdLoc.name
          setCreatedInlineLocationId(createdLoc.id)
          setSelectedLocationId(createdLoc.id)
          await queryClient.invalidateQueries({ queryKey: ['locations'] })
        }
      } else {
        targetLocationId = Number(effectiveLocationId)
        resolvedLocationName =
          locations.find((l) => l.id === targetLocationId)?.name || `Location #${targetLocationId}`
      }

      const finalCode = buildComputedCode()

      // Step 2: Register camera (or DVR device + channel)
      let registeredCamera: CameraDetail
      let runtimeUri: string | null = null

      if (cameraType === 'dvr') {
        let dvrIdToUse: number
        if (effectiveShowInlineDvr) {
          if (createdInlineDvrId !== null) {
            dvrIdToUse = createdInlineDvrId
          } else {
            const dvrCode = slugCode('DVR', newDvrName)
            const createdDvr = await dvrService.createDvrDevice({
              name: newDvrName.trim(),
              device_code: dvrCode,
              location_id: targetLocationId,
              vendor_profile: newDvrVendor,
              host: newDvrHost.trim(),
              rtsp_port: Number.parseInt(newDvrRtspPort, 10) || 554,
              channel_count: Number.parseInt(newDvrChannelCount, 10) || 8,
              credential_secret_ref: newDvrCredRef.trim() || null,
              rtsp_path_template:
                newDvrVendor === 'custom_rtsp' ? newDvrPathTemplate.trim() || null : null,
              substream_enabled: true,
              is_active: true,
            })
            dvrIdToUse = createdDvr.id
            setCreatedInlineDvrId(createdDvr.id)
            setSelectedDvrId(createdDvr.id)
            await queryClient.invalidateQueries({ queryKey: ['dvr-devices'] })
          }
        } else {
          dvrIdToUse = Number(effectiveDvrSelectionId || createdInlineDvrId)
        }

        const createdCh = await dvrService.createChannel(dvrIdToUse, {
          channel_number: effectiveDvrChannel,
          name: name.trim(),
          camera_code: codeEditedManually && cameraCode.trim() ? cameraCode.trim() : null,
          camera_role: cameraRole,
          stream_type: 'rtsp',
          is_active: isActive,
        })
        registeredCamera = {
          ...createdCh,
          workstation_zones: [],
        }
      } else {
        const { secretRefToSave, runtimeUri: computedRuntime } =
          buildSecretRefAndRuntimeUri(finalCode)
        runtimeUri = computedRuntime

        registeredCamera = await cameraService.createCamera({
          name: name.trim(),
          camera_code: finalCode,
          location_id: targetLocationId,
          camera_role: cameraRole,
          stream_type: cameraType,
          stream_secret_ref: secretRefToSave,
          connection_status: 'unknown',
          is_active: isActive,
        })
      }

      // Refresh cameras list right away
      onSuccess()
      await queryClient.invalidateQueries({ queryKey: ['cameras'] })

      // Step 3: Trigger Edge sync & start stream where active
      if (!isActive) {
        setActivation({
          camera: registeredCamera,
          locationName: resolvedLocationName,
          status: 'offline',
          message: 'Camera registered in inactive state. Activate it anytime to start streaming.',
          edgeOnline: true,
        })
      } else {
        await activateOnEdge(
          registeredCamera,
          resolvedLocationName,
          runtimeUri,
          cameraType === 'webcam' ? grantWebcamConsent : false
        )
      }
    } catch (err) {
      setFormError(parseErrorMessage(err, 'Failed to register camera. Check fields and retry.'))
    } finally {
      setIsSubmitting(false)
    }
  }

  const handleRetryActivation = async () => {
    if (!activation) return
    setIsRetryingStart(true)
    try {
      // Strictly reuses existing camera ID; never calls createCamera again
      await activateOnEdge(
        activation.camera,
        activation.locationName,
        activation.transientStreamUri ?? null,
        activation.grantConsent ?? false
      )
      await queryClient.invalidateQueries({ queryKey: ['cameras'] })
    } finally {
      setIsRetryingStart(false)
    }
  }

  const handleGoToLive = () => {
    const targetId = activation?.camera.id
    resetAll()
    onClose()
    navigate(targetId ? `/live?cameraId=${targetId}` : '/live')
  }

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/80 backdrop-blur-sm p-4 overflow-y-auto">
      <div className="relative w-full max-w-xl rounded-xl border border-[#222d3f] bg-[#0c1017] shadow-2xl overflow-hidden my-6">
        {/* Header */}
        <div className="flex items-center justify-between border-b border-[#1b2331] px-5 py-3.5 bg-[#090d14]">
          <div className="flex items-center gap-2.5">
            <div className="flex h-8 w-8 items-center justify-center rounded-lg border border-emerald-500/30 bg-emerald-500/10 text-emerald-400">
              <Camera className="h-4 w-4" />
            </div>
            <div>
              <h2 className="text-sm font-bold text-slate-100 tracking-wide">
                Add Camera
              </h2>
              <p className="text-[11px] text-slate-400">
                Connect a camera, bind location, and start live AI ingestion
              </p>
            </div>
          </div>
          <button
            type="button"
            onClick={handleClose}
            disabled={isSubmitting || isRetryingStart}
            className="rounded-lg p-1.5 text-slate-400 hover:bg-[#1a2230] hover:text-white transition-colors disabled:opacity-40"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        {/* POST-REGISTRATION STATUS & STREAM ACTIVATION VIEW */}
        {activation ? (
          <div className="p-5 space-y-4 text-xs">
            <div className="rounded-lg border border-[#1e2633] bg-[#111722] p-4 space-y-3">
              <div className="flex items-start justify-between gap-3">
                <div>
                  <p className="text-[11px] font-mono uppercase tracking-wider text-slate-400">
                    Registered Sensor
                  </p>
                  <h3 className="text-sm font-bold text-slate-100 mt-0.5">
                    {activation.camera.name}
                  </h3>
                  <p className="text-[11px] font-mono text-slate-400 mt-0.5">
                    Code: <span className="text-slate-200">{activation.camera.camera_code}</span>
                    {' · '}
                    Location: <span className="text-slate-200">{activation.locationName}</span>
                  </p>
                </div>

                <span
                  className={cn(
                    'inline-flex items-center gap-1.5 rounded-full px-2.5 py-1 text-[10px] font-mono font-bold uppercase border',
                    activation.status === 'online'
                      ? 'bg-emerald-500/10 text-emerald-400 border-emerald-500/30'
                      : activation.status === 'connecting'
                      ? 'bg-amber-500/10 text-amber-300 border-amber-500/30'
                      : 'bg-rose-500/10 text-rose-400 border-rose-500/30'
                  )}
                >
                  <span
                    className={cn(
                      'h-1.5 w-1.5 rounded-full',
                      activation.status === 'online'
                        ? 'bg-emerald-400 animate-pulse'
                        : activation.status === 'connecting'
                        ? 'bg-amber-400 animate-pulse'
                        : 'bg-rose-400'
                    )}
                  />
                  {activation.status === 'online'
                    ? 'Online & Streaming'
                    : activation.status === 'connecting'
                    ? 'Connecting'
                    : activation.status === 'consent_required'
                    ? 'Consent Needed'
                    : 'Stream Not Active'}
                </span>
              </div>

              <div
                className={cn(
                  'flex items-start gap-2.5 rounded-md border p-3 text-[11px] leading-relaxed',
                  activation.status === 'online'
                    ? 'border-emerald-500/30 bg-emerald-500/10 text-emerald-200'
                    : activation.status === 'connecting'
                    ? 'border-amber-500/30 bg-amber-500/10 text-amber-200'
                    : 'border-rose-500/30 bg-rose-500/10 text-rose-200'
                )}
              >
                {activation.status === 'online' ? (
                  <CheckCircle2 className="h-4 w-4 text-emerald-400 shrink-0 mt-0.5" />
                ) : activation.status === 'connecting' ? (
                  <AlertTriangle className="h-4 w-4 text-amber-400 shrink-0 mt-0.5" />
                ) : (
                  <AlertCircle className="h-4 w-4 text-rose-400 shrink-0 mt-0.5" />
                )}
                <div>
                  <p>{activation.message}</p>
                  {authMode === 'credentials' && activation.status === 'online' && (
                    <p className="mt-1.5 text-[10px] text-slate-300">
                      Credentials were kept out of the database and sent to Edge memory for this session.
                      Set <code className="text-emerald-300">{activation.camera.stream_secret_ref}</code> in your Edge environment for persistence across restarts.
                    </p>
                  )}
                </div>
              </div>
            </div>

            <div className="flex flex-wrap items-center justify-between gap-2 pt-2 border-t border-[#1b2331]">
              <div className="flex items-center gap-2">
                {activation.status !== 'online' && (
                  <button
                    type="button"
                    onClick={handleRetryActivation}
                    disabled={isRetryingStart}
                    className="inline-flex items-center gap-1.5 rounded-md border border-amber-500/40 bg-amber-500/10 px-3 py-1.5 text-xs font-medium text-amber-300 hover:bg-amber-500/20 disabled:opacity-50 transition-colors"
                  >
                    <RefreshCw className={cn('h-3.5 w-3.5', isRetryingStart && 'animate-spin')} />
                    <span>{isRetryingStart ? 'Retrying...' : 'Retry Stream Start'}</span>
                  </button>
                )}
                <button
                  type="button"
                  onClick={resetAll}
                  className="rounded-md border border-[#243044] bg-[#111722] px-3 py-1.5 text-xs font-medium text-slate-300 hover:bg-[#18202d] hover:text-white transition-colors"
                >
                  Add Another
                </button>
              </div>

              <div className="flex items-center gap-2">
                <button
                  type="button"
                  onClick={handleClose}
                  className="rounded-md border border-[#243044] bg-[#111722] px-3.5 py-1.5 text-xs font-medium text-slate-300 hover:bg-[#18202d] hover:text-white transition-colors"
                >
                  Done
                </button>
                <button
                  type="button"
                  onClick={handleGoToLive}
                  className="inline-flex items-center gap-1.5 rounded-md bg-emerald-600 px-4 py-1.5 text-xs font-semibold text-white hover:bg-emerald-500 transition-colors"
                >
                  <ExternalLink className="h-3.5 w-3.5" />
                  <span>Open Live Monitoring</span>
                </button>
              </div>
            </div>
          </div>
        ) : (
          /* UNIFIED QUICK ADD CAMERA FORM */
          <form onSubmit={handleSubmit} className="p-5 space-y-4 text-xs">
            {formError && (
              <div className="flex items-start gap-2 rounded-lg border border-rose-500/30 bg-rose-500/10 p-3 text-rose-300 text-[11px]">
                <AlertCircle className="h-4 w-4 text-rose-400 shrink-0 mt-0.5" />
                <span>{formError}</span>
              </div>
            )}

            {/* 1. Camera Name */}
            <div>
              <label className="block text-[11px] font-semibold text-slate-300 mb-1">
                Camera Name <span className="text-rose-400">*</span>
              </label>
              <input
                type="text"
                required
                maxLength={150}
                placeholder="e.g. Main Lobby Entrance"
                value={name}
                onChange={(e) => {
                  const nextName = e.target.value
                  setName(nextName)
                  if (!codeEditedManually) {
                    const prefix = cameraType === 'dvr' ? 'DVR' : 'CAM'
                    setCameraCode(nextName.trim() ? slugCode(prefix, nextName) : '')
                  }
                }}
                className="w-full rounded-md border border-[#243044] bg-[#111722] px-3 py-2 text-slate-100 placeholder-slate-500 focus:border-emerald-500 focus:outline-none focus:ring-1 focus:ring-emerald-500"
              />
            </div>

            {/* 2. Camera Type Selector */}
            <div>
              <label className="block text-[11px] font-semibold text-slate-300 mb-1.5">
                Camera Type <span className="text-rose-400">*</span>
              </label>
              <div className="grid grid-cols-2 sm:grid-cols-5 gap-2">
                {CAMERA_TYPES.map((typeOpt) => {
                  const Icon = typeOpt.icon
                  const selected = cameraType === typeOpt.id
                  return (
                    <button
                      key={typeOpt.id}
                      type="button"
                      onClick={() => {
                        setCameraType(typeOpt.id)
                        if (!codeEditedManually && name.trim()) {
                          const prefix = typeOpt.id === 'dvr' ? 'DVR' : 'CAM'
                          setCameraCode(slugCode(prefix, name))
                        }
                        setTestResult(null)
                        setFormError(null)
                      }}
                      className={cn(
                        'flex flex-col items-center justify-center rounded-lg border px-2 py-2.5 text-center transition-all',
                        selected
                          ? 'border-emerald-500/60 bg-emerald-500/10 text-emerald-300'
                          : 'border-[#243044] bg-[#111722] text-slate-400 hover:border-slate-600 hover:text-slate-200'
                      )}
                      title={typeOpt.hint}
                    >
                      <Icon className={cn('h-4 w-4 mb-1', selected ? 'text-emerald-400' : 'text-slate-400')} />
                      <span className="text-[11px] font-semibold leading-tight">{typeOpt.label}</span>
                    </button>
                  )
                })}
              </div>
            </div>

            {/* 3. Location Selector + Inline New Location */}
            <div className="space-y-2">
              <div className="flex items-center justify-between">
                <label className="text-[11px] font-semibold text-slate-300 flex items-center gap-1.5">
                  <MapPin className="h-3.5 w-3.5 text-slate-400" />
                  <span>
                    Location <span className="text-rose-400">*</span>
                  </span>
                </label>
                {locations.length > 0 && (
                  <button
                    type="button"
                    onClick={() => {
                      setShowInlineLocation(!effectiveShowInlineLocation)
                      setFormError(null)
                    }}
                    className="inline-flex items-center gap-1 text-[11px] font-medium text-emerald-400 hover:text-emerald-300 transition-colors"
                  >
                    <Plus className="h-3 w-3" />
                    <span>{effectiveShowInlineLocation ? 'Use existing location' : 'New location'}</span>
                  </button>
                )}
              </div>

              {!effectiveShowInlineLocation ? (
                <select
                  value={effectiveLocationId}
                  onChange={(e) => setSelectedLocationId(e.target.value ? Number(e.target.value) : '')}
                  disabled={locationsLoading}
                  className="w-full rounded-md border border-[#243044] bg-[#111722] px-3 py-2 text-slate-100 focus:border-emerald-500 focus:outline-none focus:ring-1 focus:ring-emerald-500"
                >
                  <option value="">Select location...</option>
                  {locations.map((loc) => (
                    <option key={loc.id} value={loc.id}>
                      {loc.name} ({loc.timezone})
                    </option>
                  ))}
                </select>
              ) : (
                <div className="grid grid-cols-1 sm:grid-cols-2 gap-2.5 rounded-lg border border-[#243044] bg-[#111722]/60 p-3">
                  <div>
                    <label className="block text-[10px] font-medium text-slate-400 mb-1">
                      Location Name <span className="text-rose-400">*</span>
                    </label>
                    <input
                      type="text"
                      maxLength={150}
                      placeholder="e.g. Main Office"
                      value={newLocName}
                      onChange={(e) => setNewLocName(e.target.value)}
                      className="w-full rounded-md border border-[#243044] bg-[#0c1017] px-2.5 py-1.5 text-slate-100 placeholder-slate-500 focus:border-emerald-500 focus:outline-none"
                    />
                  </div>
                  <div>
                    <label className="block text-[10px] font-medium text-slate-400 mb-1">
                      Timezone
                    </label>
                    <select
                      value={newLocTimezone}
                      onChange={(e) => setNewLocTimezone(e.target.value)}
                      className="w-full rounded-md border border-[#243044] bg-[#0c1017] px-2.5 py-1.5 text-slate-100 focus:border-emerald-500 focus:outline-none"
                    >
                      {!COMMON_TIMEZONES.includes(newLocTimezone) && (
                        <option value={newLocTimezone}>{newLocTimezone}</option>
                      )}
                      {COMMON_TIMEZONES.map((tz) => (
                        <option key={tz} value={tz}>
                          {tz}
                        </option>
                      ))}
                    </select>
                  </div>
                  <div className="sm:col-span-2">
                    <label className="block text-[10px] font-medium text-slate-400 mb-1">
                      Address (Optional)
                    </label>
                    <input
                      type="text"
                      maxLength={300}
                      placeholder="Street, building, or floor"
                      value={newLocAddress}
                      onChange={(e) => setNewLocAddress(e.target.value)}
                      className="w-full rounded-md border border-[#243044] bg-[#0c1017] px-2.5 py-1.5 text-slate-100 placeholder-slate-500 focus:border-emerald-500 focus:outline-none"
                    />
                  </div>
                </div>
              )}
            </div>

            {/* 4. Conditional Type-Specific Connection Details */}
            {cameraType === 'webcam' && (
              <div className="space-y-3 rounded-lg border border-[#1e2633] bg-[#0f141d] p-3.5">
                <div>
                  <label className="block text-[11px] font-semibold text-slate-300 mb-1">
                    Camera Device <span className="text-rose-400">*</span>
                  </label>
                  <select
                    value={webcamSelection}
                    onChange={(e) => {
                      setWebcamSelection(e.target.value)
                      setTestResult(null)
                    }}
                    className="w-full rounded-md border border-[#243044] bg-[#111722] px-3 py-2 text-slate-100 focus:border-emerald-500 focus:outline-none"
                  >
                    <option value="0">Device 0 — Default / Built-in Webcam</option>
                    <option value="1">Device 1 — Secondary / USB Webcam</option>
                    <option value="2">Device 2 — External / Virtual Webcam</option>
                    <option value="custom">Custom Device Index...</option>
                  </select>
                </div>
                {webcamSelection === 'custom' && (
                  <div>
                    <label className="block text-[11px] font-medium text-slate-400 mb-1">
                      Device Index (0–16)
                    </label>
                    <input
                      type="number"
                      min={0}
                      max={16}
                      value={customWebcamIndex}
                      onChange={(e) => {
                        setCustomWebcamIndex(e.target.value)
                        setTestResult(null)
                      }}
                      className="w-full rounded-md border border-[#243044] bg-[#111722] px-3 py-1.5 text-slate-100 focus:border-emerald-500 focus:outline-none"
                    />
                  </div>
                )}
                <label className="flex items-center gap-2 text-[11px] text-slate-300 cursor-pointer">
                  <input
                    type="checkbox"
                    checked={grantWebcamConsent}
                    onChange={(e) => setGrantWebcamConsent(e.target.checked)}
                    className="rounded border-[#243044] bg-[#111722] text-emerald-500 focus:ring-emerald-500"
                  />
                  <span>Authorize webcam capture on Edge immediately</span>
                </label>
              </div>
            )}

            {cameraType === 'rtsp' && (
              <div className="space-y-3 rounded-lg border border-[#1e2633] bg-[#0f141d] p-3.5">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <span className="text-[10px] uppercase tracking-wider text-slate-400">
                    Quick Presets (IP &amp; Android)
                  </span>
                  <div className="flex flex-wrap items-center gap-1.5">
                    <button
                      type="button"
                      onClick={() => handleStreamUrlChange('rtsp://192.168.1.:8554')}
                      className="rounded border border-[#243044] bg-[#111722] px-2 py-1 text-[10px] text-emerald-300 hover:border-emerald-500/40 hover:bg-emerald-500/10 transition-colors"
                    >
                      Android RTSP (:8554)
                    </button>
                    <button
                      type="button"
                      onClick={() => handleStreamUrlChange('http://192.168.1.:8080/video')}
                      className="rounded border border-[#243044] bg-[#111722] px-2 py-1 text-[10px] text-cyan-300 hover:border-cyan-500/40 hover:bg-cyan-500/10 transition-colors"
                    >
                      Android IP Webcam (:8080)
                    </button>
                    <button
                      type="button"
                      onClick={() => handleStreamUrlChange('rtsp://192.168.1.:554/stream1')}
                      className="rounded border border-[#243044] bg-[#111722] px-2 py-1 text-[10px] text-slate-300 hover:border-slate-500/40 hover:bg-slate-700/30 transition-colors"
                    >
                      IP Cam (:554)
                    </button>
                  </div>
                </div>
                <div>
                  <label className="block text-[11px] font-semibold text-slate-300 mb-1">
                    Stream URL <span className="text-rose-400">*</span>
                  </label>
                  <input
                    type="text"
                    placeholder="rtsp://192.168.1.106:8554 or http://192.168.1.106:8080/video"
                    value={streamUrl}
                    onChange={(e) => handleStreamUrlChange(e.target.value)}
                    className="w-full rounded-md border border-[#243044] bg-[#111722] px-3 py-2 font-mono text-slate-100 placeholder-slate-500 focus:border-emerald-500 focus:outline-none focus:ring-1 focus:ring-emerald-500"
                  />
                  <p className="mt-1 text-[10px] text-slate-400">
                    For Android IP cameras, keep phone and PC on the same Wi-Fi and enter the exact URL shown in the app.
                  </p>
                </div>

                <div className="space-y-2">
                  <div className="flex items-center justify-between">
                    <label className="text-[11px] font-medium text-slate-400">
                      Authentication
                    </label>
                    <div className="flex items-center gap-1 rounded-md border border-[#243044] bg-[#111722] p-0.5 text-[10px]">
                      {(
                        [
                          ['none', 'None'],
                          ['credentials', 'User / Pass'],
                          ['secret_ref', 'Secret Key'],
                        ] as [AuthMode, string][]
                      ).map(([mode, label]) => (
                        <button
                          key={mode}
                          type="button"
                          onClick={() => {
                            setAuthMode(mode)
                            setTestResult(null)
                          }}
                          className={cn(
                            'rounded px-2 py-1 font-medium transition-colors',
                            authMode === mode
                              ? 'bg-emerald-600 text-white'
                              : 'text-slate-400 hover:text-slate-200'
                          )}
                        >
                          {label}
                        </button>
                      ))}
                    </div>
                  </div>

                  {authMode === 'credentials' && (
                    <div className="grid grid-cols-1 sm:grid-cols-2 gap-2.5 pt-1">
                      <div>
                        <label className="block text-[10px] font-medium text-slate-400 mb-1">
                          Username <span className="text-rose-400">*</span>
                        </label>
                        <input
                          type="text"
                          autoComplete="off"
                          placeholder="admin"
                          value={username}
                          onChange={(e) => setUsername(e.target.value)}
                          className="w-full rounded-md border border-[#243044] bg-[#111722] px-2.5 py-1.5 text-slate-100 focus:border-emerald-500 focus:outline-none"
                        />
                      </div>
                      <div>
                        <label className="block text-[10px] font-medium text-slate-400 mb-1">
                          Password
                        </label>
                        <input
                          type="password"
                          autoComplete="new-password"
                          placeholder="••••••••"
                          value={password}
                          onChange={(e) => setPassword(e.target.value)}
                          className="w-full rounded-md border border-[#243044] bg-[#111722] px-2.5 py-1.5 text-slate-100 focus:border-emerald-500 focus:outline-none"
                        />
                      </div>
                      <p className="sm:col-span-2 text-[10px] text-slate-400 flex items-center gap-1.5">
                        <Shield className="h-3 w-3 text-emerald-400 shrink-0" />
                        <span>Never stored in PostgreSQL; forwarded only in memory to Edge.</span>
                      </p>
                    </div>
                  )}

                  {authMode === 'secret_ref' && (
                    <div className="pt-1">
                      <label className="block text-[10px] font-medium text-slate-400 mb-1">
                        Environment / Secret Reference Key
                      </label>
                      <input
                        type="text"
                        maxLength={255}
                        placeholder="e.g. CAM_LOBBY_01_URI"
                        value={secretRef}
                        onChange={(e) => setSecretRef(e.target.value)}
                        className="w-full rounded-md border border-[#243044] bg-[#111722] px-2.5 py-1.5 font-mono text-slate-100 focus:border-emerald-500 focus:outline-none"
                      />
                    </div>
                  )}
                </div>
              </div>
            )}

            {cameraType === 'onvif' && (
              <div className="space-y-3 rounded-lg border border-[#1e2633] bg-[#0f141d] p-3.5">
                <div className="grid grid-cols-1 sm:grid-cols-4 gap-2.5">
                  <div className="sm:col-span-2">
                    <label className="block text-[11px] font-semibold text-slate-300 mb-1">
                      Camera IP / Host or Stream URL <span className="text-rose-400">*</span>
                    </label>
                    <input
                      type="text"
                      placeholder="192.168.1.50 or rtsp://..."
                      value={onvifHost}
                      onChange={(e) => {
                        setOnvifHost(e.target.value)
                        setTestResult(null)
                      }}
                      className="w-full rounded-md border border-[#243044] bg-[#111722] px-2.5 py-1.5 font-mono text-slate-100 placeholder-slate-500 focus:border-emerald-500 focus:outline-none"
                    />
                  </div>
                  {!onvifHost.includes('://') && (
                    <>
                      <div>
                        <label className="block text-[11px] font-medium text-slate-400 mb-1">
                          RTSP Port
                        </label>
                        <input
                          type="number"
                          min={1}
                          max={65535}
                          value={onvifPort}
                          onChange={(e) => setOnvifPort(e.target.value)}
                          className="w-full rounded-md border border-[#243044] bg-[#111722] px-2.5 py-1.5 font-mono text-slate-100 focus:border-emerald-500 focus:outline-none"
                        />
                      </div>
                      <div>
                        <label className="block text-[11px] font-medium text-slate-400 mb-1">
                          Profile Path
                        </label>
                        <input
                          type="text"
                          value={onvifPath}
                          onChange={(e) => setOnvifPath(e.target.value)}
                          className="w-full rounded-md border border-[#243044] bg-[#111722] px-2.5 py-1.5 font-mono text-slate-100 focus:border-emerald-500 focus:outline-none"
                        />
                      </div>
                    </>
                  )}
                </div>

                <div className="space-y-2">
                  <div className="flex items-center justify-between">
                    <label className="text-[11px] font-medium text-slate-400">
                      ONVIF Authentication
                    </label>
                    <div className="flex items-center gap-1 rounded-md border border-[#243044] bg-[#111722] p-0.5 text-[10px]">
                      {(
                        [
                          ['none', 'None'],
                          ['credentials', 'User / Pass'],
                          ['secret_ref', 'Secret Key'],
                        ] as [AuthMode, string][]
                      ).map(([mode, label]) => (
                        <button
                          key={mode}
                          type="button"
                          onClick={() => setAuthMode(mode)}
                          className={cn(
                            'rounded px-2 py-1 font-medium transition-colors',
                            authMode === mode
                              ? 'bg-emerald-600 text-white'
                              : 'text-slate-400 hover:text-slate-200'
                          )}
                        >
                          {label}
                        </button>
                      ))}
                    </div>
                  </div>

                  {authMode === 'credentials' && (
                    <div className="grid grid-cols-1 sm:grid-cols-2 gap-2.5 pt-1">
                      <input
                        type="text"
                        placeholder="Username"
                        value={username}
                        onChange={(e) => setUsername(e.target.value)}
                        className="w-full rounded-md border border-[#243044] bg-[#111722] px-2.5 py-1.5 text-slate-100 focus:border-emerald-500 focus:outline-none"
                      />
                      <input
                        type="password"
                        placeholder="Password"
                        value={password}
                        onChange={(e) => setPassword(e.target.value)}
                        className="w-full rounded-md border border-[#243044] bg-[#111722] px-2.5 py-1.5 text-slate-100 focus:border-emerald-500 focus:outline-none"
                      />
                    </div>
                  )}

                  {authMode === 'secret_ref' && (
                    <input
                      type="text"
                      maxLength={255}
                      placeholder="e.g. CAM_ONVIF_01_URI"
                      value={secretRef}
                      onChange={(e) => setSecretRef(e.target.value)}
                      className="w-full rounded-md border border-[#243044] bg-[#111722] px-2.5 py-1.5 font-mono text-slate-100 focus:border-emerald-500 focus:outline-none"
                    />
                  )}
                </div>
              </div>
            )}

            {cameraType === 'dvr' && (
              <div className="space-y-3 rounded-lg border border-[#1e2633] bg-[#0f141d] p-3.5">
                <div className="flex items-center justify-between">
                  <label className="text-[11px] font-semibold text-slate-300">
                    DVR / NVR Recorder <span className="text-rose-400">*</span>
                  </label>
                  {dvrDevices.length > 0 && (
                    <button
                      type="button"
                      onClick={() => setShowInlineDvr(!effectiveShowInlineDvr)}
                      className="inline-flex items-center gap-1 text-[11px] font-medium text-emerald-400 hover:text-emerald-300"
                    >
                      <Plus className="h-3 w-3" />
                      <span>{effectiveShowInlineDvr ? 'Select existing DVR' : 'Register new DVR'}</span>
                    </button>
                  )}
                </div>

                {!effectiveShowInlineDvr ? (
                  <select
                    value={effectiveDvrSelectionId}
                    onChange={(e) => {
                      setSelectedDvrId(e.target.value ? Number(e.target.value) : '')
                      setTestResult(null)
                    }}
                    disabled={dvrLoading}
                    className="w-full rounded-md border border-[#243044] bg-[#111722] px-3 py-2 text-slate-100 focus:border-emerald-500 focus:outline-none"
                  >
                    <option value="">Select DVR / NVR device...</option>
                    {dvrDevices.map((dvr) => (
                      <option key={dvr.id} value={dvr.id}>
                        [{dvr.vendor_profile.toUpperCase()}] {dvr.name} ({dvr.host}:{dvr.rtsp_port} · {dvr.channel_count} ch)
                      </option>
                    ))}
                  </select>
                ) : (
                  <div className="grid grid-cols-1 sm:grid-cols-2 gap-2.5 rounded-md border border-[#243044] bg-[#111722]/60 p-3">
                    <div>
                      <label className="block text-[10px] text-slate-400 mb-1">
                        DVR Name <span className="text-rose-400">*</span>
                      </label>
                      <input
                        type="text"
                        placeholder="e.g. Floor 1 Hikvision NVR"
                        value={newDvrName}
                        onChange={(e) => setNewDvrName(e.target.value)}
                        className="w-full rounded-md border border-[#243044] bg-[#0c1017] px-2.5 py-1.5 text-slate-100 focus:border-emerald-500 focus:outline-none"
                      />
                    </div>
                    <div>
                      <label className="block text-[10px] text-slate-400 mb-1">
                        Vendor Profile <span className="text-rose-400">*</span>
                      </label>
                      <select
                        value={newDvrVendor}
                        onChange={(e) => setNewDvrVendor(e.target.value as DVRVendorProfile)}
                        className="w-full rounded-md border border-[#243044] bg-[#0c1017] px-2.5 py-1.5 text-slate-100 focus:border-emerald-500 focus:outline-none"
                      >
                        {VENDOR_PROFILES.map((v) => (
                          <option key={v.value} value={v.value}>
                            {v.label}
                          </option>
                        ))}
                      </select>
                    </div>
                    <div>
                      <label className="block text-[10px] text-slate-400 mb-1">
                        DVR Host / IP <span className="text-rose-400">*</span>
                      </label>
                      <input
                        type="text"
                        placeholder="192.168.1.200"
                        value={newDvrHost}
                        onChange={(e) => setNewDvrHost(e.target.value)}
                        className="w-full rounded-md border border-[#243044] bg-[#0c1017] px-2.5 py-1.5 font-mono text-slate-100 focus:border-emerald-500 focus:outline-none"
                      />
                    </div>
                    <div className="grid grid-cols-2 gap-2">
                      <div>
                        <label className="block text-[10px] text-slate-400 mb-1">RTSP Port</label>
                        <input
                          type="number"
                          min={1}
                          max={65535}
                          value={newDvrRtspPort}
                          onChange={(e) => setNewDvrRtspPort(e.target.value)}
                          className="w-full rounded-md border border-[#243044] bg-[#0c1017] px-2 py-1.5 font-mono text-slate-100 focus:border-emerald-500 focus:outline-none"
                        />
                      </div>
                      <div>
                        <label className="block text-[10px] text-slate-400 mb-1">Channels</label>
                        <input
                          type="number"
                          min={1}
                          max={128}
                          value={newDvrChannelCount}
                          onChange={(e) => setNewDvrChannelCount(e.target.value)}
                          className="w-full rounded-md border border-[#243044] bg-[#0c1017] px-2 py-1.5 font-mono text-slate-100 focus:border-emerald-500 focus:outline-none"
                        />
                      </div>
                    </div>
                    <div className="sm:col-span-2">
                      <label className="block text-[10px] text-slate-400 mb-1">
                        Credential Secret Reference (Optional)
                      </label>
                      <input
                        type="text"
                        placeholder="e.g. DVR_NVR_FLOOR1 (uses {REF}_USER / {REF}_PASS on Edge)"
                        value={newDvrCredRef}
                        onChange={(e) => setNewDvrCredRef(e.target.value)}
                        className="w-full rounded-md border border-[#243044] bg-[#0c1017] px-2.5 py-1.5 font-mono text-slate-100 focus:border-emerald-500 focus:outline-none"
                      />
                    </div>
                    {newDvrVendor === 'custom_rtsp' && (
                      <div className="sm:col-span-2">
                        <label className="block text-[10px] text-slate-400 mb-1">
                          Custom RTSP Path Template <span className="text-rose-400">*</span>
                        </label>
                        <input
                          type="text"
                          placeholder="/live/{channel}/{stream_type}"
                          value={newDvrPathTemplate}
                          onChange={(e) => setNewDvrPathTemplate(e.target.value)}
                          className="w-full rounded-md border border-[#243044] bg-[#0c1017] px-2.5 py-1.5 font-mono text-slate-100 focus:border-emerald-500 focus:outline-none"
                        />
                      </div>
                    )}
                  </div>
                )}

                <div className="grid grid-cols-1 sm:grid-cols-2 gap-2.5">
                  <div>
                    <label className="block text-[11px] font-medium text-slate-300 mb-1">
                      Channel Number <span className="text-rose-400">*</span>
                    </label>
                    <select
                      value={effectiveDvrChannel}
                      onChange={(e) => {
                        setDvrChannelNumber(Number(e.target.value))
                        setTestResult(null)
                      }}
                      className="w-full rounded-md border border-[#243044] bg-[#111722] px-2.5 py-1.5 text-slate-100 focus:border-emerald-500 focus:outline-none"
                    >
                      {Array.from(
                        {
                          length: Math.min(
                            128,
                            Math.max(
                              1,
                              effectiveShowInlineDvr
                                ? Number.parseInt(newDvrChannelCount, 10) || 8
                                : selectedDvr?.channel_count || 16
                            )
                          ),
                        },
                        (_, i) => i + 1
                      ).map((ch) => {
                        const occupied = !effectiveShowInlineDvr && usedChannelNumbers.has(ch)
                        return (
                          <option key={ch} value={ch} disabled={occupied}>
                            Channel {ch} {occupied ? '(Already Registered)' : ''}
                          </option>
                        )
                      })}
                    </select>
                  </div>
                  <div>
                    <label className="block text-[11px] font-medium text-slate-300 mb-1">
                      Stream Profile
                    </label>
                    <select
                      value={dvrStreamVariant}
                      onChange={(e) =>
                        setDvrStreamVariant(e.target.value as 'substream' | 'mainstream')
                      }
                      className="w-full rounded-md border border-[#243044] bg-[#111722] px-2.5 py-1.5 text-slate-100 focus:border-emerald-500 focus:outline-none"
                    >
                      <option value="substream">Substream (AI Optimized)</option>
                      <option value="mainstream">Mainstream (Full Resolution)</option>
                    </select>
                  </div>
                </div>
              </div>
            )}

            {cameraType === 'file' && (
              <div className="rounded-lg border border-[#1e2633] bg-[#0f141d] p-3.5">
                <label className="block text-[11px] font-semibold text-slate-300 mb-1">
                  Video File Path <span className="text-rose-400">*</span>
                </label>
                <input
                  type="text"
                  placeholder="office_test.mp4 or storage/videos/sample.mp4"
                  value={filePath}
                  onChange={(e) => {
                    setFilePath(e.target.value)
                    setTestResult(null)
                  }}
                  className="w-full rounded-md border border-[#243044] bg-[#111722] px-3 py-2 font-mono text-slate-100 placeholder-slate-500 focus:border-emerald-500 focus:outline-none"
                />
              </div>
            )}

            {/* 5. Connection Test Feedback Banner */}
            {testResult && (
              <div
                className={cn(
                  'flex items-start gap-2 rounded-lg border p-2.5 text-[11px]',
                  testResult.connected
                    ? 'border-emerald-500/30 bg-emerald-500/10 text-emerald-300'
                    : testResult.status === 'edge_offline'
                    ? 'border-amber-500/30 bg-amber-500/10 text-amber-200'
                    : 'border-rose-500/30 bg-rose-500/10 text-rose-300'
                )}
              >
                {testResult.connected ? (
                  <CheckCircle2 className="h-4 w-4 text-emerald-400 shrink-0 mt-0.5" />
                ) : testResult.status === 'edge_offline' ? (
                  <AlertTriangle className="h-4 w-4 text-amber-400 shrink-0 mt-0.5" />
                ) : (
                  <AlertCircle className="h-4 w-4 text-rose-400 shrink-0 mt-0.5" />
                )}
                <div className="min-w-0 flex-1">
                  <p className="font-medium">{testResult.message}</p>
                  {testResult.safe_target && (
                    <p className="text-[10px] font-mono opacity-80 truncate mt-0.5">
                      Target: {testResult.safe_target}
                    </p>
                  )}
                </div>
              </div>
            )}

            {/* 6. Collapsed Advanced Settings */}
            <div className="rounded-lg border border-[#1e2633] bg-[#090d14]">
              <button
                type="button"
                onClick={() => setShowAdvanced((prev) => !prev)}
                className="flex w-full items-center justify-between px-3.5 py-2.5 text-[11px] font-medium text-slate-400 hover:text-slate-200 transition-colors"
              >
                <span>Advanced Settings (Camera Code, Role, Active State)</span>
                {showAdvanced ? (
                  <ChevronDown className="h-3.5 w-3.5" />
                ) : (
                  <ChevronRight className="h-3.5 w-3.5" />
                )}
              </button>

              {showAdvanced && (
                <div className="grid grid-cols-1 sm:grid-cols-2 gap-3 border-t border-[#1b2331] p-3.5">
                  <div>
                    <label className="block text-[10px] font-medium text-slate-400 mb-1">
                      Camera Code (Auto-generated)
                    </label>
                    <input
                      type="text"
                      maxLength={100}
                      placeholder="CAM-LOBBY-01"
                      value={cameraCode}
                      onChange={(e) => {
                        setCodeEditedManually(true)
                        setCameraCode(e.target.value)
                      }}
                      className="w-full rounded-md border border-[#243044] bg-[#111722] px-2.5 py-1.5 font-mono text-slate-100 focus:border-emerald-500 focus:outline-none"
                    />
                  </div>
                  <div>
                    <label className="block text-[10px] font-medium text-slate-400 mb-1">
                      Functional Role
                    </label>
                    <select
                      value={cameraRole}
                      onChange={(e) => setCameraRole(e.target.value as CameraRole)}
                      className="w-full rounded-md border border-[#243044] bg-[#111722] px-2.5 py-1.5 text-slate-100 focus:border-emerald-500 focus:outline-none"
                    >
                      <option value="general">General Surveillance</option>
                      <option value="entry_exit">Entry / Exit Gate (Attendance)</option>
                      <option value="workstation">Workstation Occupancy</option>
                      <option value="perimeter">Perimeter Boundary</option>
                    </select>
                  </div>
                  <div className="sm:col-span-2 flex items-center justify-between pt-1">
                    <span className="text-[11px] text-slate-300">
                      Enable camera immediately for AI ingestion
                    </span>
                    <input
                      type="checkbox"
                      checked={isActive}
                      onChange={(e) => setIsActive(e.target.checked)}
                      className="rounded border-[#243044] bg-[#111722] text-emerald-500 focus:ring-emerald-500"
                    />
                  </div>
                </div>
              )}
            </div>

            {/* 7. Footer Actions */}
            <div className="flex flex-wrap items-center justify-between gap-2 border-t border-[#1b2331] pt-3.5">
              <button
                type="button"
                onClick={handleTestConnection}
                disabled={isTesting || isSubmitting}
                className="inline-flex items-center gap-1.5 rounded-md border border-[#243044] bg-[#111722] px-3 py-2 text-xs font-medium text-slate-200 hover:bg-[#18202d] disabled:opacity-50 transition-colors"
              >
                <Wifi className={cn('h-3.5 w-3.5 text-cyan-400', isTesting && 'animate-pulse')} />
                <span>{isTesting ? 'Testing...' : 'Test Connection'}</span>
              </button>

              <div className="flex items-center gap-2">
                <button
                  type="button"
                  onClick={handleClose}
                  disabled={isSubmitting}
                  className="rounded-md border border-[#243044] bg-[#111722] px-3.5 py-2 text-xs font-medium text-slate-300 hover:bg-[#18202d] hover:text-white transition-colors"
                >
                  Cancel
                </button>
                <button
                  type="submit"
                  disabled={isSubmitting}
                  className="inline-flex items-center gap-1.5 rounded-md bg-emerald-600 px-4 py-2 text-xs font-semibold text-white hover:bg-emerald-500 disabled:opacity-50 disabled:cursor-not-allowed transition-colors"
                >
                  {isSubmitting ? (
                    <>
                      <span className="h-3.5 w-3.5 animate-spin rounded-full border-2 border-white border-t-transparent" />
                      <span>Adding Camera...</span>
                    </>
                  ) : (
                    <>
                      <Plus className="h-3.5 w-3.5" />
                      <span>Add Camera</span>
                    </>
                  )}
                </button>
              </div>
            </div>
          </form>
        )}
      </div>
    </div>
  )
}
