// Typed client for scripts/curve_tracer_server.py's FastAPI routes. This
// is the one place the mA/A boundary is crossed: GET /api/data's points
// are milliamps (the UI's unit). Everything else (the curve library,
// /api/curves, and the run library, /api/runs) stores volts and amps -
// see CurvePoint's convention in types.ts and RunSample's in runs.ts.

import { ApiError } from '@/lib/apiError'
import type {
  SessionPatch,
  SessionRecord,
  SessionSummary,
  SessionTemplate,
  SessionTemplateSummary,
} from '@/lib/sessions'
import { parseLampPhase, parseWarmupLeft, type LampPhase, type LampRequest } from '@/lib/lamp'
import type { LiveRunState, RunDetail, RunSummary } from '@/lib/runs'
import type { CreatePanelModelInput, PanelModelRecord, PatchPanelModelInput } from '@/lib/panels'
import type { CurvePoint, CurveRecord, PanelSetup } from '@/types'

interface WireDataPoint {
  x: number // volts
  y: number // milliamps
}

interface DataResponse {
  points: WireDataPoint[]
  partial: WireDataPoint[]
  active: boolean
  link: string
  seq: number
  sweep_id?: number
  command_error: string | null
  demo_source: boolean
  incomplete?: boolean
  psu_alert?: string | null
  // Only a lamp-assisted sweep carries these; an older server sends neither.
  lamp_phase?: unknown
  lamp_warmup_left_s?: unknown
}

export interface LiveSweepState {
  points: CurvePoint[]
  partial: CurvePoint[]
  active: boolean
  link: string
  seq: number
  // What Save sends back: unlike `seq` it changes when the server restarts.
  sweepId?: number
  // Set when the last Start Measurement/Hand panel to converter click failed -
  // null otherwise.
  commandError: string | null
  // True when the curve on screen was replayed from the firmware's
  // stored curves rather than measured off a panel.
  demoSource: boolean
  // A safety abort cut the last sweep short: it cannot be saved.
  incomplete?: boolean
  // Set while a "PSU off" is not acknowledged by the board.
  psuAlert?: string | null
  lampPhase?: LampPhase | null
  lampWarmupLeftS?: number | null
}

function fromWirePoints(points: WireDataPoint[] | undefined): CurvePoint[] {
  return (points ?? []).map((p) => ({ v: p.x, i: p.y / 1000 }))
}

// FastAPI's own validation errors (a bad body on POST /api/save-curve,
// e.g. a panel missing "tilt_deg") send `detail` as a list of
// {loc, msg, type} objects, not a string. `HTTPException(detail=...)`
// elsewhere in the app still sends a plain string. Handle both, so
// `String()` doesn't flatten the array case into "[object Object]".
function formatDetail(detail: unknown): string {
  if (typeof detail === 'string') return detail
  if (Array.isArray(detail)) {
    return detail
      .map((d) => (d && typeof d === 'object' && 'msg' in d ? String((d as { msg: unknown }).msg) : String(d)))
      .join('; ')
  }
  return JSON.stringify(detail)
}

export async function parseJsonOrThrow(r: Response, what: string): Promise<unknown> {
  const payload = await r.json().catch(() => null)
  if (!r.ok) {
    const detail =
      payload && typeof payload === 'object' && 'detail' in payload
        ? formatDetail((payload as { detail: unknown }).detail)
        : `HTTP ${r.status}`
    throw new ApiError(`${what}: ${detail}`, r.status, detail)
  }
  return payload
}

export async function fetchLiveSweep(): Promise<LiveSweepState> {
  const r = await fetch('/api/data', { cache: 'no-store' })
  const payload = (await parseJsonOrThrow(r, 'GET /api/data')) as DataResponse
  return {
    points: fromWirePoints(payload.points),
    partial: fromWirePoints(payload.partial),
    active: Boolean(payload.active),
    link: payload.link ?? '--',
    seq: Number.isFinite(payload.seq) ? payload.seq : 0,
    sweepId: payload.sweep_id,
    commandError: payload.command_error ?? null,
    demoSource: Boolean(payload.demo_source),
    incomplete: Boolean(payload.incomplete),
    psuAlert: payload.psu_alert ?? null,
    lampPhase: parseLampPhase(payload.lamp_phase),
    lampWarmupLeftS: parseWarmupLeft(payload.lamp_warmup_left_s),
  }
}

