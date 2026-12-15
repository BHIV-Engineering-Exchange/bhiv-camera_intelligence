import React, { useState, useMemo } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import {
  ShieldAlert,
  Activity,
  RefreshCw,
  CheckCircle2,
  AlertTriangle,
  AlertCircle,
  Eye,
  X,
  ChevronLeft,
  ChevronRight,
  Building2,
  Camera,
  Clock,
  Check,
  Ban,
  Wrench,
  User,
} from 'lucide-react'

import { useAuth } from '@/context/useAuth'
import { eventService } from '@/services/eventService'
import { locationService } from '@/services/locationService'
import { cameraService } from '@/services/cameraService'
import type { Alert, DetectionEvent } from '@/types/api'
import { cn } from '@/lib/utils'

const ALERT_TYPE_LABELS: Record<string, string> = {
  employee_inactivity: 'Employee Inactivity',
  after_hours_intrusion: 'After-Hours Intrusion',
  after_hours_employee: 'After-Hours Employee',
  unknown_guest: 'Unknown Guest',
  camera_offline: 'Camera Offline',
}

const EVENT_TYPE_LABELS: Record<string, string> = {
  employee_recognized: 'Employee Recognized',
  unknown_person: 'Unknown Person',
  workstation_active: 'Workstation Active',
  workstation_idle: 'Workstation Idle',
  after_hours_employee: 'After-Hours Employee',
  after_hours_intrusion: 'After-Hours Intrusion',
  guest_entry: 'Guest Entry',
  guest_exit: 'Guest Exit',
}

const SEVERITY_BADGE: Record<string, string> = {
  critical: 'border-rose-500/40 bg-rose-500/15 text-rose-300',
  high: 'border-orange-500/40 bg-orange-500/15 text-orange-300',
  medium: 'border-amber-500/40 bg-amber-500/15 text-amber-300',
  low: 'border-cyan-500/40 bg-cyan-500/15 text-cyan-300',
  info: 'border-slate-500/40 bg-slate-500/15 text-slate-300',
}

const ALERT_STATUS_BADGE: Record<string, string> = {
  open: 'border-rose-500/40 bg-rose-500/15 text-rose-300',
  acknowledged: 'border-amber-500/40 bg-amber-500/15 text-amber-300',
  resolved: 'border-emerald-500/40 bg-emerald-500/15 text-emerald-300',
  false_positive: 'border-slate-500/40 bg-slate-500/15 text-slate-400',
}

