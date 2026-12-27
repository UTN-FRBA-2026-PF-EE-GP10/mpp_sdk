import { useEffect, useState } from 'react'
import { ResultsChart } from '@/components/ResultsChart'
import { Badge } from '@/components/ui/badge'
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table'
import {
  fetchSessionResults,
  type DynamicScenario,
  type Scenario,
  type SessionResults,
  type Spread,
  type StaticScenario,
  type TimeSpread,
} from '@/lib/api'
import { ApiError } from '@/lib/apiError'

const HEAD = 'h-auto whitespace-normal py-2 text-right align-bottom max-sm:px-1 max-sm:text-xs'
const CELL = 'text-right align-top tabular-nums max-sm:px-1'
/** On a phone the run count moves under the algorithm name, to fit the table. */
const WIDE_ONLY = 'hidden sm:table-cell'
/** The name stays in view while a wide table scrolls sideways. */
const NAME = 'sticky left-0 bg-background align-top'

/** The middle value, with the lowest and the highest run below it.
 * `runs` is set for times: a run without a time is the highest one. */
function Value({
  x,
  none = '-',
  note,
  runs,
}: {
  x: Spread | TimeSpread | null
  none?: string
  note?: string
  runs?: number
}) {
  const short = x !== null && runs !== undefined && x.n < runs
  return (
    <TableCell className={CELL}>
      <div className="font-medium">{x?.median == null ? none : x.median.toFixed(1)}</div>
      {x && (short || x.n > 1) && (
        <div className="text-xs text-muted-foreground">
          {!short
            ? `${x.min.toFixed(1)} - ${x.max.toFixed(1)}`
            : x.median === null
              ? `best ${x.min.toFixed(1)}`
              : `${x.min.toFixed(1)} - never`}
        </div>
      )}
      {note && <div className="text-xs whitespace-normal text-muted-foreground">{note}</div>}
    </TableCell>
  )
}

function Runs({ counted, leftOut }: { counted: number; leftOut: number }) {
  return (
    <TableCell className={`${CELL} ${WIDE_ONLY}`}>
      {counted}
      {leftOut > 0 && <div className="text-xs text-muted-foreground">{leftOut} left out</div>}
    </TableCell>
  )
}

function PhoneRuns({ counted, leftOut }: { counted: number; leftOut: number }) {
  return (
    <div className="text-xs text-muted-foreground sm:hidden">
      {counted} {counted === 1 ? 'run' : 'runs'}
      {leftOut > 0 && `, ${leftOut} left out`}
    </div>
  )
}

function StaticTable({ s }: { s: StaticScenario }) {
  return (
    <Table>
      <TableHeader>
        <TableRow>
          <TableHead className="sticky left-0 h-auto bg-background py-2 align-bottom">Algorithm</TableHead>
          <TableHead className={HEAD}>Time to reach 95 % of the best power [s]</TableHead>
          <TableHead className={HEAD}>Power kept in steady state [% of best]</TableHead>
          <TableHead className={HEAD}>Energy harvested [% of a perfect tracker]</TableHead>
          <TableHead className={`${HEAD} ${WIDE_ONLY}`}>Runs counted</TableHead>
        </TableRow>
      </TableHeader>
      <TableBody>
        {s.algorithms.map((r) => (
          <TableRow key={r.algorithm}>
            <TableCell className={NAME}>
              <div className="flex flex-wrap items-center gap-1">
                {r.algorithm}
                {r.fastest && <Badge>Fastest</Badge>}
                {r.strongest && <Badge variant="secondary">Most power</Badge>}
              </div>
              <PhoneRuns counted={r.counted} leftOut={r.left_out} />
            </TableCell>
            <Value
              x={r.time_s}
              none="never"
              runs={r.counted}
              note={r.reached < r.counted ? r.outcome_text : undefined}
            />
            <Value x={r.kept_pct} />
            <Value x={r.energy_pct} />
            <Runs counted={r.counted} leftOut={r.left_out} />
          </TableRow>
        ))}
      </TableBody>
    </Table>
  )
}

/** Time to 95 % for each start duty. Only the local methods depend on it. */
function DutyTable({ s }: { s: StaticScenario }) {
  const rows = s.algorithms.filter((r) => r.by_duty.length > 0)
  if (rows.length === 0) return null
  const duties = [...new Set(rows.flatMap((r) => r.by_duty.map((d) => d.duty)))].sort((a, b) => a - b)
  return (
    <div className="flex flex-col gap-1">
      <h4 className="text-sm font-medium">Time to 95 % for each start duty [s]</h4>
      <p className="text-xs text-muted-foreground">
        The time of these methods depends on where they start, so compare them inside one column.
      </p>
      <Table>
        <TableHeader>
          <TableRow>
            <TableHead className="sticky left-0 h-auto bg-background py-2 align-bottom">Algorithm</TableHead>
            {duties.map((d) => (
              <TableHead key={d} className={HEAD}>
                Start at {d.toFixed(2)}
              </TableHead>
            ))}
          </TableRow>
        </TableHeader>
        <TableBody>
          {rows.map((r) => (
            <TableRow key={r.algorithm}>
              <TableCell className={NAME}>{r.algorithm}</TableCell>
              {duties.map((duty) => {
                const d = r.by_duty.find((x) => x.duty === duty)
                if (!d) return <Value key={duty} x={null} />
                const runs = `${d.counted} ${d.counted === 1 ? 'run' : 'runs'}`
                const note = d.reached < d.counted ? `${runs}: ${d.outcome_text}` : runs
                return <Value key={duty} x={d.time_s} none="never" runs={d.counted} note={note} />
              })}
            </TableRow>
          ))}
        </TableBody>
      </Table>
    </div>
  )
}