// A malformed on-disk library file is reported as {id, path, error} instead
// of a full record. It is not renderable, so list calls drop it here.
type LibraryErrorEntry = { id: string; path: string; error: string }

function dropErrorEntries<T extends object>(payload: (T | LibraryErrorEntry)[]): T[] {
  return payload.filter((entry): entry is T => !('error' in entry))
}

export async function fetchCurves(): Promise<CurveRecord[]> {
  const r = await fetch('/api/curves')
  const payload = (await parseJsonOrThrow(r, 'GET /api/curves')) as (
    | CurveRecord
    | LibraryErrorEntry
  )[]
  // A malformed on-disk file reports {id, path, error} instead of a full
  // record (see curve_tracer_server.py's get_curves) - not renderable as
  // a curve, so it's dropped here rather than pushed further into the UI.
  return dropErrorEntries<CurveRecord>(payload)
}

export async function deleteCurve(id: string): Promise<void> {
  const r = await fetch(`/api/curves/${encodeURIComponent(id)}`, { method: 'DELETE' })
  await parseJsonOrThrow(r, 'DELETE /api/curves/{id}')
}

export interface BatchDeleteResult {
  deleted: string[]
  failed: { id: string; error: string }[]
}

// One request instead of N separate DELETE calls for a multi-curve
// cleanup - always resolves with which ids succeeded and which failed
// (the server returns 200 even on a partial failure), never throws for an
// individual bad id the way a single deleteCurve() call would.
export async function deleteCurvesBatch(ids: string[]): Promise<BatchDeleteResult> {
  const r = await fetch('/api/curves/delete-batch', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ ids }),
  })
  return (await parseJsonOrThrow(r, 'POST /api/curves/delete-batch')) as BatchDeleteResult
}

export async function fetchMeasurementKinds(): Promise<string[]> {
  const r = await fetch('/api/measurement-kinds')
  return (await parseJsonOrThrow(r, 'GET /api/measurement-kinds')) as string[]
}

export interface SaveCurveInput {
  label: string
  measurement: string
  panels: PanelSetup[]
  notes: string
  /** Bench session to stamp onto the saved CurveRecord; the server
   * validates it. Omitted (or null) saves an unstamped curve. */
  session_id?: string | null
  /** Lamp-to-panel distance, when measured. */
  distance_cm?: number
  /** `sweep_id` of the sweep on screen: the server refuses the save if a newer one landed. */
  sweep_id?: number
}

export async function saveCurve(input: SaveCurveInput): Promise<{ path: string; id: string }> {
  const r = await fetch('/api/save-curve', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(input),
  })
  return (await parseJsonOrThrow(r, 'POST /api/save-curve')) as { path: string; id: string }
}

/** `lamp` asks the server to light the lamp for this sweep only. Without
 * it the request has no body, exactly as before. */
export async function startSweep(lamp?: LampRequest): Promise<void> {
  const r = await fetch(
    '/api/start-sweep',
    lamp
      ? {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ lamp }),
        }
      : { method: 'POST' },
  )
  await parseJsonOrThrow(r, 'POST /api/start-sweep')
}

export async function startDemoSweep(bright: boolean): Promise<void> {
  const r = await fetch(`/api/start-demo-sweep?bright=${bright}`, { method: 'POST' })
  await parseJsonOrThrow(r, 'POST /api/start-demo-sweep')
}

export async function releaseRelay(): Promise<void> {
  const r = await fetch('/api/release-relay', { method: 'POST' })
  await parseJsonOrThrow(r, 'POST /api/release-relay')
}

