import React, { useState } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import {
  Settings as SettingsIcon,
  User,
  Shield,
  Building2,
  Webcam,
  KeyRound,
  LogOut,
  Server,
  CheckCircle2,
  AlertCircle,
  X,
} from 'lucide-react'

import { useAuth } from '@/context/useAuth'
import { systemService } from '@/services/systemService'
import { cameraService } from '@/services/cameraService'
import { cn } from '@/lib/utils'

export const Settings: React.FC = () => {
  const { user, logout } = useAuth()
  const queryClient = useQueryClient()

  const canManageEdge =
    user?.system_role === 'super_admin' || user?.system_role === 'location_admin'

  // Feedback banner
  const [feedback, setFeedback] = useState<{
    type: 'success' | 'error'
    message: string
  } | null>(null)

  // Password Change state
  const [currentPassword, setCurrentPassword] = useState('')
  const [newPassword, setNewPassword] = useState('')
  const [confirmPassword, setConfirmPassword] = useState('')
  const [isUpdatingPassword, setIsUpdatingPassword] = useState(false)

  // Webcam toggle saving state
  const [isUpdatingWebcam, setIsUpdatingWebcam] = useState(false)

  const { data: sysInfo, isLoading: isLoadingSysInfo } = useQuery({
    queryKey: ['system-info'],
    queryFn: () => systemService.getSystemInfo(),
  })

  const { data: webcamPrefs, isLoading: isLoadingWebcam } = useQuery({
    queryKey: ['webcam-preferences-settings'],
    queryFn: () => cameraService.getWebcamPreferences(),
  })

  const handlePasswordSubmit = async (e: React.FormEvent) => {
    e.preventDefault()
    setFeedback(null)

    if (newPassword.length < 8) {
      setFeedback({
        type: 'error',
        message: 'New password must be at least 8 characters long.',
      })
      return
    }
    if (newPassword !== confirmPassword) {
      setFeedback({
        type: 'error',
        message: 'New password and confirmation do not match.',
      })
      return
    }

    setIsUpdatingPassword(true)
    try {
      const res = await systemService.changePassword({
        current_password: currentPassword,
        new_password: newPassword,
      })
      setCurrentPassword('')
      setNewPassword('')
      setConfirmPassword('')
      setFeedback({
        type: 'success',
        message: res.message || 'Password updated successfully.',
      })
    } catch (err: any) {
      const detail = err.response?.data?.detail
      setFeedback({
        type: 'error',
        message: typeof detail === 'string' ? detail : 'Failed to update password.',
      })
    } finally {
      setIsUpdatingPassword(false)
    }
  }

  const handleToggleWebcam = async (
    field: 'consent_granted' | 'auto_start_enabled',
    value: boolean
  ) => {
    setFeedback(null)
    setIsUpdatingWebcam(true)
    try {
      await cameraService.updateWebcamPreferences({ [field]: value })
      void queryClient.invalidateQueries({ queryKey: ['webcam-preferences-settings'] })
      setFeedback({
        type: 'success',
        message: 'Updated Edge local webcam consent & auto-start preferences.',
      })
    } catch (err: any) {
      const detail = err.response?.data?.detail
      setFeedback({
        type: 'error',
        message: typeof detail === 'string' ? detail : 'Failed to update webcam preferences.',
      })
    } finally {
      setIsUpdatingWebcam(false)
    }
  }

  return (
    <div className="space-y-6">
      {/* Header */}
      <div className="flex flex-col gap-4 sm:flex-row sm:items-center sm:justify-between">
        <div>
          <div className="flex items-center gap-2.5">
            <SettingsIcon className="h-5 w-5 text-emerald-400" />
            <h1 className="text-xl font-bold tracking-tight text-slate-100">
              System Configuration &amp; Account Security
            </h1>
          </div>
          <p className="mt-1 text-xs text-slate-400">
            Manage authenticated session security, Edge webcam policies, and inspect sanitized runtime settings.
          </p>
        </div>

        <button
          type="button"
          onClick={() => void logout()}
          className="flex items-center gap-1.5 rounded-lg border border-rose-500/30 bg-rose-500/10 px-3.5 py-2 text-xs font-mono font-semibold text-rose-300 hover:bg-rose-500/20 transition-colors"
        >
          <LogOut className="h-3.5 w-3.5" />
          <span>Sign Out</span>
        </button>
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

      <div className="grid grid-cols-1 gap-6 lg:grid-cols-2">
        {/* Operator Profile & RBAC Scope */}
        <div className="rounded-xl border border-[#1e2633] bg-[#0d1117] p-5 space-y-4 font-mono">
          <div className="flex items-center justify-between border-b border-[#1b2331] pb-3">
            <h2 className="text-xs font-bold uppercase tracking-wider text-slate-200 flex items-center gap-2">
              <User className="h-4 w-4 text-emerald-400" />
              <span>Authenticated Operator Profile</span>
            </h2>
            <span className="rounded border border-emerald-500/30 bg-emerald-500/10 px-2 py-0.5 text-[10px] font-bold uppercase text-emerald-300">
              {user?.system_role || 'UNKNOWN'}
            </span>
          </div>

          <div className="grid grid-cols-1 sm:grid-cols-2 gap-3 text-xs">
            <div className="rounded-lg border border-[#1b2331] bg-[#090d14] p-3">
              <span className="text-[10px] text-slate-500">FULL NAME</span>
              <p className="mt-1 font-semibold text-slate-100">{user?.full_name || '—'}</p>
            </div>
            <div className="rounded-lg border border-[#1b2331] bg-[#090d14] p-3">
              <span className="text-[10px] text-slate-500">EMAIL ADDRESS</span>
              <p className="mt-1 font-semibold text-slate-100 truncate">{user?.email || '—'}</p>
            </div>
            <div className="rounded-lg border border-[#1b2331] bg-[#090d14] p-3">
              <span className="text-[10px] text-slate-500">ACCOUNT STATUS</span>
              <p className="mt-1 font-semibold text-emerald-300">
                {user?.is_active ? 'Active' : 'Disabled'}
              </p>
            </div>
            <div className="rounded-lg border border-[#1b2331] bg-[#090d14] p-3">
              <span className="text-[10px] text-slate-500">LAST AUTHENTICATION</span>
              <p className="mt-1 text-slate-300">
                {user?.last_login_at
                  ? new Date(user.last_login_at).toLocaleString()
                  : 'Current Session'}
              </p>
            </div>
          </div>

          {/* Authorized Locations */}
          <div className="pt-2 space-y-2">
            <div className="text-[11px] font-semibold uppercase text-slate-400 flex items-center gap-1.5">
              <Building2 className="h-3.5 w-3.5 text-cyan-400" />
              <span>
                Authorized Facility Scope (
                {user?.system_role === 'super_admin'
                  ? 'Global All Locations'
                  : `${sysInfo?.authorized_locations.length ?? 0} Assigned`}
                )
              </span>
            </div>
            {isLoadingSysInfo ? (
              <p className="text-[11px] text-slate-500">Loading facility scope...</p>
            ) : sysInfo && sysInfo.authorized_locations.length > 0 ? (
              <div className="flex flex-wrap gap-2">
                {sysInfo.authorized_locations.map((loc) => (
                  <span
                    key={loc.id}
                    className="rounded border border-[#243044] bg-[#111722] px-2.5 py-1 text-[11px] text-slate-200"
                  >
                    {loc.name} <span className="text-slate-500">({loc.timezone})</span>
                  </span>
                ))}
              </div>
            ) : (
              <p className="text-[11px] text-slate-500">No facility locations registered yet.</p>
            )}
          </div>
        </div>

        {/* Password Rotation */}
        <div className="rounded-xl border border-[#1e2633] bg-[#0d1117] p-5 space-y-4 font-mono">
          <div className="flex items-center justify-between border-b border-[#1b2331] pb-3">
            <h2 className="text-xs font-bold uppercase tracking-wider text-slate-200 flex items-center gap-2">
              <KeyRound className="h-4 w-4 text-cyan-400" />
              <span>Rotate Account Password</span>
            </h2>
            <span className="text-[10px] text-slate-500">ARGON2ID HASHING</span>
          </div>

          <form onSubmit={handlePasswordSubmit} className="space-y-3 text-xs">
            <div>
              <label className="block text-[10px] uppercase text-slate-400 mb-1">
                Current Password
              </label>
              <input
                type="password"
                required
                value={currentPassword}
                onChange={(e) => setCurrentPassword(e.target.value)}
                className="w-full rounded-md border border-[#243044] bg-[#111722] px-3 py-2 text-slate-100 focus:border-cyan-500 focus:outline-none"
              />
            </div>

            <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
              <div>
                <label className="block text-[10px] uppercase text-slate-400 mb-1">
                  New Password (Min 8 Chars)
                </label>
                <input
                  type="password"
                  required
                  minLength={8}
                  value={newPassword}
                  onChange={(e) => setNewPassword(e.target.value)}
                  className="w-full rounded-md border border-[#243044] bg-[#111722] px-3 py-2 text-slate-100 focus:border-cyan-500 focus:outline-none"
                />
              </div>
              <div>
                <label className="block text-[10px] uppercase text-slate-400 mb-1">
                  Confirm New Password
                </label>
                <input
                  type="password"
                  required
                  minLength={8}
                  value={confirmPassword}
                  onChange={(e) => setConfirmPassword(e.target.value)}
                  className="w-full rounded-md border border-[#243044] bg-[#111722] px-3 py-2 text-slate-100 focus:border-cyan-500 focus:outline-none"
                />
              </div>
            </div>

            <div className="flex justify-end pt-2">
              <button
                type="submit"
                disabled={isUpdatingPassword}
                className="rounded-md bg-cyan-600 px-4 py-2 text-xs font-semibold text-white hover:bg-cyan-500 disabled:opacity-50 transition-colors"
              >
                {isUpdatingPassword ? 'Updating...' : 'Update Password'}
              </button>
            </div>
          </form>
        </div>

        {/* Edge Local Webcam Consent & Policy */}
        <div className="rounded-xl border border-[#1e2633] bg-[#0d1117] p-5 space-y-4 font-mono">
          <div className="flex items-center justify-between border-b border-[#1b2331] pb-3">
            <h2 className="text-xs font-bold uppercase tracking-wider text-slate-200 flex items-center gap-2">
              <Webcam className="h-4 w-4 text-emerald-400" />
              <span>Local Edge Webcam Privacy Policy</span>
            </h2>
            {webcamPrefs && (
              <span
                className={cn(
                  'rounded border px-2 py-0.5 text-[10px]',
                  webcamPrefs.edge_online
                    ? 'border-emerald-500/30 bg-emerald-500/10 text-emerald-300'
                    : 'border-amber-500/30 bg-amber-500/10 text-amber-300'
                )}
              >
                {webcamPrefs.edge_online ? 'EDGE SYNCED' : 'LOCAL FALLBACK'}
              </span>
            )}
          </div>

          {isLoadingWebcam ? (
            <p className="text-xs text-slate-500">Loading webcam preferences...</p>
          ) : (
            <div className="space-y-3 text-xs">
              <div className="flex items-center justify-between rounded-lg border border-[#1b2331] bg-[#090d14] p-3">
                <div>
                  <p className="font-semibold text-slate-200">Hardware Webcam Capture Consent</p>
                  <p className="text-[11px] text-slate-400">
                    Required before Edge service opens any local DirectShow/V4L2 webcam device.
                  </p>
                </div>
                <label className="relative inline-flex items-center cursor-pointer">
                  <input
                    type="checkbox"
                    disabled={!canManageEdge || isUpdatingWebcam}
                    checked={Boolean(webcamPrefs?.consent_granted)}
                    onChange={(e) => void handleToggleWebcam('consent_granted', e.target.checked)}
                    className="sr-only peer"
                  />
                  <div className="w-10 h-5 bg-slate-700 rounded-full peer peer-checked:after:translate-x-full after:content-[''] after:absolute after:top-[2px] after:start-[2px] after:bg-white after:rounded-full after:h-4 after:w-4 after:transition-all peer-checked:bg-emerald-600 peer-disabled:opacity-50" />
                </label>
              </div>

              <div className="flex items-center justify-between rounded-lg border border-[#1b2331] bg-[#090d14] p-3">
                <div>
                  <p className="font-semibold text-slate-200">Auto-Start Webcam on Edge Boot</p>
                  <p className="text-[11px] text-slate-400">
                    Automatically resume registered local webcam streams when consent is granted.
                  </p>
                </div>
                <label className="relative inline-flex items-center cursor-pointer">
                  <input
                    type="checkbox"
                    disabled={
                      !canManageEdge || isUpdatingWebcam || !webcamPrefs?.consent_granted
                    }
                    checked={Boolean(webcamPrefs?.auto_start_enabled)}
                    onChange={(e) =>
                      void handleToggleWebcam('auto_start_enabled', e.target.checked)
                    }
                    className="sr-only peer"
                  />
                  <div className="w-10 h-5 bg-slate-700 rounded-full peer peer-checked:after:translate-x-full after:content-[''] after:absolute after:top-[2px] after:start-[2px] after:bg-white after:rounded-full after:h-4 after:w-4 after:transition-all peer-checked:bg-cyan-600 peer-disabled:opacity-50" />
                </label>
              </div>

              {!canManageEdge && (
                <p className="text-[11px] text-amber-400 flex items-center gap-1.5">
                  <Shield className="h-3.5 w-3.5" />
                  Location Administrator or Super Administrator privileges required to modify policies.
                </p>
              )}
            </div>
          )}
        </div>

        {/* Sanitized Backend Runtime Configuration */}
        <div className="rounded-xl border border-[#1e2633] bg-[#0d1117] p-5 space-y-4 font-mono">
          <div className="flex items-center justify-between border-b border-[#1b2331] pb-3">
            <h2 className="text-xs font-bold uppercase tracking-wider text-slate-200 flex items-center gap-2">
              <Server className="h-4 w-4 text-cyan-400" />
              <span>Runtime &amp; Security Parameters</span>
            </h2>
            <span className="text-[10px] text-slate-500">SECRETS REDACTED</span>
          </div>

          {!sysInfo ? (
            <p className="text-xs text-slate-500">Loading runtime metadata...</p>
          ) : (
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-3 text-xs">
              <div className="rounded-lg border border-[#1b2331] bg-[#090d14] p-3">
                <span className="text-[10px] text-slate-500">SERVICE VERSION</span>
                <p className="mt-1 font-semibold text-slate-100">
                  {sysInfo.app_name} v{sysInfo.app_version} ({sysInfo.app_env})
                </p>
              </div>
              <div className="rounded-lg border border-[#1b2331] bg-[#090d14] p-3">
                <span className="text-[10px] text-slate-500">DATABASE HEALTH</span>
                <p
                  className={cn(
                    'mt-1 font-semibold',
                    sysInfo.database_healthy ? 'text-emerald-300' : 'text-rose-300'
                  )}
                >
                  {sysInfo.database_healthy ? 'PostgreSQL Operational' : 'Unavailable'}
                </p>
              </div>
              <div className="rounded-lg border border-[#1b2331] bg-[#090d14] p-3">
                <span className="text-[10px] text-slate-500">JWT SIGNING / TTL</span>
                <p className="mt-1 font-semibold text-slate-200">
                  {sysInfo.jwt_algorithm} &bull; {sysInfo.access_token_expire_minutes} min
                </p>
              </div>
              <div className="rounded-lg border border-[#1b2331] bg-[#090d14] p-3">
                <span className="text-[10px] text-slate-500">EDGE BRIDGE ENDPOINT</span>
                <p className="mt-1 font-semibold text-cyan-300">
                  {sysInfo.edge_frame_server_endpoint}
                </p>
              </div>
              <div className="rounded-lg border border-[#1b2331] bg-[#090d14] p-3">
                <span className="text-[10px] text-slate-500">MAX VIEWERS / CAMERA</span>
                <p className="mt-1 font-semibold text-slate-200">
                  {sysInfo.max_stream_viewers_per_camera} concurrent streams
                </p>
              </div>
              <div className="rounded-lg border border-[#1b2331] bg-[#090d14] p-3">
                <span className="text-[10px] text-slate-500">CORS ALLOWLIST COUNT</span>
                <p className="mt-1 font-semibold text-slate-200">
                  {sysInfo.cors_origins_count} origin(s)
                </p>
              </div>
            </div>
          )}
        </div>
      </div>
    </div>
  )
}
