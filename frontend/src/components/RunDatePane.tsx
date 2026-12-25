import { recordName } from '@/lib/recordName'
import { Trash2 } from 'lucide-react'
import { useMemo, useState } from 'react'
import { ProvenanceBadge } from '@/components/ProvenanceBadge'
import { DayCompare } from '@/components/DayCompare'
import { RunPlayerDialog } from '@/components/RunPlayerDialog'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from '@/components/ui/table'
import { useBatchSelection } from '@/hooks/useBatchSelection'
import { deleteRunsBatch } from '@/lib/api'
import { dayTitle, formatSeconds } from '@/lib/format'
import { findCurveForRun } from '@/lib/runPlayback'
import type { RunSummary } from '@/lib/runs'
import { readOnlyReasonText, useReadOnly } from '@/lib/readOnly'
import type { CurveRecord } from '@/types'

/**
 * One date's closed-loop runs, as a table - same click-a-row-to-open
 * pattern as CurveWorkbench's saved-curves table. Opening a row hands off
 * to RunPlayerDialog, the one place a run is played back (App.tsx is the
 * only other thing that could reach it, and doesn't need to - a run only
 * ever surfaces grouped under its date).
 *
 * Also owns this date's select mode - same "Select" / "Select all" /
 * "Delete N selected" shape as CurveCategoryPane's,
 * one POST /api/runs/delete-batch request instead of N separate DELETE
 * calls.
 */
