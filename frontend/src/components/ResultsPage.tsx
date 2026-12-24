import { usePositions } from '@/lib/positions'
import { useMemo, useState, type ReactNode } from 'react'
import { CurveDetailDialog } from '@/components/CurveDetailDialog'
import { ProvenanceBadge } from '@/components/ProvenanceBadge'
import { RunPlayerDialog } from '@/components/RunPlayerDialog'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Card, CardContent } from '@/components/ui/card'
import {
  ABOVE_PEAK_NOTE,
  abovePeak,
  buildResults,
  filterResults,
  NO_FILTERS,
  type ResultFilters,
  type ResultItem,
  type ResultType,
} from '@/lib/results'
import { findCurveForRun } from '@/lib/runPlayback'
import type { RunSummary } from '@/lib/runs'
import type { SessionSummary } from '@/lib/sessions'
import { getMeasurementKindInfo, type CurveRecord } from '@/types'

const TYPE_LABEL = { session: 'Session', run: 'Run', curve: 'Curve' }

const FIELD = 'h-9 w-full rounded-md border border-input bg-background px-2 text-sm text-foreground'

function Field({ label, children }: { label: string; children: ReactNode }) {
  return (
    <label className="flex min-w-36 flex-1 flex-col gap-1 text-xs font-medium text-muted-foreground">
      {label}
      {children}
    </label>
  )
}

function dayTitle(day: string): string {
  const [y, m, d] = day.split('-').map(Number)
  if (!y || !m || !d) return day
  return new Date(y, m - 1, d).toLocaleDateString(undefined, {
    weekday: 'short',
    day: 'numeric',
    month: 'short',
    year: 'numeric',
  })
}

function timeOf(iso: string): string {
  return new Date(iso).toLocaleTimeString(undefined, { hour: '2-digit', minute: '2-digit' })
}

/** Everything recorded, newest first. A run or a curve opens in a dialog
 * here; a session, a day of runs and a curve type are pages of their own. */
