import { LiveChart } from '@/components/LiveChart'
import { PowerStrip } from '@/components/PowerStrip'
import { RunChart } from '@/components/RunChart'
import { RunReadouts } from '@/components/RunReadouts'
import { Badge } from '@/components/ui/badge'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
import { useLiveView } from '@/hooks/useLiveView'
import { useCaptureMode } from '@/lib/captureMode'
import { mppPoint } from '@/lib/curveMath'
import { parseLampPhase } from '@/lib/lamp'
import { lastSample, type LiveView, type StepInfo } from '@/lib/liveView'

type RunView = Extract<LiveView, { kind: 'run' }>

function RunLive({ view }: { view: RunView }) {
  const { run, background } = view
  const sample = lastSample(run)
  // The light of the last sweep can differ, so its peak is not a target.
  const mppTh = background?.source === 'run' ? mppPoint(background.points) : null
  return (
    <div className="flex flex-col gap-3">
      <RunReadouts sample={sample} mppTh={mppTh} />
      <RunChart
        referencePoints={background?.points ?? []}
        trail={run.samples}
        current={sample}
        markPeak={mppTh !== null}
      />
      {background === null && (
        <p className="text-xs text-muted-foreground">This run has no reference curve.</p>
      )}
      {background?.source === 'last-sweep' && (
        <p className="text-xs text-muted-foreground">
          This run has no reference curve. The grey line is the last sweep; the light can be
          different.
        </p>
      )}
      <PowerStrip samples={run.samples} pMax={mppTh ? mppTh.v * mppTh.i : null} />
    </div>
  )
}

function title(view: LiveView): string {
  if (view.kind === 'empty') return 'Nothing measured yet'
  const what = view.kind === 'run' ? (view.run.algorithm ?? 'Algorithm run') : 'Panel curve'
  return view.live ? what : `Last result: ${what}`
}

/** What the bench measures now: a sweep point by point, or a run on its reference curve. */
export function LivePanel({ step, visible }: { step: StepInfo | null; visible: boolean }) {
  const { mode } = useCaptureMode()
  const simulated = mode === 'simulated'
  const { view, stale, loading, partial, points, sweepLamp } = useLiveView(visible && !simulated)
  if (simulated) return null

  const lamp = view.kind === 'run' ? parseLampPhase(view.run.lamp_phase) : sweepLamp
  return (
    <Card>
      <CardHeader>
        <CardTitle className="flex flex-wrap items-center gap-2">
          Live view
          {stale || loading ? (
            <Badge variant="outline">{stale ? 'No data' : 'Loading'}</Badge>
          ) : (
            <Badge variant={view.live ? 'default' : 'secondary'}>{view.live ? 'Live' : 'Idle'}</Badge>
          )}
          <span className="text-sm font-normal text-muted-foreground">
            {!loading && title(view)}
          </span>
        </CardTitle>
        {step && (
          <p className="text-sm text-muted-foreground">
            {[step.position, step.now, step.next && `Next: ${step.next}`]
              .filter(Boolean)
              .join(' - ')}
          </p>
        )}
        {stale && (
          <p className="text-sm text-muted-foreground">
            The server does not answer. The picture can be old.
          </p>
        )}
        {view.live && lamp === 'warming' && (
          <p className="text-sm text-muted-foreground">The lamp warms up.</p>
        )}
      </CardHeader>
      {view.kind !== 'empty' && (
        <CardContent>
          {view.kind === 'run' ? (
            <RunLive view={view} />
          ) : (
            <LiveChart partial={partial} points={points} />
          )}
        </CardContent>
      )}
    </Card>
  )
}
