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
  /** Power fraction of a preset with its own lamp level, else null. */
  lamp_power?: number | null
  /** Panel B angle of each block; null for a single panel. */
  block_angles?: number[] | null
  /** The list of angles is free: one block for each. */
  by_angle?: boolean
  /** Default number of passes, when the protocol lets the operator choose. */
  passes?: number | null
}

export interface PlanEstimate {
  run_count: number
  sweep_count: number
  estimated_s: number
}

export async function fetchPlanEstimate(
  protocolId: string,
  input: { b_angles: number[]; passes?: number; use_lamp: boolean },
): Promise<PlanEstimate> {
  const q = new URLSearchParams({ use_lamp: String(input.use_lamp) })
  for (const a of input.b_angles) q.append('b_angles', String(a))
  if (input.passes !== undefined) q.set('passes', String(input.passes))
  const r = await fetch(`/api/protocols/${encodeURIComponent(protocolId)}/estimate?${q}`)
  return (await parseJsonOrThrow(r, 'GET /api/protocols/{id}/estimate')) as PlanEstimate
}

export interface SetupItem {
  id: string
  title: string
  how: string
  expected: string | null
  pass_criteria: string
  check?: string | null
  /** Who handles it. Missing from an older server. */
  kind?: 'auto' | 'fact' | 'remind' | 'safety'
}

export interface AutoCheck {
  id: string
  title: string
  status: 'ok' | 'warn' | 'unknown'
  value: string
  /** Where the server read the value. */
  source: string
  note: string | null
  /** Question to ask before Start. The operator may still start. */
  confirm?: string
}

export interface SetupChecks {
  auto: AutoCheck[]
  operator: { id: string; kind: string; text: string }[]
  /** Facts of the last session with the same number of panels. */
  last: { fields: Record<string, string>; distance_cm: number | null } | null
}

export interface LightCheck {
  status: 'ok' | 'warn' | 'unknown'
  levels: {
    b_angle: number | null
    lamp_power: number | null
    curve_id: string | null
    peaks: number | null
    voc: number | null
    isc: number | null
    p_max: number | null
    note: string | null
  }[]
}

export interface ProtocolSessionInput {
  protocol_id: string
  operator?: string
  /** Lamp level around each sweep and run: a fraction 0 to 1 of full power, or
   * a firing angle. Omitted: the session does not use the lamp. */
  lamp?: { power: number } | { alpha_deg: number }
  /** Lamp-to-panel distance, stored on the curves of the session. */
  distance_cm?: number
  /** Panel B angle of each block, in order. */
  b_angles?: number[]
  passes?: number
  /** Less light than normal; only for a protocol that is `by_angle`. */
  dimmed?: boolean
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

export async function fetchSetupChecks(
  query: { session_id: string } | { protocol_id: string },
): Promise<SetupChecks> {
  const r = await fetch(`/api/setup-checks?${new URLSearchParams(query)}`, { cache: 'no-store' })
  return (await parseJsonOrThrow(r, 'GET /api/setup-checks')) as SetupChecks
}

/** Peaks, Voc, Isc and Pmax of the reference curves of a session. */
export async function fetchLightCheck(sessionId: string): Promise<LightCheck> {
  const r = await fetch(`/api/sessions/${encodeURIComponent(sessionId)}/light-check`, {
    cache: 'no-store',
  })
  return (await parseJsonOrThrow(r, 'GET /api/sessions/{id}/light-check')) as LightCheck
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