export async function fetchRuns(): Promise<RunSummary[]> {
  const r = await fetch('/api/runs')
  const payload = (await parseJsonOrThrow(r, 'GET /api/runs')) as (
    | RunSummary
    | LibraryErrorEntry
  )[]
  // A malformed on-disk file reports {id, path, error} instead of a full
  // summary (see curve_tracer_server.py's get_runs - same pattern as
  // fetchCurves above), so it's dropped here rather than pushed further
  // into the UI.
  return dropErrorEntries<RunSummary>(payload)
}

// `maxSamples` caps how many samples come back - omit it to take the
// server's default (a player-sized cap), pass 0 for the full series
// (export/analysis). Either way the samples themselves are volts and
// amps, matching the run library's on-disk convention and CurveRecord's
// - GET /api/data's milliamps convention is that route's own and does not
// apply here.
export async function fetchRun(id: string, maxSamples?: number): Promise<RunDetail> {
  const query = maxSamples === undefined ? '' : `?max_samples=${maxSamples}`
  const r = await fetch(`/api/runs/${encodeURIComponent(id)}${query}`)
  return (await parseJsonOrThrow(r, 'GET /api/runs/{id}')) as RunDetail
}

export async function deleteRun(id: string): Promise<void> {
  const r = await fetch(`/api/runs/${encodeURIComponent(id)}`, { method: 'DELETE' })
  await parseJsonOrThrow(r, 'DELETE /api/runs/{id}')
}

// Same shape and reasoning as deleteCurvesBatch above.
export async function deleteRunsBatch(ids: string[]): Promise<BatchDeleteResult> {
  const r = await fetch('/api/runs/delete-batch', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ ids }),
  })
  return (await parseJsonOrThrow(r, 'POST /api/runs/delete-batch')) as BatchDeleteResult
}

// The registered algorithm labels POST /api/runs/start accepts - see
// curve_tracer_server.py's get_algorithms for why this route exists
// (drawn from harness.common.algorithm_specs(), not a hardcoded list that
// could drift from it).
export interface RunConfig {
  algorithms: string[]
  /** Seconds. A run with no duration, or a longer one, is clamped to this. */
  maxDurationS: number
  /** Seconds. What a run lasts unless the operator changes it. */
  defaultDurationS: number
  /** The duty the algorithm is seeded with. Decides which maximum a local
   * tracker hill-climbs to, so it is offered rather than fixed. */
  defaultInitialDuty: number
  /** Volts and amps. The bounds a run is held to unless narrowed. */
  defaultVMax: number
  defaultIMax: number
  /** Volts. The converter output limit - the panel-side limits cannot see
   * the SEPIC output climbing under a light or missing load. */
  defaultVOutMax: number
}

/** The algorithm roster and the bounds the server enforces. Served rather
 * than hardcoded because these are the numbers a run is actually held to -
 * a page showing different ones would be worse than showing none. */
export async function fetchRunConfig(): Promise<RunConfig> {
  const r = await fetch('/api/run-config')
  const payload = (await parseJsonOrThrow(r, 'GET /api/run-config')) as {
    algorithms: string[]
    max_duration_s: number
    default_duration_s: number
    default_initial_duty: number
    default_v_max: number
    default_i_max: number
    default_v_out_max: number
  }
  return {
    algorithms: payload.algorithms ?? [],
    maxDurationS: payload.max_duration_s,
    defaultDurationS: payload.default_duration_s,
    defaultInitialDuty: payload.default_initial_duty,
    defaultVMax: payload.default_v_max,
    defaultIMax: payload.default_i_max,
    defaultVOutMax: payload.default_v_out_max,
  }
}

