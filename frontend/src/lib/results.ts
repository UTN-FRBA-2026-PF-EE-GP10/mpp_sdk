// The one list of the Results page: sessions, runs and curves together,
// grouped by the day on the operator's own clock. No React here.

import { positionLabel, type Position } from '@/lib/positions'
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

export const ABOVE_PEAK_NOTE =
  'Above 100 %: the reference curve has few points and can miss the true peak.'

export function abovePeak(run: RunSummary, curve: CurveRecord | null): boolean {
  return !run.aborted && !!curve && curve.p_mpp > 0 && (run.power_w ?? 0) > curve.p_mpp
}

export interface AlgorithmDay {
  algorithm: string
  runs: number
  stopped: number
  /** Power at the end of the full runs, W. Null if no full run has one. */
  power: { median: number; min: number; max: number } | null
  /** Median length of the full runs, s. */
  seconds: number | null
}

/** Runs against one reference curve saw the same light. Never rank across two. */
export interface LightGroup {
  /** The light changes during the runs: no ranking. */
  changing: boolean
  curve: CurveRecord | null
  ref: string | null
  algorithms: AlgorithmDay[]
}

function median(values: number[]): number {
  const s = [...values].sort((a, b) => a - b)
  const mid = Math.floor(s.length / 2)
  return s.length % 2 ? s[mid] : (s[mid - 1] + s[mid]) / 2
}

/** A dynamic, recall or new-levels run: the block name is part of its label. */
const CHANGING_LIGHT = /-(dyn\d*|rec\d+|new\d+)(-|$)/

export function compareRuns(runs: RunSummary[], curves: CurveRecord[]): LightGroup[] {
  const byRef = new Map<string, RunSummary[]>()
  const oldestFirst = [...runs].sort((a, b) => a.captured_at.localeCompare(b.captured_at))
  for (const run of oldestFirst) {
    const key = JSON.stringify([CHANGING_LIGHT.test(run.label), run.curve_ref])
    byRef.set(key, [...(byRef.get(key) ?? []), run])
  }
  const groups = [...byRef.values()].map((group) => {
    const ref = group[0].curve_ref
    // The power at the end depends on the light at that moment, not on the method.
    const changing = CHANGING_LIGHT.test(group[0].label)
    const algorithms = [...new Set(group.map((r) => r.algorithm))].map((algorithm): AlgorithmDay => {
      const mine = group.filter((r) => r.algorithm === algorithm)
      const full = mine.filter((r) => !r.aborted)
      const watts = full.flatMap((r) => (changing || r.power_w == null ? [] : [r.power_w]))
      return {
        algorithm,
        runs: mine.length,
        stopped: mine.length - full.length,
        power: watts.length
          ? { median: median(watts), min: Math.min(...watts), max: Math.max(...watts) }
          : null,
        seconds: full.length ? median(full.map((r) => r.duration_s)) : null,
      }
    })
    const curve = findCurveForRun(curves, ref)
    // Without the reference curve the light is unknown, so the order says nothing.
    algorithms.sort((a, b) =>
      curve === null || changing
        ? a.algorithm.localeCompare(b.algorithm)
        : (b.power?.median ?? -1) - (a.power?.median ?? -1),
    )
    return { ref, curve, changing, algorithms }
  })
  // Unranked runs go last.
  const unranked = (g: LightGroup) => Number(!g.curve || g.changing)
  return groups.sort((a, b) => unranked(a) - unranked(b))
}

/** "run 2 of 5" for runs of one day whose name is only the algorithm. */
function runCounts(runs: RunSummary[]): Map<string, string> {
  const groups = new Map<string, RunSummary[]>()
  for (const run of [...runs].sort((a, b) => a.captured_at.localeCompare(b.captured_at))) {
    if (recordName(run, run.algorithm) !== run.algorithm) continue
    const key = `${localDay(run.captured_at)} ${run.algorithm}`
    groups.set(key, [...(groups.get(key) ?? []), run])
  }
  return new Map(
    [...groups.values()]
      .filter((g) => g.length > 1)
      .flatMap((g) => g.map((r, i) => [r.id, `${r.algorithm}, run ${i + 1} of ${g.length}`])),
  )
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

/** "Panel B Medium (about 75°)", so the search box also finds a position. */
export function panelBFact(curve: CurveRecord | null, positions: Position[] | null): string[] {
  const b = curve?.panels?.find((p) => p.id === 'B')
  return b ? [`Panel B ${positionLabel(b.tilt_deg, positions)}`] : []
}

export function buildResults(
  sessions: SessionSummary[],
  runs: RunSummary[],
  curves: CurveRecord[],
  positions: Position[] | null = null,
): ResultItem[] {
  const base = (key: string, time: string) => ({ key, time, day: localDay(time) })
  const counts = runCounts(runs)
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
        name: counts.get(run.id) ?? name,
        facts: [
          ...(name === run.algorithm ? [] : [run.algorithm]),
          ...runNumbers(run, curve),
          `${run.duration_s.toFixed(1)} s`,
          ...panelBFact(curve, positions),
          run.curve_ref === null
            ? 'no reference curve'
            : `curve ${curve ? recordName(curve, run.curve_ref) : run.curve_ref}`,
        ],
      }
    }),
    ...curves.map((curve): ResultItem => ({
      ...base(`curve-${curve.id}`, curve.captured_at),
      type: 'curve',
      curve,
      name: recordName(curve, 'Untitled curve'),
      facts: [
        getMeasurementKindInfo(curve.measurement).title,
        `Peak ${curve.p_mpp.toFixed(2)} W`,
        ...panelBFact(curve, positions),
      ],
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
