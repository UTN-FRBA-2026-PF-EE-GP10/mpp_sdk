// What the live view of the Measure page draws. Pure functions: the hook
// (hooks/useLiveView.ts) polls, the panel (components/LivePanel.tsx) draws.

import type { AutoStatus } from '@/lib/autoApi'
import { currentLine, usableText } from '@/lib/measurement'
import type { LiveRunState, RunSample } from '@/lib/runs'
import type { CurvePoint } from '@/types'

export interface SweepSnapshot {
  active: boolean
  partial: CurvePoint[]
  points: CurvePoint[]
  /** A sweep that stopped early: not a full curve. */
  incomplete: boolean
  /** A demo curve, not the panel on the bench. */
  demo: boolean
}

export interface Background {
  points: CurvePoint[]
  /** `run`: the reference curve of the run. `last-sweep`: only the newest sweep. */
  source: 'run' | 'last-sweep'
}

export type LiveKind = 'sweep' | 'run'

export type LiveView =
  | { kind: 'empty'; live: false }
  | { kind: 'sweep'; live: boolean }
  | { kind: 'run'; live: boolean; run: LiveRunState; background: Background | null }

export function selectBackground(run: LiveRunState, sweep: SweepSnapshot): Background | null {
  if (run.reference_points?.length) return { points: run.reference_points, source: 'run' }
  if (sweep.points.length > 0 && !sweep.incomplete && !sweep.demo) {
    return { points: sweep.points, source: 'last-sweep' }
  }
  return null
}

/** `last` is what this page saw active most recently. A page that just opened
 * saw nothing, and the server does not say which result is newer. */
export function selectView(
  sweep: SweepSnapshot,
  run: LiveRunState | null,
  last: LiveKind | null,
): LiveView {
  const showRun = (r: LiveRunState, live: boolean): LiveView => ({
    kind: 'run',
    live,
    run: r,
    background: selectBackground(r, sweep),
  })
  if (run?.status === 'running') return showRun(run, true)
  if (sweep.active) return { kind: 'sweep', live: true }
  const hasSweep = sweep.points.length > 0 || sweep.partial.length > 0
  if (last === 'sweep' && hasSweep) return { kind: 'sweep', live: false }
  if (run?.status === 'done' && run.samples.length > 0) return showRun(run, false)
  return hasSweep ? { kind: 'sweep', live: false } : { kind: 'empty', live: false }
}

export function lastSample(run: LiveRunState): RunSample | null {
  return run.samples.at(-1) ?? null
}

export interface PlanStep {
  id: string
  kind: string
  name?: string | null
  text?: string | null
  algorithm?: string | null
}

export interface StepInfo {
  now: string
  position: string | null
  next: string | null
}

function stepName(step: PlanStep): string {
  if (step.kind === 'sweep') return 'panel curve'
  if (step.kind === 'operator') return usableText(step.text) ?? usableText(step.name) ?? 'your step'
  return usableText(step.algorithm) ?? usableText(step.name) ?? 'algorithm run'
}

const BUSY = ['running', 'cooling', 'waiting_operator', 'paused']

/** What the automatic session does now and what comes next, or null when none runs. */
export function stepInfo(status: AutoStatus | null, plan: PlanStep[]): StepInfo | null {
  if (!status || !BUSY.includes(status.state)) return null
  const { item_index: index, item_count: count, results } = status
  const next =
    index === undefined
      ? undefined
      : plan.slice(index + 1).find((p) => !['done', 'skipped'].includes(results?.[p.id] ?? ''))
  const runs = plan.filter((p) => p.kind === 'run')
  const measured = runs.filter((p) => ['done', 'skipped'].includes(results?.[p.id] ?? '')).length
  return {
    // The page already shows the operator's instruction in full.
    now: status.state === 'waiting_operator' ? 'Waiting for you' : currentLine(status),
    // The same count as the card above.
    position: runs.length
      ? `${measured} of ${runs.length} measurements`
      : index !== undefined && count
        ? `Step ${Math.min(index + 1, count)} of ${count}`
        : null,
    next: next ? stepName(next) : null,
  }
}
