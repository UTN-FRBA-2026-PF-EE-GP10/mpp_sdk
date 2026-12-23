// Routes of the automatic measurement session (scripts/curve_tracer/routes_auto.py).
// One protocol, one session, one runner: the page creates the session, starts
// the runner and polls it.

import { parseJsonOrThrow } from '@/lib/api'
import type { SessionRecord } from '@/lib/sessions'

export interface ProtocolSummary {
  id: string
  title: string
  run_count: number
  estimated_s: number
  /** Time when the lamp is used, with the cool-down waits. Null when the lamp cannot be planned. */
  estimated_s_with_lamp?: number | null
  needs_lamp: boolean
}

export interface SetupItem {
  id: string
  title: string
  how: string
  expected: string | null
  pass_criteria: string
}

export interface ProtocolSessionInput {
  protocol_id: string
  operator?: string
  /** Lamp level around each sweep and run: a fraction 0 to 1 of full power, or
   * a firing angle. Omitted: the session does not use the lamp. */
  lamp?: { power: number } | { alpha_deg: number }
  /** Lamp-to-panel distance, stored on the curves of the session. */
  distance_cm?: number
  title?: string
}

export type ProtocolSession = SessionRecord & { setup_items: SetupItem[] }

export type AutoState =
  | 'idle'
  | 'running'
  | 'waiting_operator'
  | 'paused'
  | 'cooling'
  | 'done'
  | 'aborted'
  | 'failed'

export interface AutoCurrent {
  id: string
  kind: 'sweep' | 'run' | 'operator' | (string & {})
  label: string
  description: string
  algorithm: string | null
  block: string
  elapsed_s: number
  duration_s: number
  lamp_phase: string | null
  /** Estimate while the lamp is off and the dimmer cools. Only in state cooling. */
  cooling_s_left?: number | null
}

export interface AutoStatus {
  state: AutoState
  session_id: string | null
  item_index?: number
  item_count?: number
  current?: AutoCurrent | null
  counts?: { done: number; failed: number; skipped: number; pending: number }
  eta_s?: number
  elapsed_s?: number
  message?: string
  results?: Record<string, string>
  last_error?: string | null
}

export async function fetchProtocols(): Promise<ProtocolSummary[]> {
  const r = await fetch('/api/protocols')
  return (await parseJsonOrThrow(r, 'GET /api/protocols')) as ProtocolSummary[]
}

export async function createProtocolSession(input: ProtocolSessionInput): Promise<ProtocolSession> {
  const r = await fetch('/api/sessions/from-protocol', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(input),
  })
  return (await parseJsonOrThrow(r, 'POST /api/sessions/from-protocol')) as ProtocolSession
}

export async function fetchAutoStatus(sessionId: string): Promise<AutoStatus> {
  const r = await fetch(`/api/sessions/${encodeURIComponent(sessionId)}/auto`, { cache: 'no-store' })
  return (await parseJsonOrThrow(r, 'GET /api/sessions/{id}/auto')) as AutoStatus
}

export type AutoAction = 'start' | 'continue' | 'retry' | 'skip' | 'abort'

export async function sendAutoAction(sessionId: string, action: AutoAction): Promise<AutoStatus> {
  const r = await fetch(`/api/sessions/${encodeURIComponent(sessionId)}/auto/${action}`, {
    method: 'POST',
  })
  return (await parseJsonOrThrow(r, `POST /api/sessions/{id}/auto/${action}`)) as AutoStatus
}

/** Fetches the PDF report. A 503 detail carries the TeX install hint. */
export async function fetchSessionReport(sessionId: string): Promise<Blob> {
  const r = await fetch(`/api/sessions/${encodeURIComponent(sessionId)}/report.pdf`)
  if (!r.ok) await parseJsonOrThrow(r, 'GET /api/sessions/{id}/report.pdf')
  return await r.blob()
}

/** Fetches the scrubbed data bundle (zip). A 422 detail names the files and patterns. */
export async function fetchSessionBundle(sessionId: string): Promise<Blob> {
  const r = await fetch(`/api/sessions/${encodeURIComponent(sessionId)}/bundle.zip`)
  if (!r.ok) await parseJsonOrThrow(r, 'GET /api/sessions/{id}/bundle.zip')
  return await r.blob()
}

/** The setup checklist of a session, derived from its stored protocol. */
export async function fetchSetupItems(sessionId: string): Promise<SetupItem[]> {
  const r = await fetch(`/api/sessions/${encodeURIComponent(sessionId)}/setup-items`, {
    cache: 'no-store',
  })
  const body = (await parseJsonOrThrow(r, 'GET /api/sessions/{id}/setup-items')) as
    | SetupItem[]
    | { setup_items: SetupItem[] }
  return Array.isArray(body) ? body : body.setup_items
}

/** The session the runner is busy with (running, cooling, waiting or paused), if any. */
export interface RunningSession {
  session_id: string | null
  state: AutoState | null
}

export async function fetchAutoCurrent(): Promise<RunningSession> {
  const r = await fetch('/api/auto/current', { cache: 'no-store' })
  return (await parseJsonOrThrow(r, 'GET /api/auto/current')) as RunningSession
}
