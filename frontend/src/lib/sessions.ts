// Shapes for bench sessions, mirroring mpp_sdk/sessions/record.py and
// mpp_sdk/sessions/templates.py, and the GET/POST/PATCH /api/session* routes
// in scripts/curve_tracer_server.py. Same split as lib/runs.ts: wire types
// and pure helpers live here, api.ts is the one place that crosses the wire.

type StepKind = 'check' | 'number' | 'text' | 'curve' | 'run'

export const STEP_STATUSES = ['todo', 'done', 'failed', 'skipped'] as const
export type StepStatus = (typeof STEP_STATUSES)[number]

export interface SessionStep {
  id: string
  section: string
  title: string
  instructions: string
  kind: StepKind | (string & {})
  status: StepStatus | (string & {})
  value: number | string | null
  unit: string | null
  notes: string
  curve_ids: string[]
  run_ids: string[]
  /** How many curves/runs this step asks for - only curve/run steps may
   * be above 1. Set by the template; PATCH cannot change it (see
   * mpp_sdk/sessions/record.py's SessionStep docstring). */
  repeats: number
}

export interface OpenQuestion {
  id: string
  text: string
  answer: string
}

export interface SessionRecord {
  id: string
  title: string
  template_id: string
  template_version: number
  setup: string
  created_at: string
  updated_at: string
  fields: Record<string, string>
  steps: SessionStep[]
  open_questions: OpenQuestion[]
  /** Present on an automatic session: its plan and the result of each item. */
  plan?: { items?: { id: string; kind?: string }[] } | null
  results?: Record<string, { status?: string }>
}

/** GET /api/sessions's entry shape - summary only, no steps. */
export interface SessionSummary {
  id: string
  title: string
  template_id: string
  setup: string
  created_at: string
  updated_at: string
  n_steps: number
  n_done: number
  n_failed: number
  /** Only for an automatic session with at least one finished step. */
  auto?: {
    runs_done?: number
    runs_total?: number
    done: number
    total: number
    complete: boolean
  }
}

/** GET /api/session-templates's entry shape. */
export interface SessionTemplateSummary {
  template_id: string
  version: number
  title: string
  setup: string
  n_steps: number
}

interface TemplateFieldDef {
  key: string
  label: string
  hint: string
  default: string
}

interface TemplateStep {
  id: string
  section: string
  title: string
  instructions: string
  kind: StepKind | (string & {})
  unit: string | null
  repeats: number
}

interface TemplateQuestion {
  id: string
  text: string
}

/** GET /api/session-templates/{id}'s shape - a session without values. */
export interface SessionTemplate {
  template_id: string
  version: number
  title: string
  setup: string
  field_defs: TemplateFieldDef[]
  steps: TemplateStep[]
  open_questions: TemplateQuestion[]
}

// --- PATCH payload shapes - exactly PATCH /api/sessions/{id}'s body ------

export interface SessionStepPatch {
  id: string
  status?: string
  value?: number | string
  notes?: string
}

interface OpenQuestionPatch {
  id: string
  answer: string
}

export interface SessionPatch {
  title?: string
  fields?: Record<string, string>
  steps?: SessionStepPatch[]
  open_questions?: OpenQuestionPatch[]
}

/** Combines two patches into one, later fields winning - used to batch
 * edits that land inside the same debounce window (see
 * hooks/useDebouncedPatch.ts) into a single PATCH request instead of
 * racing several. `fields` merges key by key; `steps`/`open_questions`
 * merge by `id`, so an edit to one step's notes and another step's status
 * in the same window both survive in the combined request. */
export function mergeSessionPatch(a: SessionPatch, b: SessionPatch): SessionPatch {
  const merged: SessionPatch = { ...a }
  if (b.title !== undefined) merged.title = b.title
  if (b.fields) merged.fields = { ...(a.fields ?? {}), ...b.fields }
  if (b.steps) {
    const byId = new Map((a.steps ?? []).map((s) => [s.id, s]))
    for (const s of b.steps) {
      const existing = byId.get(s.id) ?? { id: s.id }
      byId.set(s.id, { ...existing, ...s })
    }
    merged.steps = Array.from(byId.values())
  }
  if (b.open_questions) {
    const byId = new Map((a.open_questions ?? []).map((q) => [q.id, q]))
    for (const q of b.open_questions) byId.set(q.id, q)
    merged.open_questions = Array.from(byId.values())
  }
  return merged
}

export function isEmptyPatch(patch: SessionPatch): boolean {
  return (
    patch.title === undefined &&
    !patch.fields &&
    !patch.steps &&
    !patch.open_questions
  )
}

export interface SessionSection {
  section: string
  steps: SessionStep[]
}

/**
 * Groups steps by their `section`, preserving each section's and each
 * step's first-seen order - the order `mpp_sdk.sessions.library.create`
 * wrote them in (template order), not alphabetical. A PATCH never
 * reorders or adds/removes steps, so this is safe to recompute on every
 * render rather than cached.
 */
export function groupStepsBySection(steps: SessionStep[]): SessionSection[] {
  const order: string[] = []
  const bySection = new Map<string, SessionStep[]>()
  for (const step of steps) {
    if (!bySection.has(step.section)) {
      bySection.set(step.section, [])
      order.push(step.section)
    }
    bySection.get(step.section)?.push(step)
  }
  return order.map((section) => ({ section, steps: bySection.get(section) ?? [] }))
}

/** "3 of 9 measurements done" - shared by Results and the session header. */
export function progressLabel(
  session: Pick<SessionSummary, 'n_done' | 'n_steps' | 'auto'>,
): string {
  // An automatic session does not tick the checklist: count its measurements,
  // as the Measure page does.
  const auto = session.auto
  if (auto?.runs_total) return `${auto.runs_done} of ${auto.runs_total} measurements done`
  if (auto) return `${auto.done} of ${auto.total} steps done`
  return `${session.n_done} of ${session.n_steps} steps done`
}

/** A template/field key like "light_source" read as "Light source" - used
 * as a fallback label for the setup-fields table, which otherwise has no
 * access to the template's own field labels (see SessionView's doc comment
 * on why it never fetches the template). */
export function humanizeKey(key: string): string {
  const spaced = key.replace(/[_-]+/g, ' ').trim()
  return spaced.charAt(0).toUpperCase() + spaced.slice(1)
}