// Volts and amps, like GET/POST .../runs above - unlike GET /api/data's
// milliamps (see this file's header note).
export interface StartRunInput {
  algorithm: string
  /** Omitted (or over the server's backstop) is clamped there, not
   * rejected - see curve_tracer_server.py's _MAX_RUN_DURATION_S. */
  duration_s?: number
  /** Seeds the algorithm. Rejected outside (0, 1) rather than clamped,
   * because moving it silently would change which maximum a local
   * tracker converges on. */
  initial_duty?: number
  v_max?: number
  i_max?: number
  v_out_max?: number
  curve_ref?: string | null
  /** (volts, amps) pairs for a simulated run, instead of `curve_ref` -
   * demo mode's bundled curves are not in the server's library. */
  curve_points?: [number, number][] | null
  /** The chosen demo curve's id, sent alongside `curve_points` so the
   * saved run's `curve_ref` names something findCurveForRun (lib/
   * runPlayback.ts) can look up later - without this the run player has
   * no way back to a curve that was never in the server's own library. */
  reference_label?: string | null
  label?: string
  /** Drive a SimulatedSource instead of the real board - see
   * curve_tracer_server.py's post_start_run. Omitted (or false) keeps the
   * existing hardware behavior; RunPane sets this rather than leaving it
   * to the caller, so a forgotten flag can never silently drive the
   * converter when a simulated run was intended, or vice versa. */
  simulated?: boolean
  /** Bench session to stamp onto the saved RunRecord; the server
   * validates it. */
  session_id?: string | null
  /** Light the lamp for this run only. Left out when the option is off. */
  lamp?: LampRequest
}

export interface StartRunResult {
  status: string
  algorithm: string
  label: string
  /** The duration the server actually committed to, after clamping -
   * always the number to show once a run is live, not whatever the
   * operator typed. */
  duration_s: number
}

export async function startRun(input: StartRunInput): Promise<StartRunResult> {
  const r = await fetch('/api/runs/start', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(input),
  })
  return (await parseJsonOrThrow(r, 'POST /api/runs/start')) as StartRunResult
}

export async function stopRun(): Promise<void> {
  const r = await fetch('/api/runs/stop', { method: 'POST' })
  await parseJsonOrThrow(r, 'POST /api/runs/stop')
}

// `maxSamples` caps the live window the same way fetchRun's does - see
// its own doc comment. Uncached like fetchLiveSweep: this is polled for a
// run's whole duration and must never serve a stale operating point.
export async function fetchLiveRun(maxSamples?: number): Promise<LiveRunState> {
  const query = maxSamples === undefined ? '' : `?max_samples=${maxSamples}`
  const r = await fetch(`/api/runs/live${query}`, { cache: 'no-store' })
  return (await parseJsonOrThrow(r, 'GET /api/runs/live')) as LiveRunState
}

// --- Bench sessions --------------------------------------------------------

export async function fetchSessionTemplates(): Promise<SessionTemplateSummary[]> {
  const r = await fetch('/api/session-templates')
  return (await parseJsonOrThrow(r, 'GET /api/session-templates')) as SessionTemplateSummary[]
}

export async function fetchSessionTemplate(templateId: string): Promise<SessionTemplate> {
  const r = await fetch(`/api/session-templates/${encodeURIComponent(templateId)}`)
  return (await parseJsonOrThrow(r, 'GET /api/session-templates/{id}')) as SessionTemplate
}

export async function fetchSessions(): Promise<SessionSummary[]> {
  const r = await fetch('/api/sessions')
  const payload = (await parseJsonOrThrow(r, 'GET /api/sessions')) as (
    | SessionSummary
    | LibraryErrorEntry
  )[]
  // Same "a malformed file reports {id, path, error}" pattern as
  // fetchCurves/fetchRuns above (curve_tracer_server.py's get_sessions).
  return dropErrorEntries<SessionSummary>(payload)
}

export interface CreateSessionInput {
  template_id: string
  title: string
  fields?: Record<string, string>
}

export async function createSession(input: CreateSessionInput): Promise<SessionRecord> {
  const r = await fetch('/api/sessions', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(input),
  })
  return (await parseJsonOrThrow(r, 'POST /api/sessions')) as SessionRecord
}

export async function fetchSession(id: string): Promise<SessionRecord> {
  const r = await fetch(`/api/sessions/${encodeURIComponent(id)}`)
  return (await parseJsonOrThrow(r, 'GET /api/sessions/{id}')) as SessionRecord
}

