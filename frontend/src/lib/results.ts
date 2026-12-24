// The one list of the Results page: sessions, runs and curves together,
// grouped by the day on the operator's own clock. No React here.

import { recordName } from '@/lib/recordName'
import { findCurveForRun } from '@/lib/runPlayback'
import type { RunSummary } from '@/lib/runs'
import { progressLabel, type SessionSummary } from '@/lib/sessions'
import { getMeasurementKindInfo, type CurveRecord } from '@/types'

export type ResultType = 'all' | 'session' | 'run' | 'curve'

export interface ResultFilters {
  /** 'all' or a day, YYYY-MM-DD. */
  date: string
  type: ResultType
  /** 'all' or an algorithm name. Only runs have one. */
  algorithm: string
  text: string
}

export const NO_FILTERS: ResultFilters = { date: 'all', type: 'all', algorithm: 'all', text: '' }

export type ResultItem = { key: string; time: string; day: string; name: string; facts: string[] } & (
  | { type: 'session'; session: SessionSummary }
  | { type: 'run'; run: RunSummary }
  | { type: 'curve'; curve: CurveRecord }
)

export function localDay(iso: string): string {
  const d = new Date(iso)
  if (Number.isNaN(d.getTime())) return iso.slice(0, 10)
  const two = (n: number) => String(n).padStart(2, '0')
  return `${d.getFullYear()}-${two(d.getMonth() + 1)}-${two(d.getDate())}`
}

/** The measured power at the end of a run and its share of the curve peak (the
 * report's steady-state efficiency). No share for a run that stopped early. */
export function runNumbers(run: RunSummary, curve: CurveRecord | null): string[] {
  const peak = curve && curve.p_mpp > 0 ? curve.p_mpp : null
  if (run.power_w == null) return peak ? [`Curve peak ${peak.toFixed(2)} W`] : []
  const power = `${run.power_w.toFixed(2)} W at the end`
  if (!peak || run.aborted) return [power]
  return [power, `${((100 * run.power_w) / peak).toFixed(1)} % of curve peak`]
}

export function buildResults(
  sessions: SessionSummary[],
  runs: RunSummary[],
  curves: CurveRecord[],
): ResultItem[] {
  const base = (key: string, time: string) => ({ key, time, day: localDay(time) })
  const items: ResultItem[] = [
    ...sessions.map((session): ResultItem => ({
      ...base(`session-${session.id}`, session.created_at),
      type: 'session',
      session,
      name: session.title || 'Untitled session',
      facts: [progressLabel(session)].concat(
        session.n_failed > 0 ? [`${session.n_failed} failed`] : [],
      ),
    })),
    ...runs.map((run): ResultItem => {
      const curve = findCurveForRun(curves, run.curve_ref)
      const name = recordName(run, 'Untitled run')
      return {
        ...base(`run-${run.id}`, run.captured_at),
        type: 'run',
        run,
        name,
        facts: [
          ...(name === run.algorithm ? [] : [run.algorithm]),
          ...runNumbers(run, curve),
          `${run.duration_s.toFixed(1)} s`,
        ],
      }
    }),
    ...curves.map((curve): ResultItem => ({
      ...base(`curve-${curve.id}`, curve.captured_at),
      type: 'curve',
      curve,
      name: recordName(curve, 'Untitled curve'),
      facts: [getMeasurementKindInfo(curve.measurement).title, `Peak ${curve.p_mpp.toFixed(2)} W`],
    })),
  ]
  return items.sort((a, b) => b.time.localeCompare(a.time))
}

export function filterResults(items: ResultItem[], f: ResultFilters): ResultItem[] {
  const text = f.text.trim().toLowerCase()
  const byAlgorithm = f.algorithm !== 'all' && (f.type === 'all' || f.type === 'run')
  return items.filter(
    (i) =>
      (f.date === 'all' || i.day === f.date) &&
      (f.type === 'all' || i.type === f.type) &&
      (!byAlgorithm || (i.type === 'run' && i.run.algorithm === f.algorithm)) &&
      (!text || [i.name, ...i.facts].some((s) => s.toLowerCase().includes(text))),
  )
}