function DynamicTable({ s }: { s: DynamicScenario }) {
  return (
    <Table>
      <TableHeader>
        <TableRow>
          <TableHead className="sticky left-0 h-auto bg-background py-2 align-bottom">Algorithm</TableHead>
          <TableHead className={HEAD}>Energy harvested [% of a perfect tracker]</TableHead>
          {s.steps.map((step) => (
            <TableHead key={step.index} className={HEAD}>
              {step.change.includes('visit')
                ? `Back at 95 % at ${step.light}, ${step.change} [s]`
                : `Back at 95 % after the ${step.change === 'start' ? 'start' : 'step'} to ${step.light} [s]`}
            </TableHead>
          ))}
          <TableHead className={`${HEAD} ${WIDE_ONLY}`}>Runs counted</TableHead>
        </TableRow>
      </TableHeader>
      <TableBody>
        {s.algorithms.map((r) => (
          <TableRow key={r.algorithm}>
            <TableCell className={NAME}>
              <div className="flex flex-wrap items-center gap-1">
                {r.algorithm}
                {r.strongest && <Badge>Most energy</Badge>}
              </div>
              <PhoneRuns counted={r.counted} leftOut={r.left_out} />
            </TableCell>
            <Value x={r.energy_pct} />
            {r.levels.map((l, k) => (
              <Value
                key={s.steps[k].index}
                x={l.recovery_s}
                runs={l.counted}
                none={l.counted > 0 ? 'never' : '-'}
                note={
                  l.recovered < l.counted
                    ? `${l.recovered} of ${l.counted} ${s.steps[k].change.includes('visit') ? 'visits' : 'runs'}`
                    : undefined
                }
              />
            ))}
            <Runs counted={r.counted} leftOut={r.left_out} />
          </TableRow>
        ))}
      </TableBody>
    </Table>
  )
}

function ScenarioView({ s }: { s: Scenario }) {
  return (
    <article className="flex flex-col gap-3">
      <p className="text-xs text-muted-foreground">
        {s.title}.
        {s.reference_w !== null &&
          ` Best power: ${s.reference_w.toFixed(2)} W${s.kind === 'dynamic' ? ' in full light' : ''}.`}
        {s.kind === 'static' && s.peaks !== null && s.peaks > 1 && ` The power curve has ${s.peaks} peaks.`}
      </p>
      <h3 className="font-medium">{s.headline}</h3>
      {s.kind === 'static' ? <StaticTable s={s} /> : <DynamicTable s={s} />}
      {s.not_measured > 0 && (
        <p className="text-sm">Planned runs that were not measured: {s.not_measured}.</p>
      )}
      <p className="text-xs text-muted-foreground">
        Large number: the middle run. Small numbers: the lowest and the highest run.
        {s.kind === 'dynamic' && ' 0.0 means that the power never fell below 95 %.'}
      </p>
      {s.chart.series.length > 0 && <ResultsChart chart={s.chart} />}
      {s.kind === 'static' && <DutyTable s={s} />}
      {(s.left_out.length > 0 || s.warnings.length > 0) && (
        <ul className="flex list-disc flex-col gap-1 pl-5 text-sm">
          {s.left_out.map((x) => (
            <li key={x.run}>
              Left out: {x.algorithm}
              {x.pass_no !== null && `, pass ${x.pass_no}`}: {x.reason}.
            </li>
          ))}
          {s.warnings.map((w) => (
            <li key={w}>{w}</li>
          ))}
        </ul>
      )}
    </article>
  )
}

/** Which method did best in each scenario of a finished or partly finished session. */
export function ResultsSummary({
  sessionId,
  quiet = false,
}: {
  sessionId: string
  /** Show nothing until there is a comparison to show. */
  quiet?: boolean
}) {
  const [state, setState] = useState<{ id: string; results?: SessionResults } | null>(null)

  useEffect(() => {
    let current = true
    Promise.resolve()
      .then(() => fetchSessionResults(sessionId))
      .then((results) => current && setState({ id: sessionId, results }))
      .catch((e) => {
        // 404: this session has no comparison. That is not a failure.
        const none = e instanceof ApiError && e.status === 404
        if (current) {
          setState({ id: sessionId, results: none ? { scenarios: [], how_to_read: [] } : undefined })
        }
      })
    return () => {
      current = false
    }
  }, [sessionId])

  if (quiet && (state?.id !== sessionId || !state.results?.scenarios.length)) return null
  if (state?.id !== sessionId) return <p className="text-sm text-muted-foreground">Loading results...</p>
  if (!state.results) {
    return <p className="text-sm text-muted-foreground">The results could not be loaded.</p>
  }
  if (state.results.scenarios.length === 0) {
    return <p className="text-sm text-muted-foreground">No comparison of methods for this session yet.</p>
  }
  return (
    <section className="flex flex-col gap-8" aria-label="Results">
      {state.results.scenarios.map((s) => (
        <ScenarioView key={s.title} s={s} />
      ))}
      <details>
        <summary className="cursor-pointer text-sm font-medium">How to read these numbers</summary>
        <ul className="mt-2 flex list-disc flex-col gap-1 pl-5 text-sm text-muted-foreground">
          {state.results.how_to_read.map((x) => (
            <li key={x}>{x}</li>
          ))}
        </ul>
      </details>
    </section>
  )
}