export const EventsAlerts: React.FC = () => {
  const { user } = useAuth()
  const queryClient = useQueryClient()

  const canOperate =
    user?.system_role === 'super_admin' ||
    user?.system_role === 'location_admin' ||
    user?.system_role === 'operator'

  const [activeTab, setActiveTab] = useState<'alerts' | 'events'>('alerts')
  const [feedback, setFeedback] = useState<{
    type: 'success' | 'error'
    message: string
  } | null>(null)

  // Shared Location & Camera lookup filters
  const [selectedLocation, setSelectedLocation] = useState<string>('all')
  const [selectedCamera, setSelectedCamera] = useState<string>('all')

  // Alert Filters & Pagination
  const [alertStatusFilter, setAlertStatusFilter] = useState<string>('all')
  const [alertSeverityFilter, setAlertSeverityFilter] = useState<string>('all')
  const [alertTypeFilter, setAlertTypeFilter] = useState<string>('all')
  const [alertPage, setAlertPage] = useState(1)
  const [alertSize] = useState(12)

  // Event Filters & Pagination
  const [eventTypeFilter, setEventTypeFilter] = useState<string>('all')
  const [trackerFilter, setTrackerFilter] = useState<string>('')
  const [eventPage, setEventPage] = useState(1)
  const [eventSize] = useState(15)

  // Detail & Resolve modals
  const [detailAlertId, setDetailAlertId] = useState<number | null>(null)
  const [detailEventId, setDetailEventId] = useState<number | null>(null)
  const [resolveTarget, setResolveTarget] = useState<{
    alert: Alert
    falsePositive: boolean
  } | null>(null)
  const [resolutionNotes, setResolutionNotes] = useState('')
  const [isMutating, setIsMutating] = useState(false)
  const [isReconciling, setIsReconciling] = useState(false)

  // Auxiliary queries
  const { data: locations = [] } = useQuery({
    queryKey: ['locations'],
    queryFn: () => locationService.getLocations(),
  })

  const locationMap = useMemo(() => {
    const m = new Map<number, string>()
    locations.forEach((l) => m.set(l.id, l.name))
    return m
  }, [locations])

  const { data: cameraData } = useQuery({
    queryKey: ['cameras', 'events-lookup'],
    queryFn: () => cameraService.getCameras({ page: 1, size: 100 }),
  })

  const camerasList = useMemo(() => cameraData?.items || [], [cameraData])
  const cameraMap = useMemo(() => {
    const m = new Map<number, { code: string; name: string }>()
    camerasList.forEach((c) => m.set(c.id, { code: c.camera_code, name: c.name }))
    return m
  }, [camerasList])

  // Alerts query
  const {
    data: alertsData,
    isLoading: isLoadingAlerts,
    isFetching: isFetchingAlerts,
    isError: isAlertsError,
    refetch: refetchAlerts,
  } = useQuery({
    queryKey: [
      'alerts-page',
      selectedLocation,
      selectedCamera,
      alertStatusFilter,
      alertSeverityFilter,
      alertTypeFilter,
      alertPage,
      alertSize,
    ],
    queryFn: () =>
      eventService.getAlerts({
        location_id: selectedLocation !== 'all' ? Number(selectedLocation) : undefined,
        camera_id: selectedCamera !== 'all' ? Number(selectedCamera) : undefined,
        status: alertStatusFilter !== 'all' ? alertStatusFilter : undefined,
        severity: alertSeverityFilter !== 'all' ? alertSeverityFilter : undefined,
        alert_type: alertTypeFilter !== 'all' ? alertTypeFilter : undefined,
        page: alertPage,
        size: alertSize,
      }),
    refetchInterval: 15000,
  })

  // Open alerts summary count
  const { data: openAlertsSummary } = useQuery({
    queryKey: ['alerts-open-count', selectedLocation],
    queryFn: () =>
      eventService.getAlerts({
        location_id: selectedLocation !== 'all' ? Number(selectedLocation) : undefined,
        status: 'open',
        page: 1,
        size: 1,
      }),
    refetchInterval: 15000,
  })

  // Events query
  const {
    data: eventsData,
    isLoading: isLoadingEvents,
    isFetching: isFetchingEvents,
    isError: isEventsError,
    refetch: refetchEvents,
  } = useQuery({
    queryKey: [
      'events-page',
      selectedLocation,
      selectedCamera,
      eventTypeFilter,
      trackerFilter,
      eventPage,
      eventSize,
    ],
    queryFn: () =>
      eventService.getEvents({
        location_id: selectedLocation !== 'all' ? Number(selectedLocation) : undefined,
        camera_id: selectedCamera !== 'all' ? Number(selectedCamera) : undefined,
        event_type: eventTypeFilter !== 'all' ? eventTypeFilter : undefined,
        tracker_id: trackerFilter.trim() ? trackerFilter.trim() : undefined,
        page: eventPage,
        size: eventSize,
      }),
    refetchInterval: 15000,
  })

  // Selected Alert Detail query
  const { data: alertDetail, isLoading: isLoadingAlertDetail } = useQuery({
    queryKey: ['alert-detail', detailAlertId],
    queryFn: () => eventService.getAlertById(detailAlertId!),
    enabled: detailAlertId !== null,
  })

  // Selected Event Detail query
  const { data: eventDetail, isLoading: isLoadingEventDetail } = useQuery({
    queryKey: ['event-detail', detailEventId],
    queryFn: () => eventService.getEventById(detailEventId!),
    enabled: detailEventId !== null,
  })

  const refreshAll = () => {
    void queryClient.invalidateQueries({ queryKey: ['alerts-page'] })
    void queryClient.invalidateQueries({ queryKey: ['alerts-open-count'] })
    void queryClient.invalidateQueries({ queryKey: ['events-page'] })
    void queryClient.invalidateQueries({ queryKey: ['header-alerts'] })
  }

  const handleAcknowledge = async (alert: Alert) => {
    setFeedback(null)
    setIsMutating(true)
    try {
      await eventService.acknowledgeAlert(alert.id)
      setFeedback({
        type: 'success',
        message: `Alert #${alert.id} ("${alert.title}") acknowledged.`,
      })
      refreshAll()
      if (detailAlertId === alert.id) {
        void queryClient.invalidateQueries({ queryKey: ['alert-detail', alert.id] })
      }
    } catch (err: any) {
      const detail = err.response?.data?.detail
      setFeedback({
        type: 'error',
        message: typeof detail === 'string' ? detail : `Failed to acknowledge alert #${alert.id}.`,
      })
    } finally {
      setIsMutating(false)
    }
  }

  const handleConfirmResolve = async (e: React.FormEvent) => {
    e.preventDefault()
    if (!resolveTarget) return
    setFeedback(null)
    setIsMutating(true)
    try {
      await eventService.resolveAlert(resolveTarget.alert.id, {
        resolution_notes: resolutionNotes.trim() || undefined,
        is_false_positive: resolveTarget.falsePositive,
      })
      setFeedback({
        type: 'success',
        message: resolveTarget.falsePositive
          ? `Alert #${resolveTarget.alert.id} marked as false positive.`
          : `Alert #${resolveTarget.alert.id} marked as resolved.`,
      })
      const resolvedId = resolveTarget.alert.id
      setResolveTarget(null)
      setResolutionNotes('')
      refreshAll()
      if (detailAlertId === resolvedId) {
        void queryClient.invalidateQueries({ queryKey: ['alert-detail', resolvedId] })
      }
    } catch (err: any) {
      const detail = err.response?.data?.detail
      setFeedback({
        type: 'error',
        message: typeof detail === 'string' ? detail : `Failed to update alert #${resolveTarget.alert.id}.`,
      })
    } finally {
      setIsMutating(false)
    }
  }

  const handleReconcileSessions = async () => {
    setFeedback(null)
    setIsReconciling(true)
    try {
      const res = await eventService.reconcileSessions({
        location_id: selectedLocation !== 'all' ? Number(selectedLocation) : undefined,
        camera_id: selectedCamera !== 'all' ? Number(selectedCamera) : undefined,
      })
      setFeedback({
        type: 'success',
        message: `Presence session reconciliation finished: ${res.reconciled_sessions_count} stale session(s) closed.`,
      })
      refreshAll()
    } catch (err: any) {
      const detail = err.response?.data?.detail
      setFeedback({
        type: 'error',
        message: typeof detail === 'string' ? detail : 'Failed to reconcile stale presence sessions.',
      })
    } finally {
      setIsReconciling(false)
    }
  }

  const alerts = alertsData?.items || []
  const events = eventsData?.items || []

  return (
    <div className="space-y-6">
      {/* Header Bar */}
      <div className="flex flex-col gap-4 sm:flex-row sm:items-center sm:justify-between">
        <div>
          <div className="flex items-center gap-2.5">
            <ShieldAlert className="h-5 w-5 text-emerald-400" />
            <h1 className="text-xl font-bold tracking-tight text-slate-100">
              Security Events &amp; Operational Alerts
            </h1>
          </div>
          <p className="mt-1 text-xs text-slate-400">
            Triage live security/inactivity alerts and inspect append-only AI detection telemetry logs.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2.5">
          {canOperate && (
            <button
              type="button"
              onClick={handleReconcileSessions}
              disabled={isReconciling}
              className="flex items-center gap-1.5 rounded-lg border border-[#243044] bg-[#111722] px-3 py-2 text-xs font-mono text-slate-300 hover:bg-[#18202d] hover:text-white disabled:opacity-50 transition-colors"
              title="Close stale presence sessions whose cameras are offline or idle beyond threshold"
            >
              <Wrench className={cn('h-3.5 w-3.5 text-cyan-400', isReconciling && 'animate-spin')} />
              <span>Reconcile Stale Sessions</span>
            </button>
          )}
          <button
            type="button"
            onClick={() => (activeTab === 'alerts' ? refetchAlerts() : refetchEvents())}
            className="flex items-center gap-1.5 rounded-lg border border-[#243044] bg-[#111722] px-3 py-2 text-xs font-mono text-slate-300 hover:bg-[#18202d] hover:text-white transition-colors"
          >
            <RefreshCw
              className={cn(
                'h-3.5 w-3.5 text-emerald-400',
                (isFetchingAlerts || isFetchingEvents) && 'animate-spin'
              )}
            />
            <span>Refresh</span>
          </button>
        </div>
      </div>

      {/* KPI Summary Strip */}
      <div className="grid grid-cols-1 gap-4 sm:grid-cols-3">
        <div className="rounded-xl border border-[#1e2633] bg-[#0d1117] p-4">
          <div className="flex items-center justify-between text-xs text-slate-400">
            <span className="font-mono uppercase tracking-wider">Open Alerts</span>
            <AlertTriangle className="h-4 w-4 text-rose-400" />
          </div>
          <p className="mt-2 text-2xl font-bold font-mono text-slate-100">
            {openAlertsSummary?.total ?? 0}
          </p>
          <p className="mt-1 text-[11px] text-slate-500">Unacknowledged operational/security alerts</p>
        </div>

        <div className="rounded-xl border border-[#1e2633] bg-[#0d1117] p-4">
          <div className="flex items-center justify-between text-xs text-slate-400">
            <span className="font-mono uppercase tracking-wider">Matching Alerts Queue</span>
            <ShieldAlert className="h-4 w-4 text-amber-400" />
          </div>
          <p className="mt-2 text-2xl font-bold font-mono text-slate-100">
            {alertsData?.total ?? 0}
          </p>
          <p className="mt-1 text-[11px] text-slate-500">Filtered alert records across active scope</p>
        </div>

        <div className="rounded-xl border border-[#1e2633] bg-[#0d1117] p-4">
          <div className="flex items-center justify-between text-xs text-slate-400">
            <span className="font-mono uppercase tracking-wider">Detection Events Logged</span>
            <Activity className="h-4 w-4 text-cyan-400" />
          </div>
          <p className="mt-2 text-2xl font-bold font-mono text-slate-100">
            {eventsData?.total ?? 0}
          </p>
          <p className="mt-1 text-[11px] text-slate-500">Semantic AI detection events in PostgreSQL</p>
        </div>
      </div>

      {/* Feedback Banner */}
      {feedback && (
        <div
          className={cn(
            'flex items-center justify-between rounded-lg border px-4 py-3 text-xs font-mono',
            feedback.type === 'success'
              ? 'border-emerald-500/30 bg-emerald-500/10 text-emerald-300'
              : 'border-rose-500/30 bg-rose-500/10 text-rose-300'
          )}
        >
          <div className="flex items-center gap-2">
            {feedback.type === 'success' ? (
              <CheckCircle2 className="h-4 w-4 shrink-0 text-emerald-400" />
            ) : (
              <AlertCircle className="h-4 w-4 shrink-0 text-rose-400" />
            )}
            <span>{feedback.message}</span>
          </div>
          <button onClick={() => setFeedback(null)} className="text-slate-400 hover:text-white">
            <X className="h-4 w-4" />
          </button>
        </div>
      )}

      {/* Tabs & Shared Location/Camera Filters */}
      <div className="rounded-xl border border-[#1e2633] bg-[#0d1117] p-4 space-y-4">
        <div className="flex flex-col gap-3 lg:flex-row lg:items-center lg:justify-between">
          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={() => setActiveTab('alerts')}
              className={cn(
                'flex items-center gap-2 rounded-lg px-4 py-2 text-xs font-mono font-semibold transition-colors',
                activeTab === 'alerts'
                  ? 'bg-emerald-600/20 text-emerald-300 border border-emerald-500/40'
                  : 'bg-[#111722] text-slate-400 border border-[#243044] hover:text-slate-200'
              )}
            >
              <ShieldAlert className="h-3.5 w-3.5" />
              <span>Alerts Triage ({alertsData?.total ?? 0})</span>
            </button>
            <button
              type="button"
              onClick={() => setActiveTab('events')}
              className={cn(
                'flex items-center gap-2 rounded-lg px-4 py-2 text-xs font-mono font-semibold transition-colors',
                activeTab === 'events'
                  ? 'bg-cyan-600/20 text-cyan-300 border border-cyan-500/40'
                  : 'bg-[#111722] text-slate-400 border border-[#243044] hover:text-slate-200'
              )}
            >
              <Activity className="h-3.5 w-3.5" />
              <span>Detection Events ({eventsData?.total ?? 0})</span>
            </button>
          </div>

          <div className="flex flex-wrap items-center gap-2.5 text-xs font-mono">
            <select
              value={selectedLocation}
              onChange={(e) => {
                setSelectedLocation(e.target.value)
                setAlertPage(1)
                setEventPage(1)
              }}
              className="rounded-lg border border-[#243044] bg-[#111722] px-3 py-1.5 text-slate-200 focus:border-emerald-500 focus:outline-none"
            >
              <option value="all">All Locations</option>
              {locations.map((loc) => (
                <option key={loc.id} value={String(loc.id)}>
                  {loc.name}
                </option>
              ))}
            </select>

            <select
              value={selectedCamera}
              onChange={(e) => {
                setSelectedCamera(e.target.value)
                setAlertPage(1)
                setEventPage(1)
              }}
              className="rounded-lg border border-[#243044] bg-[#111722] px-3 py-1.5 text-slate-200 focus:border-emerald-500 focus:outline-none"
            >
              <option value="all">All Cameras</option>
              {camerasList.map((cam) => (
                <option key={cam.id} value={String(cam.id)}>
                  {cam.camera_code} — {cam.name}
                </option>
              ))}
            </select>

            {activeTab === 'alerts' ? (
              <>
                <select
                  value={alertStatusFilter}
                  onChange={(e) => {
                    setAlertStatusFilter(e.target.value)
                    setAlertPage(1)
                  }}
                  className="rounded-lg border border-[#243044] bg-[#111722] px-3 py-1.5 text-slate-200 focus:border-emerald-500 focus:outline-none"
                >
                  <option value="all">All Statuses</option>
                  <option value="open">Open</option>
                  <option value="acknowledged">Acknowledged</option>
                  <option value="resolved">Resolved</option>
                  <option value="false_positive">False Positive</option>
                </select>

                <select
                  value={alertSeverityFilter}
                  onChange={(e) => {
                    setAlertSeverityFilter(e.target.value)
                    setAlertPage(1)
                  }}
                  className="rounded-lg border border-[#243044] bg-[#111722] px-3 py-1.5 text-slate-200 focus:border-emerald-500 focus:outline-none"
                >
                  <option value="all">All Severities</option>
                  <option value="critical">Critical</option>
                  <option value="high">High</option>
                  <option value="medium">Medium</option>
                  <option value="low">Low</option>
                </select>

                <select
                  value={alertTypeFilter}
                  onChange={(e) => {
                    setAlertTypeFilter(e.target.value)
                    setAlertPage(1)
                  }}
                  className="rounded-lg border border-[#243044] bg-[#111722] px-3 py-1.5 text-slate-200 focus:border-emerald-500 focus:outline-none"
                >
                  <option value="all">All Alert Types</option>
                  {Object.entries(ALERT_TYPE_LABELS).map(([k, label]) => (
                    <option key={k} value={k}>
                      {label}
                    </option>
                  ))}
                </select>
              </>
            ) : (
              <>
                <select
                  value={eventTypeFilter}
                  onChange={(e) => {
                    setEventTypeFilter(e.target.value)
                    setEventPage(1)
                  }}
                  className="rounded-lg border border-[#243044] bg-[#111722] px-3 py-1.5 text-slate-200 focus:border-cyan-500 focus:outline-none"
                >
                  <option value="all">All Event Types</option>
                  {Object.entries(EVENT_TYPE_LABELS).map(([k, label]) => (
                    <option key={k} value={k}>
                      {label}
                    </option>
                  ))}
                </select>

                <input
                  type="text"
                  placeholder="Filter Tracker ID..."
                  value={trackerFilter}
                  onChange={(e) => {
                    setTrackerFilter(e.target.value)
                    setEventPage(1)
                  }}
                  className="w-40 rounded-lg border border-[#243044] bg-[#111722] px-3 py-1.5 text-slate-200 placeholder-slate-500 focus:border-cyan-500 focus:outline-none"
                />
              </>
            )}
          </div>
        </div>

        {/* ALERTS TAB TABLE */}
        {activeTab === 'alerts' && (
          <div className="overflow-x-auto rounded-lg border border-[#1b2331]">
            {isLoadingAlerts ? (
              <div className="py-16 text-center text-xs font-mono text-slate-400">
                Loading alerts queue...
              </div>
            ) : isAlertsError ? (
              <div className="py-12 text-center text-xs font-mono text-rose-400">
                Failed to retrieve alerts from backend API.
              </div>
            ) : alerts.length === 0 ? (
              <div className="py-14 text-center text-xs font-mono text-slate-500">
                No alerts match the selected filters.
              </div>
            ) : (
              <table className="w-full text-left text-xs font-mono">
                <thead className="bg-[#090d14] text-[10px] uppercase tracking-wider text-slate-400 border-b border-[#1b2331]">
                  <tr>
                    <th className="px-4 py-3">Severity &amp; Status</th>
                    <th className="px-4 py-3">Alert</th>
                    <th className="px-4 py-3">Location / Camera</th>
                    <th className="px-4 py-3">Triggered</th>
                    <th className="px-4 py-3 text-right">Actions</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-[#161e2b]">
                  {alerts.map((alert) => {
                    const cam = alert.camera_id ? cameraMap.get(alert.camera_id) : undefined
                    const isClosed = alert.status === 'resolved' || alert.status === 'false_positive'
                    return (
                      <tr key={alert.id} className="hover:bg-[#111722]/60 transition-colors">
                        <td className="px-4 py-3 whitespace-nowrap">
                          <div className="flex items-center gap-1.5">
                            <span
                              className={cn(
                                'rounded border px-2 py-0.5 text-[10px] font-bold uppercase',
                                SEVERITY_BADGE[alert.severity] || SEVERITY_BADGE.info
                              )}
                            >
                              {alert.severity}
                            </span>
                            <span
                              className={cn(
                                'rounded border px-2 py-0.5 text-[10px] uppercase',
                                ALERT_STATUS_BADGE[alert.status] || ALERT_STATUS_BADGE.open
                              )}
                            >
                              {alert.status.replace('_', ' ')}
                            </span>
                          </div>
                        </td>
                        <td className="px-4 py-3">
                          <p className="font-semibold text-slate-100">{alert.title}</p>
                          <p className="text-[11px] text-slate-400 mt-0.5">
                            #{alert.id} &bull;{' '}
                            {ALERT_TYPE_LABELS[alert.alert_type] || alert.alert_type}
                          </p>
                        </td>
                        <td className="px-4 py-3 text-slate-300">
                          <div className="flex items-center gap-1">
                            <Building2 className="h-3 w-3 text-slate-500" />
                            <span>
                              {locationMap.get(alert.location_id) || `Loc #${alert.location_id}`}
                            </span>
                          </div>
                          {alert.camera_id && (
                            <div className="flex items-center gap-1 text-[11px] text-slate-400 mt-0.5">
                              <Camera className="h-3 w-3 text-slate-500" />
                              <span>{cam ? `${cam.code} (${cam.name})` : `Cam #${alert.camera_id}`}</span>
                            </div>
                          )}
                        </td>
                        <td className="px-4 py-3 text-slate-400 whitespace-nowrap">
                          <div className="flex items-center gap-1">
                            <Clock className="h-3 w-3" />
                            <span>
                              {new Date(alert.triggered_at || alert.created_at).toLocaleString()}
                            </span>
                          </div>
                        </td>
                        <td className="px-4 py-3 text-right whitespace-nowrap">
                          <div className="inline-flex items-center gap-1.5">
                            <button
                              type="button"
                              onClick={() => setDetailAlertId(alert.id)}
                              className="rounded border border-[#243044] bg-[#111722] p-1.5 text-slate-300 hover:bg-[#1a2230] hover:text-white transition-colors"
                              title="Inspect Alert Details"
                            >
                              <Eye className="h-3.5 w-3.5" />
                            </button>

                            {canOperate && alert.status === 'open' && (
                              <button
                                type="button"
                                disabled={isMutating}
                                onClick={() => handleAcknowledge(alert)}
                                className="rounded border border-amber-500/30 bg-amber-500/10 px-2 py-1 text-[10px] text-amber-300 hover:bg-amber-500/20 disabled:opacity-50 transition-colors"
                                title="Acknowledge Alert"
                              >
                                Acknowledge
                              </button>
                            )}

                            {canOperate && !isClosed && (
                              <>
                                <button
                                  type="button"
                                  disabled={isMutating}
                                  onClick={() => {
                                    setResolveTarget({ alert, falsePositive: false })
                                    setResolutionNotes('')
                                  }}
                                  className="rounded border border-emerald-500/30 bg-emerald-500/10 px-2 py-1 text-[10px] text-emerald-300 hover:bg-emerald-500/20 disabled:opacity-50 transition-colors"
                                  title="Resolve Alert"
                                >
                                  <Check className="h-3 w-3 inline mr-0.5" />
                                  Resolve
                                </button>
                                <button
                                  type="button"
                                  disabled={isMutating}
                                  onClick={() => {
                                    setResolveTarget({ alert, falsePositive: true })
                                    setResolutionNotes('')
                                  }}
                                  className="rounded border border-slate-600/40 bg-slate-800/40 px-2 py-1 text-[10px] text-slate-300 hover:bg-slate-700/60 disabled:opacity-50 transition-colors"
                                  title="Mark False Positive"
                                >
                                  <Ban className="h-3 w-3 inline mr-0.5" />
                                  False Pos
                                </button>
                              </>
                            )}
                          </div>
                        </td>
                      </tr>
                    )
                  })}
                </tbody>
              </table>
            )}
          </div>
        )}

        {/* EVENTS TAB TABLE */}
        {activeTab === 'events' && (
          <div className="overflow-x-auto rounded-lg border border-[#1b2331]">
            {isLoadingEvents ? (
              <div className="py-16 text-center text-xs font-mono text-slate-400">
                Loading detection events...
              </div>
            ) : isEventsError ? (
              <div className="py-12 text-center text-xs font-mono text-rose-400">
                Failed to retrieve detection events from backend API.
              </div>
            ) : events.length === 0 ? (
              <div className="py-14 text-center text-xs font-mono text-slate-500">
                No detection events recorded for the current filters.
              </div>
            ) : (
              <table className="w-full text-left text-xs font-mono">
                <thead className="bg-[#090d14] text-[10px] uppercase tracking-wider text-slate-400 border-b border-[#1b2331]">
                  <tr>
                    <th className="px-4 py-3">Event Type</th>
                    <th className="px-4 py-3">Location / Camera</th>
                    <th className="px-4 py-3">Employee / Tracker</th>
                    <th className="px-4 py-3">Confidence</th>
                    <th className="px-4 py-3">Occurred At</th>
                    <th className="px-4 py-3 text-right">Details</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-[#161e2b]">
                  {events.map((ev: DetectionEvent) => {
                    const cam = cameraMap.get(ev.camera_id)
                    return (
                      <tr key={ev.id} className="hover:bg-[#111722]/60 transition-colors">
                        <td className="px-4 py-3 whitespace-nowrap">
                          <span className="rounded border border-cyan-500/30 bg-cyan-500/10 px-2 py-0.5 text-[10px] font-semibold text-cyan-300 uppercase">
                            {EVENT_TYPE_LABELS[ev.event_type] || ev.event_type}
                          </span>
                          <span className="ml-2 text-[10px] text-slate-500">#{ev.id}</span>
                        </td>
                        <td className="px-4 py-3">
                          <div className="text-slate-200">
                            {locationMap.get(ev.location_id) || `Location #${ev.location_id}`}
                          </div>
                          <div className="text-[11px] text-slate-400">
                            {cam ? `${cam.code} (${cam.name})` : `Camera #${ev.camera_id}`}
                          </div>
                        </td>
                        <td className="px-4 py-3 text-slate-300">
                          <div>
                            {ev.employee_id ? (
                              <span className="inline-flex items-center gap-1 text-emerald-300">
                                <User className="h-3 w-3" />
                                Emp #{ev.employee_id}
                              </span>
                            ) : (
                              <span className="text-slate-500">Unidentified</span>
                            )}
                          </div>
                          {ev.tracker_id && (
                            <div className="text-[10px] text-slate-500">Track: {ev.tracker_id}</div>
                          )}
                        </td>
                        <td className="px-4 py-3 whitespace-nowrap text-slate-300">
                          {typeof ev.confidence === 'number'
                            ? `${(ev.confidence * 100).toFixed(1)}%`
                            : '—'}
                        </td>
                        <td className="px-4 py-3 whitespace-nowrap text-slate-400">
                          {new Date(ev.occurred_at).toLocaleString()}
                        </td>
                        <td className="px-4 py-3 text-right">
                          <button
                            type="button"
                            onClick={() => setDetailEventId(ev.id)}
                            className="rounded border border-[#243044] bg-[#111722] p-1.5 text-slate-300 hover:bg-[#1a2230] hover:text-white transition-colors"
                            title="Inspect Event Payload"
                          >
                            <Eye className="h-3.5 w-3.5" />
                          </button>
                        </td>
                      </tr>
                    )
                  })}
                </tbody>
              </table>
            )}
          </div>
        )}

        {/* Pagination Footer */}
        <div className="flex items-center justify-between text-xs font-mono text-slate-400 pt-1">
          {activeTab === 'alerts' ? (
            <>
              <span>
                Page {alertsData?.page ?? 1} of {Math.max(1, alertsData?.pages ?? 1)} ({alertsData?.total ?? 0}{' '}
                alerts)
              </span>
              <div className="flex items-center gap-2">
                <button
                  type="button"
                  disabled={alertPage <= 1}
                  onClick={() => setAlertPage((p) => Math.max(1, p - 1))}
                  className="rounded border border-[#243044] bg-[#111722] p-1.5 hover:bg-[#18202d] disabled:opacity-40"
                >
                  <ChevronLeft className="h-4 w-4" />
                </button>
                <button
                  type="button"
                  disabled={!alertsData || alertPage >= alertsData.pages}
                  onClick={() => setAlertPage((p) => p + 1)}
                  className="rounded border border-[#243044] bg-[#111722] p-1.5 hover:bg-[#18202d] disabled:opacity-40"
                >
                  <ChevronRight className="h-4 w-4" />
                </button>
              </div>
            </>
          ) : (
            <>
              <span>
                Page {eventsData?.page ?? 1} of {Math.max(1, eventsData?.pages ?? 1)} ({eventsData?.total ?? 0}{' '}
                events)
              </span>
              <div className="flex items-center gap-2">
                <button
                  type="button"
                  disabled={eventPage <= 1}
                  onClick={() => setEventPage((p) => Math.max(1, p - 1))}
                  className="rounded border border-[#243044] bg-[#111722] p-1.5 hover:bg-[#18202d] disabled:opacity-40"
                >
                  <ChevronLeft className="h-4 w-4" />
                </button>
                <button
                  type="button"
                  disabled={!eventsData || eventPage >= eventsData.pages}
                  onClick={() => setEventPage((p) => p + 1)}
                  className="rounded border border-[#243044] bg-[#111722] p-1.5 hover:bg-[#18202d] disabled:opacity-40"
                >
                  <ChevronRight className="h-4 w-4" />
                </button>
              </div>
            </>
          )}
        </div>
      </div>

      {/* Resolve / False Positive Modal */}
      {resolveTarget && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/80 backdrop-blur-sm p-4">
          <div className="w-full max-w-md rounded-xl border border-[#222d3f] bg-[#0c1017] shadow-2xl overflow-hidden">
            <div className="flex items-center justify-between border-b border-[#1b2331] px-5 py-4 bg-[#090d14]">
              <h3 className="text-sm font-bold font-mono text-slate-100">
                {resolveTarget.falsePositive ? 'MARK FALSE POSITIVE' : 'RESOLVE ALERT'} #{resolveTarget.alert.id}
              </h3>
              <button
                onClick={() => setResolveTarget(null)}
                className="text-slate-400 hover:text-white"
              >
                <X className="h-4 w-4" />
              </button>
            </div>
            <form onSubmit={handleConfirmResolve} className="p-5 space-y-4 text-xs font-mono">
              <p className="text-slate-300">
                {resolveTarget.alert.title}
              </p>
              <div>
                <label className="block text-[11px] uppercase text-slate-400 mb-1">
                  Resolution Notes (Optional)
                </label>
                <textarea
                  rows={3}
                  maxLength={500}
                  value={resolutionNotes}
                  onChange={(e) => setResolutionNotes(e.target.value)}
                  placeholder="Document verification findings or operator action taken..."
                  className="w-full rounded-md border border-[#243044] bg-[#111722] px-3 py-2 text-slate-100 placeholder-slate-500 focus:border-emerald-500 focus:outline-none"
                />
              </div>
              <div className="flex justify-end gap-2 pt-2">
                <button
                  type="button"
                  onClick={() => setResolveTarget(null)}
                  className="rounded-md border border-[#243044] bg-[#111722] px-3.5 py-2 text-slate-300 hover:text-white"
                >
                  Cancel
                </button>
                <button
                  type="submit"
                  disabled={isMutating}
                  className={cn(
                    'rounded-md px-4 py-2 font-semibold text-white disabled:opacity-50',
                    resolveTarget.falsePositive
                      ? 'bg-slate-600 hover:bg-slate-500'
                      : 'bg-emerald-600 hover:bg-emerald-500'
                  )}
                >
                  {isMutating ? 'Saving...' : resolveTarget.falsePositive ? 'Confirm False Positive' : 'Confirm Resolution'}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}

      {/* Alert Detail Modal */}
      {detailAlertId !== null && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/80 backdrop-blur-sm p-4">
          <div className="flex flex-col max-h-[85vh] w-full max-w-2xl rounded-xl border border-[#222d3f] bg-[#0c1017] shadow-2xl overflow-hidden">
            <div className="flex shrink-0 items-center justify-between border-b border-[#1b2331] px-6 py-4 bg-[#090d14]">
              <h3 className="text-sm font-bold font-mono text-slate-100">
                ALERT AUDIT RECORD #{detailAlertId}
              </h3>
              <button
                onClick={() => setDetailAlertId(null)}
                className="text-slate-400 hover:text-white"
              >
                <X className="h-5 w-5" />
              </button>
            </div>
            <div className="flex-1 overflow-y-auto p-6 text-xs font-mono space-y-4">
              {isLoadingAlertDetail || !alertDetail ? (
                <div className="py-10 text-center text-slate-400">Loading alert details...</div>
              ) : (
                <>
                  <div className="flex flex-wrap items-center gap-2">
                    <span
                      className={cn(
                        'rounded border px-2 py-0.5 text-[10px] font-bold uppercase',
                        SEVERITY_BADGE[alertDetail.severity] || SEVERITY_BADGE.info
                      )}
                    >
                      {alertDetail.severity}
                    </span>
                    <span
                      className={cn(
                        'rounded border px-2 py-0.5 text-[10px] uppercase',
                        ALERT_STATUS_BADGE[alertDetail.status] || ALERT_STATUS_BADGE.open
                      )}
                    >
                      {alertDetail.status}
                    </span>
                    <span className="text-slate-400">{alertDetail.alert_type}</span>
                  </div>
                  <div>
                    <h4 className="text-sm font-semibold text-slate-100">{alertDetail.title}</h4>
                    {alertDetail.description && (
                      <p className="mt-1 text-slate-300 leading-relaxed">{alertDetail.description}</p>
                    )}
                  </div>
                  <div className="grid grid-cols-1 sm:grid-cols-2 gap-3 rounded-lg border border-[#1e2633] bg-[#0f141d] p-4">
                    <div>
                      <span className="text-slate-500">LOCATION:</span>
                      <p className="text-slate-200">{alertDetail.location_name || `Loc #${alertDetail.location_id}`}</p>
                    </div>
                    <div>
                      <span className="text-slate-500">CAMERA:</span>
                      <p className="text-slate-200">
                        {alertDetail.camera_code
                          ? `${alertDetail.camera_code} (${alertDetail.camera_name})`
                          : alertDetail.camera_id
                          ? `Cam #${alertDetail.camera_id}`
                          : 'N/A'}
                      </p>
                    </div>
                    <div>
                      <span className="text-slate-500">EMPLOYEE:</span>
                      <p className="text-slate-200">
                        {alertDetail.employee_name
                          ? `${alertDetail.employee_name} (${alertDetail.employee_code})`
                          : 'Unassigned / Unknown'}
                      </p>
                    </div>
                    <div>
                      <span className="text-slate-500">WORKSTATION ZONE:</span>
                      <p className="text-slate-200">{alertDetail.zone_name || 'N/A'}</p>
                    </div>
                    <div>
                      <span className="text-slate-500">ACKNOWLEDGED BY:</span>
                      <p className="text-slate-200">
                        {alertDetail.acknowledged_by_user_email || 'Pending'}
                      </p>
                    </div>
                    <div>
                      <span className="text-slate-500">RESOLVED BY:</span>
                      <p className="text-slate-200">
                        {alertDetail.resolved_by_user_email || 'Pending'}
                      </p>
                    </div>
                  </div>
                  {alertDetail.resolution_notes && (
                    <div className="rounded-lg border border-[#1e2633] bg-[#0f141d] p-3">
                      <span className="text-slate-500 block mb-1">RESOLUTION NOTES:</span>
                      <p className="text-slate-200">{alertDetail.resolution_notes}</p>
                    </div>
                  )}
                </>
              )}
            </div>
          </div>
        </div>
      )}

      {/* Event Detail Modal */}
      {detailEventId !== null && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/80 backdrop-blur-sm p-4">
          <div className="flex flex-col max-h-[85vh] w-full max-w-2xl rounded-xl border border-[#222d3f] bg-[#0c1017] shadow-2xl overflow-hidden">
            <div className="flex shrink-0 items-center justify-between border-b border-[#1b2331] px-6 py-4 bg-[#090d14]">
              <h3 className="text-sm font-bold font-mono text-slate-100">
                DETECTION EVENT RECORD #{detailEventId}
              </h3>
              <button
                onClick={() => setDetailEventId(null)}
                className="text-slate-400 hover:text-white"
              >
                <X className="h-5 w-5" />
              </button>
            </div>
            <div className="flex-1 overflow-y-auto p-6 text-xs font-mono space-y-4">
              {isLoadingEventDetail || !eventDetail ? (
                <div className="py-10 text-center text-slate-400">Loading detection event...</div>
              ) : (
                <>
                  <div className="grid grid-cols-1 sm:grid-cols-2 gap-3 rounded-lg border border-[#1e2633] bg-[#0f141d] p-4">
                    <div>
                      <span className="text-slate-500">EVENT TYPE:</span>
                      <p className="text-cyan-300 font-semibold">{eventDetail.event_type}</p>
                    </div>
                    <div>
                      <span className="text-slate-500">OCCURRED AT:</span>
                      <p className="text-slate-200">{new Date(eventDetail.occurred_at).toLocaleString()}</p>
                    </div>
                    <div>
                      <span className="text-slate-500">LOCATION:</span>
                      <p className="text-slate-200">{eventDetail.location_name || `Loc #${eventDetail.location_id}`}</p>
                    </div>
                    <div>
                      <span className="text-slate-500">CAMERA:</span>
                      <p className="text-slate-200">
                        {eventDetail.camera_code
                          ? `${eventDetail.camera_code} (${eventDetail.camera_name})`
                          : `Cam #${eventDetail.camera_id}`}
                      </p>
                    </div>
                    <div>
                      <span className="text-slate-500">EMPLOYEE:</span>
                      <p className="text-slate-200">
                        {eventDetail.employee_name
                          ? `${eventDetail.employee_name} (${eventDetail.employee_code})`
                          : 'Unidentified'}
                      </p>
                    </div>
                    <div>
                      <span className="text-slate-500">TRACKER / ZONE:</span>
                      <p className="text-slate-200">
                        {eventDetail.tracker_id || 'N/A'} &bull; {eventDetail.zone_name || 'No Zone'}
                      </p>
                    </div>
                  </div>

                  <div>
                    <span className="text-slate-400 block mb-1.5">TELEMETRY METADATA JSON:</span>
                    <pre className="rounded-lg border border-[#1e2633] bg-[#070a0f] p-3 text-[11px] text-slate-300 overflow-x-auto">
                      {JSON.stringify(eventDetail.metadata_json || {}, null, 2)}
                    </pre>
                  </div>
                </>
              )}
            </div>
          </div>
        </div>
      )}
    </div>
  )
}