export function ResultsPage({
  sessions,
  runs,
  curves,
  filters,
  onFilters,
  onOpenSession,
  onOpenDay,
  onOpenKind,
  onRunsChanged,
}: {
  sessions: SessionSummary[]
  runs: RunSummary[]
  curves: CurveRecord[]
  filters: ResultFilters
  onFilters: (filters: ResultFilters) => void
  onOpenSession: (id: string) => void
  onOpenDay: (day: string) => void
  onOpenKind: (kind: string) => void
  onRunsChanged: () => void
}) {
  const [openRun, setOpenRun] = useState<RunSummary | null>(null)
  const [openCurve, setOpenCurve] = useState<CurveRecord | null>(null)

  const positions = usePositions()
  const items = useMemo(
    () => buildResults(sessions, runs, curves, positions),
    [sessions, runs, curves, positions],
  )
  const days = useMemo(() => {
    const counts = new Map<string, number>()
    for (const i of items) counts.set(i.day, (counts.get(i.day) ?? 0) + 1)
    return counts
  }, [items])
  const algorithms = useMemo(() => [...new Set(runs.map((r) => r.algorithm))].sort(), [runs])
  const kinds = useMemo(() => [...new Set(curves.map((c) => c.measurement))].sort(), [curves])

  // A kept filter can name a day or algorithm that was deleted, or that the
  // other data set (demo) does not have. Treat it as "all".
  const active: ResultFilters = {
    ...filters,
    date: days.has(filters.date) ? filters.date : 'all',
    algorithm: algorithms.includes(filters.algorithm) ? filters.algorithm : 'all',
  }
  const shown = filterResults(items, active)
  const filtered = JSON.stringify(active) !== JSON.stringify(NO_FILTERS)
  const groups = new Map<string, ResultItem[]>()
  for (const item of shown) {
    const group = groups.get(item.day)
    if (group) group.push(item)
    else groups.set(item.day, [item])
  }
  const set = (change: Partial<ResultFilters>) => onFilters({ ...active, ...change })

  function open(item: ResultItem) {
    if (item.type === 'session') onOpenSession(item.session.id)
    else if (item.type === 'run') setOpenRun(item.run)
    else setOpenCurve(item.curve)
  }

  return (
    <div className="flex flex-col gap-4">
      <h2 className="text-lg font-semibold tracking-tight">Results</h2>
      <div className="flex flex-wrap items-end gap-2">
        <Field label="Date">
          <select className={FIELD} value={active.date} onChange={(e) => set({ date: e.target.value })}>
            <option value="all">All dates</option>
            {[...days.keys()].sort().reverse().map((day) => (
              <option key={day} value={day}>
                {dayTitle(day)} ({days.get(day)})
              </option>
            ))}
          </select>
        </Field>
        <Field label="Type">
          <select
            className={FIELD}
            value={active.type}
            onChange={(e) => set({ type: e.target.value as ResultType })}
          >
            <option value="all">All</option>
            <option value="session">Sessions</option>
            <option value="run">Runs</option>
            <option value="curve">Curves</option>
          </select>
        </Field>
        {(active.type === 'all' || active.type === 'run') && algorithms.length > 0 && (
          <Field label="Algorithm">
            <select
              className={FIELD}
              value={active.algorithm}
              onChange={(e) => set({ algorithm: e.target.value })}
            >
              <option value="all">All algorithms</option>
              {algorithms.map((a) => (
                <option key={a} value={a}>
                  {a}
                </option>
              ))}
            </select>
          </Field>
        )}
        <Field label="Search">
          <input
            type="search"
            className={FIELD}
            value={active.text}
            onChange={(e) => set({ text: e.target.value })}
          />
        </Field>
        {filtered && (
          <Button variant="outline" className="h-9" onClick={() => onFilters(NO_FILTERS)}>
            Clear filters
          </Button>
        )}
      </div>

      {active.type === 'curve' && kinds.length > 0 && (
        <div className="flex flex-wrap items-center gap-2 text-sm">
          <span className="text-muted-foreground">Compare or delete curves by type:</span>
          {kinds.map((kind) => (
            <Button key={kind} variant="outline" size="sm" onClick={() => onOpenKind(kind)}>
              {getMeasurementKindInfo(kind).title} ({curves.filter((c) => c.measurement === kind).length})
            </Button>
          ))}
        </div>
      )}

      {shown.length === 0 && (
        <Card>
          <CardContent className="text-sm text-muted-foreground">
            {items.length === 0 ? 'Nothing recorded yet.' : 'Nothing matches these filters.'}
          </CardContent>
        </Card>
      )}

      {[...groups].map(([day, dayItems]) => (
        <section key={day} aria-label={dayTitle(day)} className="flex flex-col gap-2">
          <div className="flex items-center justify-between gap-2">
            <h3 className="text-sm font-semibold">{dayTitle(day)}</h3>
            {dayItems.some((i) => i.type === 'run') && (
              <Button variant="ghost" size="sm" onClick={() => onOpenDay(day)}>
                All runs of this day
              </Button>
            )}
          </div>
          {dayItems.some(
            (i) => i.type === 'run' && abovePeak(i.run, findCurveForRun(curves, i.run.curve_ref)),
          ) && <p className="text-xs text-muted-foreground">{ABOVE_PEAK_NOTE}</p>}
          <Card className="py-0">
            <ul className="divide-y">
              {dayItems.map((item) => (
                <li key={item.key}>
                  <button
                    type="button"
                    onClick={() => open(item)}
                    className="flex w-full items-start gap-3 px-3 py-2 text-left hover:bg-muted focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none focus-visible:ring-inset"
                  >
                    <span className="w-16 shrink-0 text-xs text-muted-foreground tabular-nums">
                      {timeOf(item.time)}
                    </span>
                    <span className="flex min-w-0 flex-1 flex-col">
                      <span className="text-sm font-medium break-words">{item.name}</span>
                      <span className="text-xs text-muted-foreground">
                        {TYPE_LABEL[item.type]} - {item.facts.join(' - ')}
                      </span>
                    </span>
                    {item.type === 'run' && (
                      <>
                        {item.run.source !== 'hardware' && <ProvenanceBadge source={item.run.source} />}
                        {item.run.aborted && <Badge variant="destructive">Stopped early</Badge>}
                      </>
                    )}
                    {item.type === 'curve' && item.curve.source !== 'hardware' && (
                      <ProvenanceBadge source={item.curve.source} />
                    )}
                  </button>
                </li>
              ))}
            </ul>
          </Card>
        </section>
      ))}

      <RunPlayerDialog
        run={openRun}
        curves={curves}
        onClose={() => setOpenRun(null)}
        onDeleted={onRunsChanged}
      />
      <CurveDetailDialog record={openCurve} onClose={() => setOpenCurve(null)} />
    </div>
  )
}
