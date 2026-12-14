import React, { useEffect, useState } from 'react'
import type { DetectionEvent } from '@/types/api'

interface DetectionOverlayProps {
  events: DetectionEvent[]
  visible?: boolean
}

export const DetectionOverlay: React.FC<DetectionOverlayProps> = ({
  events,
  visible = true,
}) => {
  const [nowMs, setNowMs] = useState<number>(() => Date.now())

  useEffect(() => {
    const timer = setInterval(() => setNowMs(Date.now()), 1000)
    return () => clearInterval(timer)
  }, [])

  if (!visible) return null

  // Extract events that contain valid bounding boxes
  const eventsWithBbox = events.filter((e) => {
    const bbox = e.metadata_json?.bbox
    return Array.isArray(bbox) && bbox.length === 4
  })

  // Keep only non-stale detections (<= 8s old), isolated to the newest processed frame_seq
  // and deduplicated to at most one bounding box per tracker_id.
  const freshEvents = eventsWithBbox.filter((e) => {
    const rawTs = e.occurred_at || e.created_at
    const ts = rawTs ? new Date(rawTs).getTime() : 0
    return Number.isFinite(ts) && ts > 0 && nowMs - ts <= 8000
  })

  let frameFilteredEvents = freshEvents
  const maxFrameSeq = freshEvents.reduce((maxSeq, e) => {
    const seq = Number(e.metadata_json?.frame_seq)
    return Number.isFinite(seq) && seq > maxSeq ? seq : maxSeq
  }, -1)

  if (maxFrameSeq > 0) {
    frameFilteredEvents = freshEvents.filter(
      (e) => Number(e.metadata_json?.frame_seq) === maxFrameSeq
    )
  } else {
    const latestTimestampMs = freshEvents.reduce((maxTs, e) => {
      const rawTs = e.occurred_at || e.created_at
      const ts = rawTs ? new Date(rawTs).getTime() : 0
      return Number.isFinite(ts) && ts > maxTs ? ts : maxTs
    }, 0)
    frameFilteredEvents = freshEvents.filter((e) => {
      const rawTs = e.occurred_at || e.created_at
      const ts = rawTs ? new Date(rawTs).getTime() : 0
      return Number.isFinite(ts) && latestTimestampMs - ts <= 500
    })
  }

  // Enforce strictly one box per tracked person ID
  const seenTrackerKeys = new Set<string>()
  const activeEvents = frameFilteredEvents.filter((e) => {
    const tid = e.tracker_id
    if (!tid) return true
    if (seenTrackerKeys.has(tid)) return false
    seenTrackerKeys.add(tid)
    return true
  })

  // If no fresh bounding boxes, render no stale/fabricated boxes
  if (activeEvents.length === 0) {
    return (
      <div className="absolute top-2 right-2 pointer-events-none z-10">
        <span className="inline-flex items-center gap-1.5 px-2 py-0.5 rounded text-[10px] font-medium bg-slate-900/80 text-slate-400 border border-slate-700/60 backdrop-blur-sm">
          <span className="w-1.5 h-1.5 rounded-full bg-slate-500" />
          No live bboxes
        </span>
      </div>
    )
  }

  // Match SVG coordinate space aspect ratio to the actual frame dimensions so preserveAspectRatio="xMidYMid meet"
  // aligns identically with <img className="object-contain" />
  const refMeta = activeEvents[0]?.metadata_json
  const refFrameW = Number(refMeta?.frame_width) > 0 ? Number(refMeta?.frame_width) : 1920
  const refFrameH = Number(refMeta?.frame_height) > 0 ? Number(refMeta?.frame_height) : 1080
  const viewW = 1000
  const viewH = Math.round(((1000 * refFrameH) / refFrameW) * 10) / 10

  return (
    <svg
      className="absolute inset-0 w-full h-full pointer-events-none select-none z-20"
      viewBox={`0 0 ${viewW} ${viewH}`}
      preserveAspectRatio="xMidYMid meet"
    >
      <defs>
        <filter id="box-glow-person" x="-20%" y="-20%" width="140%" height="140%">
          <feDropShadow dx="0" dy="0" stdDeviation="3" floodColor="#38bdf8" floodOpacity="0.7" />
        </filter>
        <filter id="box-glow-employee" x="-20%" y="-20%" width="140%" height="140%">
          <feDropShadow dx="0" dy="0" stdDeviation="4" floodColor="#10b981" floodOpacity="0.8" />
        </filter>
        <filter id="box-glow-alert" x="-20%" y="-20%" width="140%" height="140%">
          <feDropShadow dx="0" dy="0" stdDeviation="4" floodColor="#f43f5e" floodOpacity="0.8" />
        </filter>
      </defs>

      {activeEvents.map((event) => {
        const bbox = event.metadata_json!.bbox as [number, number, number, number]
        let [x1, y1, x2, y2] = bbox

        // Map coordinates into SVG viewW x viewH using source frame dimensions when available
        if (x1 <= 1.0 && x2 <= 1.0 && y1 <= 1.0 && y2 <= 1.0) {
          x1 = x1 * viewW
          y1 = y1 * viewH
          x2 = x2 * viewW
          y2 = y2 * viewH
        } else {
          const evtFrameW =
            Number(event.metadata_json?.frame_width) > 0
              ? Number(event.metadata_json?.frame_width)
              : refFrameW
          const evtFrameH =
            Number(event.metadata_json?.frame_height) > 0
              ? Number(event.metadata_json?.frame_height)
              : refFrameH
          const scaleX = viewW / evtFrameW
          const scaleY = viewH / evtFrameH
          x1 = x1 * scaleX
          y1 = y1 * scaleY
          x2 = x2 * scaleX
          y2 = y2 * scaleY
        }

        const width = Math.max(20, x2 - x1)
        const height = Math.max(20, y2 - y1)

        // Determine badge styling distinguishing face recognition, probabilistic ReID, and person detection
        const identityStatus = event.metadata_json?.identity_status as string | undefined
        const employeeName = event.metadata_json?.employee_name as string | undefined
        const isReID = identityStatus === 'reid_matched'
        const isRecognized = event.event_type === 'employee_recognized' || !!event.employee_id
        const isIntrusion = event.event_type === 'after_hours_intrusion'

        let strokeColor = '#38bdf8' // Sky default for Person Detected (No Face)
        let filter = 'url(#box-glow-person)'
        let label = 'Person (No Face)'

        if (isReID && isRecognized) {
          strokeColor = '#f59e0b' // Amber for probabilistic ReID association
          filter = 'url(#box-glow-employee)'
          const baseName = employeeName || (event.employee_id ? `Employee #${event.employee_id}` : 'Employee')
          label = `${baseName} [ReID]`
        } else if (isRecognized) {
          strokeColor = '#10b981' // Emerald for biometric face or retained verified track
          filter = 'url(#box-glow-employee)'
          const baseName = employeeName || (event.employee_id ? `Employee #${event.employee_id}` : 'Employee')
          label = identityStatus === 'track_face_retained' ? `${baseName} [Track]` : baseName
        } else if (isIntrusion) {
          strokeColor = '#f43f5e' // Rose
          filter = 'url(#box-glow-alert)'
          label = 'Security Alert'
        } else if (identityStatus === 'face_unrecognized' || identityStatus === 'reid_ambiguous' || event.metadata_json?.face_detected) {
          label = 'Unknown Person'
        }

        const confidenceText = event.confidence
          ? `${Math.round(event.confidence * 100)}%`
          : event.metadata_json?.detector_conf
          ? `${Math.round(event.metadata_json.detector_conf * 100)}%`
          : null

        const trackerText = event.tracker_id
          ? `#${event.tracker_id.replace(/^cam\d+_/, '')}`
          : null
        const headerText = `${label}${confidenceText ? ` (${confidenceText})` : ''}`
        const headerY = Math.max(2, y1 - 18)
        const trackerY = Math.min(viewH - 16, y2 + 4)

        return (
          <g key={event.id} className="transition-all duration-200">
            {/* Detection Bounding Box */}
            <rect
              x={x1}
              y={y1}
              width={width}
              height={height}
              fill="rgba(56, 189, 248, 0.08)"
              stroke={strokeColor}
              strokeWidth="2"
              rx="4"
              filter={filter}
            />

            {/* Corner Bracket Accents */}
            <line x1={x1} y1={y1} x2={x1 + 10} y2={y1} stroke="#ffffff" strokeWidth="2.5" />
            <line x1={x1} y1={y1} x2={x1} y2={y1 + 10} stroke="#ffffff" strokeWidth="2.5" />
            <line x1={x2} y1={y1} x2={x2 - 10} y2={y1} stroke="#ffffff" strokeWidth="2.5" />
            <line x1={x2} y1={y1} x2={x2} y2={y1 + 10} stroke="#ffffff" strokeWidth="2.5" />
            <line x1={x1} y1={y2} x2={x1 + 10} y2={y2} stroke="#ffffff" strokeWidth="2.5" />
            <line x1={x1} y1={y2} x2={x1} y2={y2 - 10} stroke="#ffffff" strokeWidth="2.5" />
            <line x1={x2} y1={y2} x2={x2 - 10} y2={y2} stroke="#ffffff" strokeWidth="2.5" />
            <line x1={x2} y1={y2} x2={x2} y2={y2 - 10} stroke="#ffffff" strokeWidth="2.5" />

            {/* Telemetry Header Pill */}
            <g transform={`translate(${x1}, ${headerY})`}>
              <rect
                x="0"
                y="0"
                width={Math.min(240, Math.max(110, headerText.length * 6.5 + 14))}
                height="16"
                rx="3"
                fill="rgba(15, 23, 42, 0.9)"
                stroke={strokeColor}
                strokeWidth="1"
              />
              <text
                x="6"
                y="11.5"
                fill="#ffffff"
                fontSize="9"
                fontWeight="bold"
                fontFamily="sans-serif"
              >
                {headerText}
              </text>
            </g>

            {/* Tracking ID Bottom Pill */}
            {trackerText && (
              <g transform={`translate(${x1}, ${trackerY})`}>
                <rect
                  x="0"
                  y="0"
                  width={Math.max(55, trackerText.length * 6 + 12)}
                  height="14"
                  rx="3"
                  fill="rgba(15, 23, 42, 0.85)"
                  stroke={strokeColor}
                  strokeWidth="0.8"
                />
                <text
                  x="6"
                  y="10"
                  fill="#94a3b8"
                  fontSize="8"
                  fontWeight="600"
                  fontFamily="sans-serif"
                >
                  {trackerText}
                </text>
              </g>
            )}
          </g>
        )
      })}
    </svg>
  )
}
