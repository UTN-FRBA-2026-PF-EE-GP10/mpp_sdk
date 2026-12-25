import { usePositions } from '@/lib/positions'
import { Activity, ChartSpline, ChevronDown, ChevronRight, ClipboardList } from 'lucide-react'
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
  localDay,
  NO_FILTERS,
  type ResultFilters,
  type ResultItem,
  type ResultType,
} from '@/lib/results'
import { findCurveForRun } from '@/lib/runPlayback'
import { dayTitle } from '@/lib/format'
import type { RunSummary } from '@/lib/runs'
import type { SessionSummary } from '@/lib/sessions'
import { getMeasurementKindInfo, type CurveRecord } from '@/types'

const TYPE_LABEL = { session: 'Session', run: 'Run', curve: 'Curve' }
const TYPE_ICON = { session: ClipboardList, run: Activity, curve: ChartSpline }
const TYPE_TABS = [
  ['all', 'All'],
  ['run', 'Runs'],
  ['curve', 'Curves'],
  ['session', 'Sessions'],
] as const

function countLabel(items: ResultItem[]): string {
  return TYPE_TABS.flatMap(([type, label]) => {
    const n = items.filter((i) => i.type === type).length
    return n ? [`${n} ${n === 1 ? TYPE_LABEL[type as keyof typeof TYPE_LABEL].toLowerCase() : label.toLowerCase()}`] : []
  }).join(', ')
}

const FIELD = 'h-9 w-full rounded-md border border-input bg-background px-2 text-sm text-foreground'