/** Middle run with the lowest and the highest one, over `n` runs. */
export interface Spread {
  median: number
  min: number
  max: number
  n: number
}

/** `median` is null if half of the runs or more never got there. */
export interface TimeSpread extends Omit<Spread, 'median'> {
  median: number | null
}

export interface DutyResult {
  duty: number
  counted: number
  reached: number
  time_s: TimeSpread | null
  outcome_text: string
}

export interface LevelResult {
  recovery_s: TimeSpread | null
  recovered: number
  counted: number
}

interface ResultRow {
  algorithm: string
  counted: number
  left_out: number
  energy_pct: Spread | null
  strongest: boolean
}

export interface StaticRow extends ResultRow {
  reached: number
  outcome_text: string
  time_s: TimeSpread | null
  kept_pct: Spread | null
  /** Empty if all runs of the method started at the same duty. */
  by_duty: DutyResult[]
  fastest: boolean
}

export interface DynamicRow extends ResultRow {
  levels: LevelResult[]
}

export interface ResultChartData {
  y_label: string
  series: { algorithm: string; points: [number, number][] }[]
  target: [number, number][]
}

interface ScenarioBase {
  title: string
  headline: string
  /** Null when the block has no reference curve. */
  reference_w: number | null
  not_measured: number
  left_out: { algorithm: string; pass_no: number | null; run: string; reason: string }[]
  warnings: string[]
  chart: ResultChartData
}

export interface StaticScenario extends ScenarioBase {
  kind: 'static'
  peaks: number | null
  algorithms: StaticRow[]
}

export interface DynamicScenario extends ScenarioBase {
  kind: 'dynamic'
  steps: { index: number; light: string; change: string }[]
  algorithms: DynamicRow[]
}

export type Scenario = StaticScenario | DynamicScenario

export interface SessionResults {
  scenarios: Scenario[]
  how_to_read: string[]
}

/** GET /api/sessions/{id}/summary - the same texts and numbers as page 1 of the PDF report. */
export async function fetchSessionResults(id: string): Promise<SessionResults> {
  const r = await fetch(`/api/sessions/${encodeURIComponent(id)}/summary`)
  return (await parseJsonOrThrow(r, 'GET /api/sessions/{id}/summary')) as SessionResults
}

export async function patchSession(id: string, patch: SessionPatch): Promise<SessionRecord> {
  const r = await fetch(`/api/sessions/${encodeURIComponent(id)}`, {
    method: 'PATCH',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(patch),
  })
  return (await parseJsonOrThrow(r, 'PATCH /api/sessions/{id}')) as SessionRecord
}

export async function deleteSession(id: string): Promise<void> {
  const r = await fetch(`/api/sessions/${encodeURIComponent(id)}`, { method: 'DELETE' })
  await parseJsonOrThrow(r, 'DELETE /api/sessions/{id}')
}

// --- Panel models ------------------------------------------------------

export async function fetchPanelModels(): Promise<PanelModelRecord[]> {
  const r = await fetch('/api/panels')
  const payload = (await parseJsonOrThrow(r, 'GET /api/panels')) as (
    | PanelModelRecord
    | LibraryErrorEntry
  )[]
  // Same "a malformed file reports {id, path, error}" pattern as
  // fetchCurves/fetchRuns/fetchSessions above.
  return dropErrorEntries<PanelModelRecord>(payload)
}

export async function createPanelModel(input: CreatePanelModelInput): Promise<PanelModelRecord> {
  const r = await fetch('/api/panels', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(input),
  })
  return (await parseJsonOrThrow(r, 'POST /api/panels')) as PanelModelRecord
}

export async function patchPanelModel(
  id: string,
  patch: PatchPanelModelInput,
): Promise<PanelModelRecord> {
  const r = await fetch(`/api/panels/${encodeURIComponent(id)}`, {
    method: 'PATCH',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(patch),
  })
  return (await parseJsonOrThrow(r, 'PATCH /api/panels/{id}')) as PanelModelRecord
}

