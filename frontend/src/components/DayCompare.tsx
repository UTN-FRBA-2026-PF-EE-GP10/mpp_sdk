import { usePositions, type Position } from '@/lib/positions'
import { ABOVE_PEAK_NOTE, compareRuns, panelBFact, type AlgorithmDay, type LightGroup } from '@/lib/results'
import { recordName } from '@/lib/recordName'
import type { RunSummary } from '@/lib/runs'
import type { CurveRecord } from '@/types'

function facts(a: AlgorithmDay): string {
  const out = [`${a.runs} ${a.runs === 1 ? 'run' : 'runs'}`]
  if (a.stopped > 0) out.push(`${a.stopped} stopped early (not counted)`)
  if (a.seconds !== null) out.push(`${a.seconds.toFixed(0)} s per run`)
  if (a.power && a.power.max - a.power.min >= 0.05) {
    out.push(`from ${a.power.min.toFixed(2)} to ${a.power.max.toFixed(2)} W`)
  }
  return out.join(', ')
}

function Group({ group, positions }: { group: LightGroup; positions: Position[] | null }) {
  const peak = !group.changing && group.curve && group.curve.p_mpp > 0 ? group.curve.p_mpp : null
  const name = group.ref === null ? null : recordName(group.curve ?? {}, group.ref)
  const best = Math.max(0, ...group.algorithms.map((a) => a.power?.median ?? 0))
  const title =
    name === null
      ? 'No reference curve'
      : [/^reference curve/i.test(name) ? name : `Reference curve ${name}`, ...panelBFact(group.curve, positions)].join(', ')
  return (
    <section aria-label={title} className="flex flex-col gap-2">
      <div>
        <h3 className="text-sm font-semibold">
          {title}
          {peak !== null && ` - peak ${peak.toFixed(2)} W`}
        </h3>
        {group.changing && (
          <p className="text-xs text-muted-foreground">Light changes, see the session results.</p>
        )}
        {!group.changing && group.curve === null && (
          <p className="text-xs text-muted-foreground">
            {name === null ? '' : 'This curve is not saved here. '}The light is not known. No ranking.
          </p>
        )}
      </div>
      <ul className="flex flex-col gap-2">
        {group.algorithms.map((a) => (
          <li key={a.algorithm} className="text-sm">
            <div className="flex justify-between gap-2">
              <span className="font-medium">{a.algorithm}</span>
              {!group.changing && (
                <span className="text-right tabular-nums">
                  {a.power === null
                    ? 'No full run'
                    : `${a.power.median.toFixed(2)} W` +
                      (peak === null ? '' : ` - ${((100 * a.power.median) / peak).toFixed(1)} % of peak`)}
                </span>
              )}
            </div>
            {group.curve !== null && a.power !== null && best > 0 && (
              <div className="h-2 rounded bg-muted" aria-hidden="true">
                <div
                  className="h-2 rounded bg-primary"
                  style={{ width: `${(100 * a.power.median) / best}%` }}
                />
              </div>
            )}
            <p className="text-xs text-muted-foreground">{facts(a)}</p>
          </li>
        ))}
      </ul>
      {peak !== null && best > peak && (
        <p className="text-xs text-muted-foreground">{ABOVE_PEAK_NOTE}</p>
      )}
    </section>
  )
}

/** Which algorithm got the most power, for each light condition of a day. */
export function DayCompare({ runs, curves }: { runs: RunSummary[]; curves: CurveRecord[] }) {
  const positions = usePositions()
  if (runs.length === 0) return null
  return (
    <div className="mb-4 flex flex-col gap-5">
      <p className="text-sm text-muted-foreground">
        Middle value (median) of the power at the end of the full runs. Compare only inside one
        reference curve. A small difference from few runs can be chance.
      </p>
      {compareRuns(runs, curves).map((g) => (
        <Group key={g.ref ?? ''} group={g} positions={positions} />
      ))}
    </div>
  )
}