function Field({ label, children }: { label: string; children: ReactNode }) {
  return (
    <label className="flex min-w-36 flex-1 flex-col gap-1 text-xs font-medium text-muted-foreground">
      {label}
      {children}
    </label>
  )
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
  toggled,
  onToggled,
}: {
  sessions: SessionSummary[]
  runs: RunSummary[]
  curves: CurveRecord[]
  filters: ResultFilters
  onFilters: (filters: ResultFilters) => void
  onOpenSession: (id: string) => void
  onOpenDay: (day: string) => void
  onOpenKind: (kind: string, day: string | null) => void
  onRunsChanged: () => void
  /** Days the person opened or closed by hand. The rest follow the default. */
  toggled: ReadonlySet<string>
  onToggled: (days: ReadonlySet<string>) => void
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
  // What each tab would show with the other filters.
  const perType = filterResults(items, { ...active, type: 'all', algorithm: 'all' })

  // Months of records make one very long page on a phone: only the newest day
  // starts open. A chosen date or a search opens what it finds.
  function isOpen(day: string, index: number) {
    const byDefault = index === 0 || active.date !== 'all' || active.text.trim() !== ''
    return toggled.has(day) ? !byDefault : byDefault
  }
  function toggle(day: string) {
    const next = new Set(toggled)
    if (!next.delete(day)) next.add(day)
    onToggled(next)
  }

  function open(item: ResultItem) {
    if (item.type === 'session') onOpenSession(item.session.id)
    else if (item.type === 'run') setOpenRun(item.run)
    else setOpenCurve(item.curve)
  }

  return (
    <div className="flex flex-col gap-4">
      <h2 className="text-lg font-semibold tracking-tight">Results</h2>
      <div role="group" aria-label="Show" className="grid grid-cols-4 gap-1 rounded-lg bg-muted p-1">
        {TYPE_TABS.map(([type, label]) => {
          const Icon = type === 'all' ? null : TYPE_ICON[type]
          const n = type === 'all' ? perType.length : perType.filter((i) => i.type === type).length
          return (
            <button
              key={type}
              type="button"
              aria-pressed={active.type === type}
              onClick={() => set({ type: type as ResultType })}
              className="flex min-h-12 flex-col items-center justify-center gap-0.5 rounded-md px-1 text-xs font-medium text-muted-foreground focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none aria-pressed:bg-background aria-pressed:text-foreground aria-pressed:shadow-sm"
            >
              <span className="flex items-center gap-1">
                {Icon && <Icon aria-hidden className="size-4" />}
                {label}
              </span>
              <span className="tabular-nums">{n}</span>
            </button>
          )
        })}
      </div>
      <div className="flex flex-wrap items-end gap-2">
        <Field label="Date measured">
          <select className={FIELD} value={active.date} onChange={(e) => set({ date: e.target.value })}>
            <option value="all">All dates</option>
            {[...days.keys()].sort().reverse().map((day) => (
              <option key={day} value={day}>
                {dayTitle(day)} ({days.get(day)})
              </option>
            ))}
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
          <span className="text-muted-foreground">Manage curves by type:</span>
          {kinds.map((kind) => (
            <Button key={kind} variant="outline" size="sm" onClick={() => onOpenKind(kind, active.date === 'all' ? null : active.date)}>
              {getMeasurementKindInfo(kind).title} (
              {curves.filter(
                (c) => c.measurement === kind && (active.date === 'all' || localDay(c.captured_at) === active.date),
              ).length}
              )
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

      {[...groups].map(([day, dayItems], index) => {
        const expanded = isOpen(day, index)
        const Chevron = expanded ? ChevronDown : ChevronRight
        return (
          <section key={day} aria-label={dayTitle(day)} className="flex flex-col gap-2">
            <div className="flex flex-wrap items-center justify-between gap-x-2">
              <h3 className="min-w-0 flex-1">
                <button
                  type="button"
                  aria-expanded={expanded}
                  onClick={() => toggle(day)}
                  className="flex min-h-11 w-full items-center gap-2 text-left focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none"
                >
                  <Chevron aria-hidden className="size-4 shrink-0" />
                  <span className="flex flex-col">
                    <span className="text-sm font-semibold">{dayTitle(day)}</span>
                    <span className="text-xs font-normal text-muted-foreground">{countLabel(dayItems)}</span>
                  </span>
                </button>
              </h3>
              {dayItems.some((i) => i.type === 'run') && (
                <Button variant="ghost" size="sm" onClick={() => onOpenDay(day)}>
                  Compare runs
                </Button>
              )}
            </div>
            {expanded && (
              <>
                {dayItems.some(
                  (i) => i.type === 'run' && abovePeak(i.run, findCurveForRun(curves, i.run.curve_ref)),
                ) && <p className="text-xs text-muted-foreground">{ABOVE_PEAK_NOTE}</p>}
                <Card className="py-0">
                  <ul className="divide-y">
                    {dayItems.map((item) => {
                      const Icon = TYPE_ICON[item.type]
                      return (
                        <li key={item.key}>
                          <button
                            type="button"
                            onClick={() => open(item)}
                            className="flex w-full items-start gap-3 px-3 py-2 text-left hover:bg-muted focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none focus-visible:ring-inset"
                          >
                            <Icon aria-hidden className="mt-0.5 size-5 shrink-0 text-muted-foreground" />
                            <span className="flex min-w-0 flex-1 flex-col">
                              <span className="text-sm font-medium break-words">{item.name}</span>
                              <span className="text-xs text-muted-foreground">
                                {TYPE_LABEL[item.type]} - {item.facts.join(' - ')}
                              </span>
                            </span>
                            <span className="flex shrink-0 flex-col items-end gap-1 text-xs text-muted-foreground tabular-nums">
                              {timeOf(item.time)}
                              {item.type === 'run' && item.run.source !== 'hardware' && (
                                <ProvenanceBadge source={item.run.source} />
                              )}
                              {item.type === 'run' && item.run.aborted && (
                                <Badge variant="destructive">Stopped early</Badge>
                              )}
                              {item.type === 'curve' && item.curve.source !== 'hardware' && (
                                <ProvenanceBadge source={item.curve.source} />
                              )}
                            </span>
                          </button>
                        </li>
                      )
                    })}
                  </ul>
                </Card>
              </>
            )}
          </section>
        )
      })}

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
