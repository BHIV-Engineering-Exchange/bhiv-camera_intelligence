import React, { useState } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import {
  Cpu,
  RefreshCw,
  CheckCircle2,
  AlertTriangle,
  AlertCircle,
  Database,
  Activity,
  Camera,
  HardDrive,
  Zap,
  Monitor,
  Server,
  X,
} from 'lucide-react'

import { useAuth } from '@/context/useAuth'
import { systemService } from '@/services/systemService'
import { cn } from '@/lib/utils'

function formatUptime(seconds?: number | null): string {
  if (typeof seconds !== 'number' || Number.isNaN(seconds) || seconds < 0) return '—'
  const hrs = Math.floor(seconds / 3600)
  const mins = Math.floor((seconds % 3600) / 60)
  const secs = Math.floor(seconds % 60)
  if (hrs > 0) return `${hrs}h ${mins}m ${secs}s`
  if (mins > 0) return `${mins}m ${secs}s`
  return `${secs}s`
}

function formatEpoch(epoch?: number | null): string {
  if (typeof epoch !== 'number' || epoch <= 0) return 'Never'
  return new Date(epoch * 1000).toLocaleString()
}

export const AIEngine: React.FC = () => {
  const { user } = useAuth()
  const queryClient = useQueryClient()

  const canOperate =
    user?.system_role === 'super_admin' ||
    user?.system_role === 'location_admin' ||
    user?.system_role === 'operator'

  const [isSyncing, setIsSyncing] = useState(false)
  const [feedback, setFeedback] = useState<{
    type: 'success' | 'error'
    message: string
  } | null>(null)

  const {
    data,
    isLoading,
    isFetching,
    isError,
    refetch,
  } = useQuery({
    queryKey: ['system-ai-engine-status'],
    queryFn: () => systemService.getAIEngineStatus(),
    refetchInterval: 10000,
  })

  const handleSyncEdge = async () => {
    setFeedback(null)
    setIsSyncing(true)
    try {
      const res = await systemService.triggerEdgeSync()
      setFeedback({
        type: 'success',
        message: res.message || 'Edge configuration and face templates synchronized.',
      })
      void queryClient.invalidateQueries({ queryKey: ['system-ai-engine-status'] })
    } catch (err: any) {
      const detail = err.response?.data?.detail
      setFeedback({
        type: 'error',
        message:
          typeof detail === 'string'
            ? detail
            : 'Failed to trigger Edge AI Engine configuration sync.',
      })
    } finally {
      setIsSyncing(false)
    }
  }

  const edgeOnline = Boolean(data?.edge_online)
  const edge = data?.edge_telemetry
  const dbSummary = data?.database_summary
  const hw = edge?.hardware
  const pipe = edge?.pipeline
  const dispatcher = edge?.telemetry_dispatcher

  const vramPercent =
    hw?.vram_allocated_mb != null && hw?.vram_total_mb
      ? Math.min(100, Math.round((hw.vram_allocated_mb / hw.vram_total_mb) * 100))
      : null

  return (
    <div className="space-y-6">
      {/* Page Header */}
      <div className="flex flex-col gap-4 sm:flex-row sm:items-center sm:justify-between">
        <div>
          <div className="flex items-center gap-2.5">
            <Cpu className="h-5 w-5 text-emerald-400" />
            <h1 className="text-xl font-bold tracking-tight text-slate-100">
              AI Engine &amp; Edge Runtime Telemetry
            </h1>
          </div>
          <p className="mt-1 text-xs text-slate-400">
            Live runtime metrics from Edge Ingestion Service, GPU/ONNX models, and SQLite WAL telemetry buffer.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2.5">
          {canOperate && (
            <button
              type="button"
              onClick={handleSyncEdge}
              disabled={isSyncing}
              className="flex items-center gap-1.5 rounded-lg border border-emerald-500/40 bg-emerald-600/20 px-3.5 py-2 text-xs font-mono font-semibold text-emerald-300 hover:bg-emerald-600/30 disabled:opacity-50 transition-colors"
            >
              <Zap className={cn('h-3.5 w-3.5', isSyncing && 'animate-pulse')} />
              <span>{isSyncing ? 'Syncing Edge...' : 'Sync Edge Config'}</span>
            </button>
          )}
          <button
            type="button"
            onClick={() => refetch()}
            className="flex items-center gap-1.5 rounded-lg border border-[#243044] bg-[#111722] px-3 py-2 text-xs font-mono text-slate-300 hover:bg-[#18202d] hover:text-white transition-colors"
          >
            <RefreshCw className={cn('h-3.5 w-3.5 text-cyan-400', isFetching && 'animate-spin')} />
            <span>Refresh</span>
          </button>
        </div>
      </div>

      {/* Action Feedback */}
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

      {isLoading ? (
        <div className="rounded-xl border border-[#1e2633] bg-[#0d1117] py-20 text-center text-xs font-mono text-slate-400">
          Querying Edge AI Engine telemetry and database state...
        </div>
      ) : isError || !data ? (
        <div className="rounded-xl border border-rose-500/30 bg-rose-500/10 py-12 text-center text-xs font-mono text-rose-300">
          Failed to retrieve system telemetry from backend `/api/v1/system/ai-engine/status`.
        </div>
      ) : (
        <>
          {/* Honest Edge Connectivity Banner */}
          <div
            className={cn(
              'flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between rounded-xl border p-4 text-xs font-mono',
              edgeOnline && edge?.service_status !== 'degraded'
                ? 'border-emerald-500/30 bg-emerald-500/10 text-emerald-200'
                : edgeOnline
                ? 'border-amber-500/30 bg-amber-500/10 text-amber-200'
                : 'border-rose-500/30 bg-rose-500/10 text-rose-200'
            )}
          >
            <div className="flex items-start gap-3">
              {edgeOnline && edge?.service_status !== 'degraded' ? (
                <CheckCircle2 className="h-5 w-5 shrink-0 text-emerald-400 mt-0.5" />
              ) : edgeOnline ? (
                <AlertTriangle className="h-5 w-5 shrink-0 text-amber-400 mt-0.5" />
              ) : (
                <AlertCircle className="h-5 w-5 shrink-0 text-rose-400 mt-0.5" />
              )}
              <div>
                <p className="font-bold uppercase tracking-wider">
                  {edgeOnline
                    ? `EDGE INGESTION SERVICE: ${(edge?.service_status || edge?.status || 'RUNNING').toUpperCase()}`
                    : 'EDGE INGESTION SERVICE: OFFLINE / UNREACHABLE'}
                </p>
                <p className="mt-1 text-[11px] opacity-90">
                  {edgeOnline
                    ? `Uptime: ${formatUptime(edge?.uptime_seconds)} • Last Backend Sync: ${formatEpoch(
                        edge?.last_sync_at
                      )}${edge?.last_sync_error ? ` • Sync Error: ${edge.last_sync_error}` : ''}`
                    : 'No loopback connection on 127.0.0.1:8001. Start the AI Edge worker via `.\\run.ps1 edge` to enable live stream decoding and inference.'}
                </p>
              </div>
            </div>

            <div className="text-[11px] text-right shrink-0">
              <div className="opacity-75">Checked at</div>
              <div className="font-semibold">{new Date(data.checked_at).toLocaleTimeString()}</div>
            </div>
          </div>

          {/* Operational DB KPI Strip */}
          <div className="grid grid-cols-2 gap-4 lg:grid-cols-5">
            <div className="rounded-xl border border-[#1e2633] bg-[#0d1117] p-4">
              <div className="flex items-center justify-between text-[11px] text-slate-400 font-mono">
                <span>POSTGRESQL</span>
                <Database className="h-4 w-4 text-emerald-400" />
              </div>
              <p className="mt-2 text-lg font-bold font-mono text-slate-100">
                {dbSummary?.database_healthy ? 'CONNECTED' : 'ERROR'}
              </p>
              <p className="mt-1 text-[11px] text-slate-500">
                {dbSummary?.active_locations ?? 0} active location(s)
              </p>
            </div>

            <div className="rounded-xl border border-[#1e2633] bg-[#0d1117] p-4">
              <div className="flex items-center justify-between text-[11px] text-slate-400 font-mono">
                <span>ACTIVE CAMERAS</span>
                <Camera className="h-4 w-4 text-cyan-400" />
              </div>
              <p className="mt-2 text-lg font-bold font-mono text-slate-100">
                {edgeOnline ? `${edge?.online_count ?? 0} / ${edge?.camera_count ?? 0}` : `${dbSummary?.cameras_online_db ?? 0} / ${dbSummary?.cameras_active ?? 0}`}
              </p>
              <p className="mt-1 text-[11px] text-slate-500">
                {edgeOnline ? 'Live Edge workers online' : 'DB status (Edge offline)'}
              </p>
            </div>

            <div className="rounded-xl border border-[#1e2633] bg-[#0d1117] p-4">
              <div className="flex items-center justify-between text-[11px] text-slate-400 font-mono">
                <span>FACE TEMPLATES</span>
                <Server className="h-4 w-4 text-emerald-400" />
              </div>
              <p className="mt-2 text-lg font-bold font-mono text-slate-100">
                {pipe ? pipe.enrolled_templates : dbSummary?.enrolled_templates_active ?? 0}
              </p>
              <p className="mt-1 text-[11px] text-slate-500">
                DB templates: {dbSummary?.enrolled_templates_active ?? 0}
              </p>
            </div>

            <div className="rounded-xl border border-[#1e2633] bg-[#0d1117] p-4">
              <div className="flex items-center justify-between text-[11px] text-slate-400 font-mono">
                <span>EVENTS (24H)</span>
                <Activity className="h-4 w-4 text-cyan-400" />
              </div>
              <p className="mt-2 text-lg font-bold font-mono text-slate-100">
                {dbSummary?.events_last_24h ?? 0}
              </p>
              <p className="mt-1 text-[11px] text-slate-500">
                {dbSummary?.zones_active ?? 0} active zones
              </p>
            </div>

            <div className="rounded-xl border border-[#1e2633] bg-[#0d1117] p-4">
              <div className="flex items-center justify-between text-[11px] text-slate-400 font-mono">
                <span>ACTIVE ALERTS</span>
                <AlertTriangle className="h-4 w-4 text-amber-400" />
              </div>
              <p className="mt-2 text-lg font-bold font-mono text-slate-100">
                {dbSummary?.open_alerts ?? 0}
              </p>
              <p className="mt-1 text-[11px] text-slate-500">Open or acknowledged</p>
            </div>
          </div>

          {/* Hardware + Pipeline & SQLite WAL Dispatcher */}
          <div className="grid grid-cols-1 gap-6 lg:grid-cols-2">
            {/* GPU & Inference Pipeline */}
            <div className="rounded-xl border border-[#1e2633] bg-[#0d1117] p-5 space-y-4 font-mono">
              <div className="flex items-center justify-between border-b border-[#1b2331] pb-3">
                <div className="flex items-center gap-2 text-xs font-bold uppercase tracking-wider text-slate-200">
                  <Cpu className="h-4 w-4 text-emerald-400" />
                  <span>GPU &amp; Deep Learning Pipeline</span>
                </div>
                {hw && (
                  <span
                    className={cn(
                      'rounded border px-2 py-0.5 text-[10px] font-bold',
                      hw.cuda_available && hw.cuda_enabled
                        ? 'border-emerald-500/30 bg-emerald-500/10 text-emerald-300'
                        : 'border-amber-500/30 bg-amber-500/10 text-amber-300'
                    )}
                  >
                    {hw.cuda_available && hw.cuda_enabled ? 'CUDA ACCELERATED' : 'CPU MODE'}
                  </span>
                )}
              </div>

              {!edgeOnline || !hw ? (
                <p className="py-6 text-xs text-slate-500">
                  GPU and inference pipeline telemetry is available when Edge Ingestion Service is running.
                </p>
              ) : (
                <div className="space-y-4 text-xs">
                  <div className="grid grid-cols-2 gap-3">
                    <div className="rounded-lg border border-[#1b2331] bg-[#090d14] p-3">
                      <span className="text-[10px] text-slate-500">COMPUTE DEVICE</span>
                      <p className="mt-1 font-semibold text-slate-100 truncate">{hw.device_name}</p>
                    </div>
                    <div className="rounded-lg border border-[#1b2331] bg-[#090d14] p-3">
                      <span className="text-[10px] text-slate-500">TARGET SAMPLING FPS</span>
                      <p className="mt-1 font-semibold text-cyan-300">
                        {hw.sampling_fps ?? '—'} FPS / cam
                      </p>
                    </div>
                  </div>

                  {hw.vram_total_mb != null && (
                    <div className="space-y-1.5">
                      <div className="flex justify-between text-[11px] text-slate-400">
                        <span>GPU VRAM Allocated / Reserved</span>
                        <span>
                          {hw.vram_allocated_mb ?? 0} MB / {hw.vram_total_mb} MB (
                          {vramPercent ?? 0}%)
                        </span>
                      </div>
                      <div className="h-2 w-full rounded-full bg-[#18202d] overflow-hidden">
                        <div
                          className="h-full bg-emerald-500 transition-all"
                          style={{ width: `${vramPercent ?? 0}%` }}
                        />
                      </div>
                    </div>
                  )}

                  {/* Loaded Models */}
                  <div className="flex flex-wrap gap-2">
                    <span
                      className={cn(
                        'rounded border px-2 py-1 text-[10px]',
                        hw.models.yolo_loaded
                          ? 'border-emerald-500/30 bg-emerald-500/10 text-emerald-300'
                          : 'border-slate-600 bg-slate-800/40 text-slate-400'
                      )}
                    >
                      YOLO11s + ByteTrack: {hw.models.yolo_loaded ? 'READY' : 'UNLOADED'}
                    </span>
                    <span
                      className={cn(
                        'rounded border px-2 py-1 text-[10px]',
                        hw.models.face_loaded
                          ? 'border-emerald-500/30 bg-emerald-500/10 text-emerald-300'
                          : 'border-amber-500/30 bg-amber-500/10 text-amber-300'
                      )}
                    >
                      RetinaFace + AuraFace: {hw.models.face_loaded ? 'READY' : 'UNLOADED'}
                    </span>
                    <span
                      className={cn(
                        'rounded border px-2 py-1 text-[10px]',
                        hw.models.reid_loaded
                          ? 'border-emerald-500/30 bg-emerald-500/10 text-emerald-300'
                          : 'border-slate-600 bg-slate-800/40 text-slate-400'
                      )}
                    >
                      MobileNetV3 ReID: {hw.models.reid_loaded ? 'READY' : 'OFFLINE'}
                    </span>
                  </div>

                  {/* Pipeline Counters */}
                  {pipe && (
                    <div className="grid grid-cols-2 sm:grid-cols-4 gap-2 pt-1">
                      <div className="rounded border border-[#1b2331] bg-[#090d14] p-2.5">
                        <span className="text-[10px] text-slate-500">FRAMES</span>
                        <p className="mt-0.5 font-bold text-slate-100">
                          {pipe.total_frames_processed}
                        </p>
                      </div>
                      <div className="rounded border border-[#1b2331] bg-[#090d14] p-2.5">
                        <span className="text-[10px] text-slate-500">PERSONS</span>
                        <p className="mt-0.5 font-bold text-slate-100">
                          {pipe.total_persons_detected}
                        </p>
                      </div>
                      <div className="rounded border border-[#1b2331] bg-[#090d14] p-2.5">
                        <span className="text-[10px] text-slate-500">EVENTS</span>
                        <p className="mt-0.5 font-bold text-cyan-300">
                          {pipe.total_events_generated}
                        </p>
                      </div>
                      <div className="rounded border border-[#1b2331] bg-[#090d14] p-2.5">
                        <span className="text-[10px] text-slate-500">AVG LATENCY</span>
                        <p className="mt-0.5 font-bold text-emerald-300">
                          {pipe.avg_inference_latency_ms} ms
                        </p>
                      </div>
                    </div>
                  )}
                </div>
              )}
            </div>

            {/* Persistent SQLite WAL Dispatcher */}
            <div className="rounded-xl border border-[#1e2633] bg-[#0d1117] p-5 space-y-4 font-mono">
              <div className="flex items-center justify-between border-b border-[#1b2331] pb-3">
                <div className="flex items-center gap-2 text-xs font-bold uppercase tracking-wider text-slate-200">
                  <HardDrive className="h-4 w-4 text-cyan-400" />
                  <span>SQLite WAL Telemetry Dispatcher</span>
                </div>
                {dispatcher && (
                  <span
                    className={cn(
                      'rounded border px-2 py-0.5 text-[10px] font-bold',
                      dispatcher.is_connected
                        ? 'border-emerald-500/30 bg-emerald-500/10 text-emerald-300'
                        : 'border-amber-500/30 bg-amber-500/10 text-amber-300'
                    )}
                  >
                    {dispatcher.is_connected ? 'UPLINK ACTIVE' : 'BUFFERING'}
                  </span>
                )}
              </div>

              {!edgeOnline || !dispatcher ? (
                <p className="py-6 text-xs text-slate-500">
                  Dispatcher queue backlog metrics appear when Edge Ingestion Service is active.
                </p>
              ) : (
                <div className="space-y-4 text-xs">
                  <div className="grid grid-cols-2 sm:grid-cols-3 gap-3">
                    <div className="rounded-lg border border-[#1b2331] bg-[#090d14] p-3">
                      <span className="text-[10px] text-slate-500">QUEUED BACKLOG</span>
                      <p className="mt-1 text-base font-bold text-amber-300">
                        {dispatcher.queue_size}
                      </p>
                    </div>
                    <div className="rounded-lg border border-[#1b2331] bg-[#090d14] p-3">
                      <span className="text-[10px] text-slate-500">DISPATCHED</span>
                      <p className="mt-1 text-base font-bold text-emerald-300">
                        {dispatcher.total_dispatched}
                      </p>
                    </div>
                    <div className="rounded-lg border border-[#1b2331] bg-[#090d14] p-3">
                      <span className="text-[10px] text-slate-500">ENQUEUED</span>
                      <p className="mt-1 text-base font-bold text-slate-100">
                        {dispatcher.total_enqueued}
                      </p>
                    </div>
                    <div className="rounded-lg border border-[#1b2331] bg-[#090d14] p-3">
                      <span className="text-[10px] text-slate-500">RETRIED</span>
                      <p className="mt-1 text-base font-bold text-cyan-300">
                        {dispatcher.total_retried}
                      </p>
                    </div>
                    <div className="rounded-lg border border-[#1b2331] bg-[#090d14] p-3">
                      <span className="text-[10px] text-slate-500">DROPPED</span>
                      <p className="mt-1 text-base font-bold text-rose-300">
                        {dispatcher.total_dropped}
                      </p>
                    </div>
                    <div className="rounded-lg border border-[#1b2331] bg-[#090d14] p-3">
                      <span className="text-[10px] text-slate-500">FAILURES</span>
                      <p className="mt-1 text-base font-bold text-slate-200">
                        {dispatcher.consecutive_failures}
                      </p>
                    </div>
                  </div>
                  {dispatcher.queue_db_name && (
                    <p className="text-[11px] text-slate-500">
                      Local WAL queue store: <span className="text-slate-300">{dispatcher.queue_db_name}</span>
                    </p>
                  )}
                </div>
              )}
            </div>
          </div>

          {/* Camera Workers Table */}
          <div className="rounded-xl border border-[#1e2633] bg-[#0d1117] p-5 space-y-3">
            <div className="flex items-center justify-between">
              <h2 className="text-xs font-bold uppercase tracking-wider text-slate-200 font-mono flex items-center gap-2">
                <Camera className="h-4 w-4 text-cyan-400" />
                <span>Edge Camera Stream Workers ({edge?.cameras.length ?? 0})</span>
              </h2>
            </div>

            {!edgeOnline ? (
              <p className="py-8 text-center text-xs font-mono text-slate-500">
                Edge service offline — start `.\run.ps1 edge` to inspect per-camera worker FPS and decode status.
              </p>
            ) : edge && edge.cameras.length === 0 ? (
              <p className="py-8 text-center text-xs font-mono text-slate-500">
                No active camera workers loaded inside your authorized scope.
              </p>
            ) : (
              <div className="overflow-x-auto rounded-lg border border-[#1b2331]">
                <table className="w-full text-left text-xs font-mono">
                  <thead className="bg-[#090d14] text-[10px] uppercase text-slate-400 border-b border-[#1b2331]">
                    <tr>
                      <th className="px-4 py-2.5">Camera</th>
                      <th className="px-4 py-2.5">Status</th>
                      <th className="px-4 py-2.5">Capture / Sample FPS</th>
                      <th className="px-4 py-2.5">Frames</th>
                      <th className="px-4 py-2.5">Reconnects</th>
                      <th className="px-4 py-2.5">Viewers</th>
                      <th className="px-4 py-2.5">Diagnostics</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-[#161e2b]">
                    {edge?.cameras.map((cam) => (
                      <tr key={cam.camera_id} className="hover:bg-[#111722]/60">
                        <td className="px-4 py-2.5 font-semibold text-slate-200">
                          {cam.camera_code || `CAM-${cam.camera_id}`}
                          {cam.name ? ` — ${cam.name}` : ''}
                        </td>
                        <td className="px-4 py-2.5">
                          <span
                            className={cn(
                              'rounded border px-2 py-0.5 text-[10px] uppercase',
                              cam.status === 'online'
                                ? 'border-emerald-500/30 bg-emerald-500/10 text-emerald-300'
                                : 'border-rose-500/30 bg-rose-500/10 text-rose-300'
                            )}
                          >
                            {cam.status}
                          </span>
                        </td>
                        <td className="px-4 py-2.5 text-slate-300">
                          {typeof cam.fps_captured === 'number' ? cam.fps_captured.toFixed(1) : '0.0'} /{' '}
                          {typeof cam.fps_sampled === 'number' ? cam.fps_sampled.toFixed(1) : '0.0'}
                        </td>
                        <td className="px-4 py-2.5 text-slate-300">
                          {cam.total_frames_captured ?? 0}
                        </td>
                        <td className="px-4 py-2.5 text-slate-400">{cam.total_reconnects ?? 0}</td>
                        <td className="px-4 py-2.5 text-cyan-300">
                          {edge.active_viewers?.[String(cam.camera_id)] ?? 0}
                        </td>
                        <td className="px-4 py-2.5 text-[11px] text-rose-300">
                          {cam.last_error || <span className="text-slate-500">Nominal</span>}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>

          {/* Live Workstation Zone States */}
          {edgeOnline && edge && edge.workstations.length > 0 && (
            <div className="rounded-xl border border-[#1e2633] bg-[#0d1117] p-5 space-y-3">
              <h2 className="text-xs font-bold uppercase tracking-wider text-slate-200 font-mono flex items-center gap-2">
                <Monitor className="h-4 w-4 text-emerald-400" />
                <span>Live Workstation Occupancy State ({edge.workstations.length})</span>
              </h2>
              <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-3">
                {edge.workstations.map((wz) => (
                  <div
                    key={wz.zone_id}
                    className="rounded-lg border border-[#1b2331] bg-[#090d14] p-3 text-xs font-mono"
                  >
                    <div className="flex items-center justify-between">
                      <span className="font-semibold text-slate-100">
                        {wz.zone_code || `ZONE #${wz.zone_id}`}
                      </span>
                      <span
                        className={cn(
                          'rounded border px-2 py-0.5 text-[10px] uppercase',
                          wz.occupied
                            ? 'border-emerald-500/30 bg-emerald-500/10 text-emerald-300'
                            : 'border-slate-600/40 bg-slate-800/40 text-slate-400'
                        )}
                      >
                        {wz.state || (wz.occupied ? 'occupied' : 'vacant')}
                      </span>
                    </div>
                    {wz.name && <p className="mt-1 text-[11px] text-slate-400">{wz.name}</p>}
                    <p className="mt-1 text-[10px] text-slate-500">
                      Idle: {Math.round(wz.idle_seconds ?? 0)}s &bull; Occupant Emp:{' '}
                      {wz.occupant_employee_id ?? 'None'}
                    </p>
                  </div>
                ))}
              </div>
            </div>
          )}
        </>
      )}
    </div>
  )
}