export function RunDatePane({
  date,
  runs,
  curves,
  onRunsChanged,
}: {
  date: string
  runs: RunSummary[]
  curves: CurveRecord[]
  onRunsChanged: () => void
}) {
  const [selected, setSelected] = useState<RunSummary | null>(null)
  const readOnly = useReadOnly()

  const runIds = useMemo(() => runs.map((r) => r.id), [runs])
  const {
    selectMode,
    setSelectMode,
    selectedIds,
    batchDeleting,
    batchFailed,
    allSelected,
    exitSelectMode,
    toggleSelected,
    toggleSelectAll,
    deleteSelected,
  } = useBatchSelection({ selectableIds: runIds, deleteBatch: (ids) => deleteRunsBatch(ids), onChanged: onRunsChanged })

  function handleBatchDelete() {
    if (readOnly.enabled) return // defense in depth
    return deleteSelected(
      (n) => `Delete ${n} selected run${n === 1 ? '' : 's'} from ${date}? This cannot be undone.`,
    )
  }

  return (
    <Card>
      <CardHeader>
        <div className="flex flex-wrap items-start justify-between gap-2">
          <div>
            <CardTitle>{dayTitle(date)}</CardTitle>
            <CardDescription>Which algorithm did best? Then every run.</CardDescription>
          </div>

          {runs.length > 0 &&
            (selectMode ? (
              <div className="flex flex-wrap items-center gap-2">
                <label className="flex items-center gap-1.5 text-xs text-muted-foreground">
                  <input
                    type="checkbox"
                    checked={allSelected}
                    onChange={toggleSelectAll}
                    aria-label="Select all"
                    className="size-4 accent-primary"
                  />
                  Select all
                </label>
                <Button
                  variant="destructive"
                  size="sm"
                  onClick={handleBatchDelete}
                  disabled={readOnly.enabled || selectedIds.size === 0 || batchDeleting}
                  focusableWhenDisabled
                  title={
                    readOnly.enabled
                      ? readOnlyReasonText(readOnly.reason ?? 'demo', 'Deleting')
                      : selectedIds.size === 0
                        ? 'Select at least one run first'
                        : undefined
                  }
                >
                  <Trash2 />
                  {batchDeleting ? 'Deleting...' : `Delete ${selectedIds.size} selected`}
                </Button>
                <Button
                  variant="outline"
                  size="sm"
                  onClick={exitSelectMode}
                  disabled={batchDeleting}
                >
                  Cancel
                </Button>
              </div>
            ) : (
              <Button variant="outline" size="sm" onClick={() => setSelectMode(true)}>
                Select
              </Button>
            ))}
        </div>
      </CardHeader>
      <CardContent className="flex flex-col gap-2">
        {batchFailed && batchFailed.length > 0 && (
          <p className="rounded-md border border-destructive/40 bg-destructive/10 px-3 py-2 text-sm text-destructive">
            Failed to delete {batchFailed.length} {batchFailed.length === 1 ? 'run' : 'runs'}:{' '}
            {batchFailed
              .map((f) => `"${recordName(runs.find((r) => r.id === f.id) ?? {}, f.id)}" (${f.error})`)
              .join(', ')}
            . Still selected - try again, or Cancel to give up.
          </p>
        )}

        <DayCompare runs={runs} curves={curves} />

        {runs.length === 0 ? (
          <p className="text-sm text-muted-foreground">
            No runs recorded for this date yet.
          </p>
        ) : (
          <div className="overflow-x-auto">
            <Table>
              <TableHeader>
                <TableRow>
                  {selectMode && <TableHead className="w-8" />}
                  <TableHead>Run</TableHead>
                  <TableHead className="hidden sm:table-cell">Time</TableHead>
                  <TableHead className="text-right">Power at end</TableHead>
                  <TableHead className="hidden sm:table-cell text-right">Length</TableHead>
                  <TableHead className="hidden sm:table-cell">Reference curve</TableHead>
                  <TableHead className="hidden sm:table-cell" />
                </TableRow>
              </TableHeader>
              <TableBody>
                {runs.map((r) => (
                  <TableRow
                    key={r.id}
                    onClick={() => setSelected(r)}
                    tabIndex={0}
                    role="button"
                    onKeyDown={(e) => {
                      if (e.key === 'Enter' || e.key === ' ') {
                        e.preventDefault()
                        setSelected(r)
                      }
                    }}
                    className="cursor-pointer focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-inset"
                  >
                    {selectMode && (
                      <TableCell onClick={(e) => e.stopPropagation()}>
                        <input
                          type="checkbox"
                          checked={selectedIds.has(r.id)}
                          onChange={() => toggleSelected(r.id)}
                          aria-label={`Select "${recordName(r, 'Untitled run')}" for batch delete`}
                          className="size-4 accent-primary"
                        />
                      </TableCell>
                    )}
                    <TableCell className="font-medium whitespace-normal">
                      {recordName(r, 'Untitled run')}
                      <div className="flex flex-wrap items-center gap-1 text-xs font-normal text-muted-foreground sm:hidden">
                        {new Date(r.captured_at).toLocaleTimeString(undefined, {
                          hour: '2-digit',
                          minute: '2-digit',
                        })}
                        {r.source !== 'hardware' && <ProvenanceBadge source={r.source} />}
                        {r.aborted && <Badge variant="destructive">Stopped early</Badge>}
                      </div>
                    </TableCell>
                    <TableCell className="hidden sm:table-cell">{new Date(r.captured_at).toLocaleTimeString(undefined, {
                        hour: '2-digit',
                        minute: '2-digit',
                      })}
                    </TableCell>
                    <TableCell className="text-right tabular-nums">
                      {r.power_w == null ? '-' : `${r.power_w.toFixed(2)} W`}
                    </TableCell>
                    <TableCell className="hidden sm:table-cell text-right">{formatSeconds(r.duration_s)}</TableCell>
                    <TableCell className="hidden sm:table-cell text-xs text-muted-foreground">
                      {r.curve_ref
                        ? recordName(findCurveForRun(curves, r.curve_ref) ?? {}, r.curve_ref)
                        : 'none'}
                    </TableCell>
                    <TableCell className="hidden sm:table-cell">
                      {r.source !== 'hardware' && <ProvenanceBadge source={r.source} />}
                      {r.aborted && <Badge variant="destructive">Stopped early</Badge>}
                    </TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          </div>
        )}
      </CardContent>

      <RunPlayerDialog
        run={selected}
        curves={curves}
        onClose={() => setSelected(null)}
        onDeleted={onRunsChanged}
      />
    </Card>
  )
}
