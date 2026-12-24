import { useEffect, useState } from 'react'
import { Badge } from '@/components/ui/badge'
import { fetchSessionResults, type AlgorithmResult, type AngleSummary } from '@/lib/api'
import { ApiError } from '@/lib/apiError'

/** A winner needs this many valid runs and this lead (percentage points). */
const MIN_RUNS = 3
const MIN_LEAD = 1

function where(a: AngleSummary): string {
  if (a.angle === null) return a.title
  return a.name ? `${a.name} (about ${a.angle} degrees)` : `${a.angle} degrees`
}

/** The one sentence of an angle. `best` is set only if the data names a winner. */
function verdict(a: AngleSummary): { text: string; best: string | null } {
  const [first, ...others] = a.algorithms
  if (others.length === 0) {
    return { text: `Only ${first.algorithm} has results at ${where(a)}. Nothing to compare.`, best: null }
  }
  if (first.n < MIN_RUNS || others[0].n < MIN_RUNS) {
    return {
      text: `Too few runs at ${where(a)} to name a winner. It needs ${MIN_RUNS} runs for each method.`,
      best: null,
    }
  }
  // Close: the middle half of the runs overlaps, or the lead is tiny.
  const close = others.filter(
    (o) =>
      o.efficiency_q3_pct >= first.efficiency_q1_pct ||
      first.efficiency_pct - o.efficiency_pct < MIN_LEAD,
  )
  if (close.length > 0) {
    const names = [first, ...close].map((x) => x.algorithm).join(', ')
    return { text: `Too close to tell at ${where(a)}: ${names}.`, best: null }
  }
  return {
    text: `Best at ${where(a)}: ${first.algorithm}, ${first.efficiency_pct.toFixed(1)} % of the available power.`,
    best: first.algorithm,
  }
}

function settling(x: AlgorithmResult): string {
  if (x.settling_s === null) return `did not settle in ${x.never_settled} of ${x.n} runs`
  const never = x.never_settled > 0 ? ` (${x.never_settled} of ${x.n} runs did not settle)` : ''
  return `settles in ${x.settling_s.toFixed(1)} s${never}`
}

/** Which method did best at each angle of panel B, in a finished or partly finished session. */
export function ResultsSummary({
  sessionId,
  quiet = false,
}: {
  sessionId: string
  /** Show nothing until there is a comparison to show. */
  quiet?: boolean
}) {
  const [state, setState] = useState<{ id: string; angles?: AngleSummary[] } | null>(null)

  useEffect(() => {
    let current = true
    Promise.resolve()
      .then(() => fetchSessionResults(sessionId))
      .then((r) => current && setState({ id: sessionId, angles: r.angles }))
      .catch((e) => {
        // 404: this session has no comparison. That is not a failure.
        const none = e instanceof ApiError && e.status === 404
        if (current) setState({ id: sessionId, angles: none ? [] : undefined })
      })
    return () => {
      current = false
    }
  }, [sessionId])

  if (quiet && (state?.id !== sessionId || !state.angles?.length)) return null
  if (state?.id !== sessionId) return <p className="text-sm text-muted-foreground">Loading results...</p>
  if (!state.angles) {
    return <p className="text-sm text-muted-foreground">The results could not be loaded.</p>
  }
  if (state.angles.length === 0) {
    return <p className="text-sm text-muted-foreground">No comparison of methods for this session yet.</p>
  }
  return (
    <section className="flex flex-col gap-4" aria-label="Results">
      <p className="text-sm text-muted-foreground">
        Efficiency is the share of the available power that a method gets at the end of a run.
        Settling time is how long it takes to stay within 5 % of the maximum. Excluded and aborted
        runs are not counted.
      </p>
      {state.angles.map((a) => {
        const { text, best } = verdict(a)
        return (
          <div key={a.title} className="flex flex-col gap-2">
            <h3 className="font-medium">{text}</h3>
            <p className="text-xs text-muted-foreground">
              Panel B at {where(a)}. Available power: {a.reference_w.toFixed(2)} W.
            </p>
            <ul className="flex flex-col gap-2">
              {a.algorithms.map((x) => (
                <li key={x.algorithm} className="text-sm">
                  <div className="flex items-center justify-between gap-2">
                    <span className="flex min-w-0 flex-wrap items-center gap-2 break-words">
                      {x.algorithm}
                      {x.algorithm === best && <Badge>Best</Badge>}
                    </span>
                    <span className="font-medium tabular-nums">{x.efficiency_pct.toFixed(1)} %</span>
                  </div>
                  <div className="h-2 rounded bg-muted" aria-hidden="true">
                    <div
                      className="h-2 rounded bg-primary"
                      style={{ width: `${Math.max(0, Math.min(100, x.efficiency_pct))}%` }}
                    />
                  </div>
                  <p className="text-xs text-muted-foreground">
                    {x.power_w.toFixed(2)} W, {settling(x)}
                    {x.settling_s !== null && `, ${x.n} ${x.n === 1 ? 'run' : 'runs'}`}
                  </p>
                </li>
              ))}
            </ul>
          </div>
        )
      })}
    </section>
  )
}