// --- Pico Dynamic Configuration ----------------------------------------

export interface PicoConfig {
  vin_range: 'low' | 'mid' | 'full' | number
  vout_range: 'low' | 'mid' | 'full' | number
  ron_mohm: number
  max31865: boolean
  i_max_ma: number
  v_max_mv: number
  psu_enabled: boolean
  psu_open_loop: boolean
  psu_vout_target_mv: number
  psu_fixed_duty: number
}

export interface PicoConfigResponse {
  config: PicoConfig
  defaults: PicoConfig
  last_applied_at: string | null
  last_error: string | null
  last_warning?: string | null
  psu_alert?: string | null
  // Only with a request id: null while the request is still queued.
  request?: { ok: boolean; confirmed: boolean; error: string | null } | null
}

export interface SendPicoConfigInput {
  vin_range?: 'low' | 'mid' | 'full' | number
  vout_range?: 'low' | 'mid' | 'full' | number
  ron_mohm?: number
  max31865?: boolean
  i_max_ma?: number
  v_max_mv?: number
  reset_cutoff?: boolean
  psu_enabled?: boolean
  psu_open_loop?: boolean
  psu_vout_target_mv?: number
  psu_fixed_duty?: number
  // Set only after the operator confirmed the input is not the panel.
  psu_confirm?: boolean
}

export async function fetchPicoConfig(requestId?: number): Promise<PicoConfigResponse> {
  const query = requestId === undefined ? '' : `?request_id=${requestId}`
  const r = await fetch(`/api/pico-config${query}`)
  return (await parseJsonOrThrow(r, 'GET /api/pico-config')) as PicoConfigResponse
}

export async function sendPicoConfig(
  input: SendPicoConfigInput,
): Promise<{ status: string; request_id?: number }> {
  const r = await fetch('/api/pico-config', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(input),
  })
  return (await parseJsonOrThrow(r, 'POST /api/pico-config')) as {
    status: string
    request_id?: number
  }
}

export async function resetPicoCutoff(): Promise<{ status: string; request_id?: number }> {
  const r = await fetch('/api/pico-config/reset-cutoff', { method: 'POST' })
  return (await parseJsonOrThrow(r, 'POST /api/pico-config/reset-cutoff')) as {
    status: string
    request_id?: number
  }
}

// Lamp dimmer. The server owns the exposure window: a lamp-on request
// carries its own length and the server switches the lamp off at the end.
type LampState = 'off' | 'on' | 'tripped' | 'unavailable'

export interface LampStatus {
  available: boolean
  state: LampState
  power: number | null
  alpha_deg: number | null
  applied_alpha_deg: number | null
  window_left_s: number | null
  max_on_s: number
  budget_s: number | null
  tripped: boolean
  mains: boolean
  locked: boolean
  timed_out: boolean
  link_ok: boolean
  max_power: number
  error: string | null
}

const LAMP_TIMEOUT_MS = 3000

export async function fetchLamp(): Promise<LampStatus> {
  const r = await fetch('/api/dimmer', {
    cache: 'no-store',
    signal: AbortSignal.timeout(LAMP_TIMEOUT_MS),
  })
  return (await parseJsonOrThrow(r, 'GET /api/dimmer')) as LampStatus
}

export async function setLamp(
  input: { power: number; max_on_s: number },
  signal?: AbortSignal,
): Promise<LampStatus> {
  const timeout = AbortSignal.timeout(LAMP_TIMEOUT_MS)
  const r = await fetch('/api/dimmer', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(input),
    signal: signal ? AbortSignal.any([signal, timeout]) : timeout,
  })
  return (await parseJsonOrThrow(r, 'POST /api/dimmer')) as LampStatus
}

export async function lampOff(): Promise<LampStatus> {
  const r = await fetch('/api/dimmer/off', {
    method: 'POST',
    signal: AbortSignal.timeout(LAMP_TIMEOUT_MS),
  })
  return (await parseJsonOrThrow(r, 'POST /api/dimmer/off')) as LampStatus
}

