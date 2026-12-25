import { positionLabel, usePositions } from '@/lib/positions'
import { labelOrDefault, manualLabel } from '@/lib/manualLabel'
import { recordName } from '@/lib/recordName'
import { useEffect, useRef, useState } from 'react'
import { AnglePicker } from '@/components/AnglePicker'
import { CurveDetailDialog } from '@/components/CurveDetailDialog'
import { LampOptionFields, LampPhaseLine } from '@/components/LampOptionFields'
import { LiveChart } from '@/components/LiveChart'
import { ProvenanceBadge } from '@/components/ProvenanceBadge'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
import { Separator } from '@/components/ui/separator'
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from '@/components/ui/table'
import { useDemoCapture } from '@/hooks/useDemoCapture'
import { stepBusyReason, useLampOption, useOtherStepPhase } from '@/hooks/useLampOption'
import { useLiveSweep } from '@/hooks/useLiveSweep'
import { saveCurve } from '@/lib/api'
import { MAX_DISTANCE_CM, parseDistanceCm } from '@/lib/distance'
import { formatCapturedAt } from '@/lib/format'
import { useSetupMode } from '@/lib/setupMode'
import { useUnits } from '@/lib/units'
import {
  getMeasurementKindInfo,
  PANEL_A_TILT_DEG,
  type CurveRecord,
  type PanelSetup,
} from '@/types'

// Single setup: the Luxen LN-10P session - one panel, no B to tilt.
const SINGLE_PANELS: PanelSetup[] = [{ id: 'A', tilt_deg: PANEL_A_TILT_DEG }]

function SaveCurveForm({
  kind,
  hasCapture,
  sweepId,
  demo,
  onSaved,
}: {
  kind: string
  hasCapture: boolean
  sweepId?: number
  demo: boolean
  /** Called after a curve has been saved. */
  onSaved: () => void
}) {
  const { mode: setupMode } = useSetupMode()
  const single = setupMode === 'single'
  // Baseline is by definition both panels at 90.
  const showPanelB = !single && kind !== 'baseline'
  // Tilted starts unset, so no angle is recorded that the operator did not choose.
  const initialTilt = kind === 'tilted' ? '' : '90'

  // A form left open must not save with an old time: an untouched prefill is
  // rebuilt at save time.
  const prefilled = useRef(manualLabel())
  const [label, setLabel] = useState(prefilled.current)
  const [notes, setNotes] = useState('')
  // Text, so a half-typed value is not turned into 0.
  const [tiltText, setTiltText] = useState(initialTilt)
  const [distanceText, setDistanceText] = useState('')
  const [status, setStatus] = useState<string>('')
  const [saving, setSaving] = useState(false)

  // Panel B leaves the save with the Single setup; a chosen angle does not
  // carry over to the next one.
  useEffect(() => {
    setTiltText(initialTilt)
  }, [single, initialTilt])

  const tilt = Number(tiltText)
  const tiltOutOfRange = showPanelB && (tiltText.trim() === '' || !(tilt >= 0 && tilt <= 90))
  const tiltIsBaseline = showPanelB && kind === 'tilted' && !tiltOutOfRange && tilt === 90
  const tiltBad = tiltOutOfRange || tiltIsBaseline
  const distance = parseDistanceCm(distanceText)
  const invalid = tiltBad || distance === null

  async function handleSave() {
    if (demo) return // defense in depth - the button is disabled anyway
    setSaving(true)
    setStatus('')
    try {
      const result = await saveCurve({
        label: labelOrDefault(label === prefilled.current ? '' : label),
        measurement: kind,
        panels: single ? SINGLE_PANELS : [...SINGLE_PANELS, { id: 'B', tilt_deg: showPanelB ? tilt : 90 }],
        notes,
        distance_cm: distance ?? undefined,
        sweep_id: sweepId,
      })
      setStatus(`saved: ${result.path}`)
      prefilled.current = manualLabel()
      setLabel(prefilled.current)
      setNotes('')
      onSaved()
    } catch (e) {
      setStatus(`save failed: ${e instanceof Error ? e.message : String(e)}`)
    } finally {
      setSaving(false)
    }
  }

  return (
    <div className="flex flex-col gap-3 rounded-lg border p-4">
      <div className="flex flex-wrap gap-3">
        <input
          value={label}
          onChange={(e) => setLabel(e.target.value)}
          placeholder="label, e.g. 'both flat, midday sun'"
          aria-label="Curve label"
          className="min-w-[220px] flex-1 rounded-md border bg-transparent px-3 py-1.5 text-sm"
        />
        <input
          value={notes}
          onChange={(e) => setNotes(e.target.value)}
          placeholder="notes (optional)"
          aria-label="Notes"
          className="min-w-[160px] flex-1 rounded-md border bg-transparent px-3 py-1.5 text-sm"
        />
      </div>
      <div className="flex flex-wrap items-center gap-3">
        <span className="text-sm text-muted-foreground">Panel A: fixed at 90° (reference)</span>
        {showPanelB && (
          <span className="flex items-center gap-1.5 text-sm text-muted-foreground">
            Panel B angle
            <AnglePicker
              label="Panel B angle"
              value={tiltText}
              onChange={setTiltText}
              invalid={tiltBad}
            />
          </span>
        )}
        <label className="flex items-center gap-1.5 text-sm text-muted-foreground">
          Lamp distance (cm)
          <input
            type="number"
            min={0}
            max={MAX_DISTANCE_CM}
            value={distanceText}
            onChange={(e) => setDistanceText(e.target.value)}
            placeholder="optional"
            aria-invalid={distance === null}
            className="w-24 rounded-md border bg-transparent px-2 py-1 text-sm"
          />
        </label>
        <Button
          size="sm"
          onClick={handleSave}
          disabled={demo || !hasCapture || saving || invalid}
          // See CurveDashboardPane's note - keeps the demo-mode `title`
          // reachable by hover/focus instead of native disabled's
          // pointer-events: none swallowing both.
          focusableWhenDisabled
          title={demo ? 'Saving is unavailable in demo mode - a replay must not enter your real curve library' : undefined}
          className="ml-auto"
        >
          {saving ? 'Saving...' : 'Save curve'}
        </Button>
      </div>
      <p className="text-xs text-muted-foreground">
        {single
          ? 'Single setup: one panel (A), fixed at 90° facing the lamp squarely.'
          : kind === 'baseline'
            ? 'Baseline: both panels at 90°, facing the lamp squarely.'
            : '90° faces the lamp squarely; lower angles turn panel B away from the light.'}
      </p>
      {tiltOutOfRange && (
        <p className="text-xs text-destructive">Panel B angle: choose or enter 0 to 90 degrees.</p>
      )}
      {tiltIsBaseline && <p className="text-xs text-destructive">For 90 choose Baseline.</p>}
      {distance === null && (
        <p className="text-xs text-destructive">
          Lamp distance: above 0, at most {MAX_DISTANCE_CM} cm.
        </p>
      )}
      {demo && (
        <p className="text-xs text-muted-foreground">
          Saving is unavailable in demo mode - a replay must not enter your real curve library.
        </p>
      )}
      {status && <p className="text-xs text-muted-foreground">{status}</p>}
    </div>
  )
}

export function CurveWorkbench({
  kind,
  records,
  connected,
  onSaved,
  demo = false,
  emphasizeReplay = false,
}: {
  kind: string
  records: CurveRecord[]
  connected: boolean
  /** Forwarded to SaveCurveForm - see its own doc comment. */
  onSaved: () => void
  /** CaptureMode 'simulated' (see lib/captureMode.ts): the two "Replay
   * curve" buttons replay a bundled fixture locally instead of over SPI;
   * Start Measurement, Hand panel to converter, and Save curve are
   * hardware/write actions with no local equivalent and stay disabled. */
  demo?: boolean
  /** CaptureMode 'firmware-replay' ("Replay on the board"): everything
   * still works exactly as it does in 'hardware' mode (both need
   * `connected`), this only swaps which button row reads as the primary
   * action - real SPI either way, never set alongside `demo`. */
  emphasizeReplay?: boolean
}) {
  const positions = usePositions()
  const info = getMeasurementKindInfo(kind)
  const { formatCurrent, formatPower } = useUnits()
  // The replay buttons belong to the two demo modes only - see the note
  // where they are rendered.
  const showDemoCurveButtons = demo || emphasizeReplay
  // Both hooks are always called (rules of hooks) - useLiveSweep is simply
  // told not to poll while `demo` is on, so switching modes can never
  // leave a stray `/api/data` poll running for the capture pane.
  const live = useLiveSweep(!demo)
  const demoCapture = useDemoCapture()
  const {
    partial,
    points,
    active,
    commandError,
    demoSource,
    incomplete,
    psuAlert,
    start,
    startDemo,
    releaseRelay,
  } = demo ? demoCapture : live
  // Deliberately excludes `active`: POST /api/save-curve persists the
  // cache's last *completed* sweep (see curve_tracer_server.py's
  // post_save_curve), not whatever `partial` is currently drawing.
  // Allowing Save mid-sweep would silently save the previous sweep's
  // points under the label meant for the one still in progress.
  const hasCapture = !active && points.length > 0 && !incomplete
  // A finished sweep (seq above 0) with nothing in it: dark or missing panels.
  const noPoints = !demo && !active && (live.sweepId ?? 0) > 0 && points.length === 0
  const lampOption = useLampOption({ kind: 'sweep' })
  const lampPhase = demo ? null : live.lampPhase
  const otherPhase = useOtherStepPhase('sweep', !demo)
  const busyReason = demo ? null : stepBusyReason(lampPhase, otherPhase)
  const lampBlocked = (lampOption.checked && lampOption.blockReason !== null) || busyReason !== null
  const [selected, setSelected] = useState<CurveRecord | null>(null)
  // Replay-curve buttons run regardless of `connected` (they're local),
  // but Start Measurement/Hand panel to converter never fire in demo mode
  // either way.
  const demoButtonsDisabled = active || (!demo && !connected)

  return (
    <Card>
      <CardHeader>
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <CardTitle>{info.title}</CardTitle>
            <p className="text-sm text-muted-foreground">{info.description}</p>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <Button
              variant={emphasizeReplay ? 'outline' : 'default'}
              onClick={() => start(lampOption.request ?? undefined)}
              disabled={demo || !connected || active || lampBlocked}
              focusableWhenDisabled
              title={
                demo
                  ? 'Start Measurement needs real hardware - unavailable in demo mode'
                  : (busyReason ?? lampOption.blockReason ?? undefined)
              }
            >
              {active ? 'Measuring...' : 'Start Measurement'}
            </Button>
            {/* Only in the two demo modes. Off the board they replay a
                curve stored in the firmware over the real SPI link; in
                demo mode they replay the matching bundled fixture locally
                (see useDemoCapture) - same buttons, same pacing, no SPI,
                no relay. In 'hardware' mode they are noise: the point
                there is measuring a real panel, and a replay button next
                to Start Measurement only invites a mis-click that
                overwrites a live capture. */}
            {showDemoCurveButtons && (
              <>
                <Button
                  variant={emphasizeReplay ? 'default' : 'secondary'}
                  onClick={() => startDemo(false)}
                  disabled={demoButtonsDisabled}
                >
                  Replay curve (dim)
                </Button>
                <Button
                  variant={emphasizeReplay ? 'default' : 'secondary'}
                  onClick={() => startDemo(true)}
                  disabled={demoButtonsDisabled}
                >
                  Replay curve (bright)
                </Button>
              </>
            )}
            <Button
              variant="outline"
              onClick={releaseRelay}
              disabled={demo || !connected}
              focusableWhenDisabled
              title={
                demo
                  ? 'Hand panel to converter needs real hardware - unavailable in demo mode'
                  : 'Disconnects the panel from the curve tracer and reconnects it to the SEPIC converter. It stays on the tracer across any number of sweeps, until you do this or a run starts: the server hands it over before every run.'
              }
            >
              Hand panel to converter
            </Button>
          </div>
        </div>
      </CardHeader>
      <CardContent className="flex flex-col gap-6">
        {demo && (
          <p className="rounded-md border border-violet-500/30 bg-violet-500/10 px-3 py-2 text-sm text-violet-700 dark:text-violet-300">
            Demo: the Replay curve buttons replay a bundled sample locally. Start Measurement,
            Hand panel to converter, and Save curve talk to real hardware or write to your library, so
            they stay off.
          </p>
        )}
        {emphasizeReplay && (
          <p className="rounded-md border border-indigo-500/30 bg-indigo-500/10 px-3 py-2 text-sm text-indigo-700 dark:text-indigo-300">
            Replay on the board: the Replay curve buttons are the point here. Real SPI sends a
            curve already stored in the firmware, not measured this session. Start Measurement
            and Save curve still work normally.
          </p>
        )}
        {!demo &&<LampOptionFields option={lampOption} />}
        {busyReason && <p className="text-xs text-muted-foreground">{busyReason}</p>}
        <LampPhaseLine phase={lampPhase} warmupLeftS={live.lampWarmupLeftS} running={active} />
        {psuAlert && (
          <p
            role="alert"
            className="rounded-md border border-destructive bg-destructive/20 px-3 py-2 text-sm font-semibold text-destructive"
          >
            {psuAlert}
          </p>
        )}
        {noPoints && (
          <p
            role="alert"
            className="rounded-md border border-destructive/40 bg-destructive/10 px-3 py-2 text-sm text-destructive"
          >
            The sweep got no points. Check that the lamp is on and the panels are connected.
          </p>
        )}
        {incomplete && !active && !noPoints && (
          <p
            role="alert"
            className="rounded-md border border-destructive/40 bg-destructive/10 px-3 py-2 text-sm text-destructive"
          >
            Partial sweep: a safety abort (current, power or INA fault) cut it short. It cannot be
            saved. Check the cause and sweep again.
          </p>
        )}
        {commandError && (
          <p className="rounded-md border border-destructive/40 bg-destructive/10 px-3 py-2 text-sm text-destructive">
            {commandError}
          </p>
        )}

        <div>
          <LiveChart partial={partial} points={points} />
          <p className="mt-1 text-center text-xs text-muted-foreground">
            {active
              ? `capturing... ${partial.length} point${partial.length === 1 ? '' : 's'}`
              : points.length
                ? `last capture: ${points.length} points${demoSource ? ' (replayed from firmware, not measured)' : ''}`
                : 'no curve yet - press Start Measurement'}
          </p>
        </div>

        <SaveCurveForm
          kind={kind}
          hasCapture={hasCapture}
          sweepId={live.sweepId}
          demo={demo}
          onSaved={onSaved}
        />

        <Separator />

        <div>
          <h3 className="mb-2 text-sm font-medium text-foreground">
            Saved curves ({records.length})
          </h3>
          {records.length === 0 ? (
            <p className="text-sm text-muted-foreground">
              Nothing saved under &ldquo;{kind}&rdquo; yet.
            </p>
          ) : (
            <div className="overflow-x-auto">
              <Table>
                <TableHeader>
                  <TableRow>
                    <TableHead>Label</TableHead>
                    <TableHead className="hidden sm:table-cell">Captured</TableHead>
                    <TableHead className="hidden sm:table-cell">Panels</TableHead>
                    <TableHead className="hidden sm:table-cell">Source</TableHead>
                    <TableHead className="text-right">Voc</TableHead>
                    <TableHead className="hidden sm:table-cell text-right">Isc</TableHead>
                    <TableHead className="text-right">P_mpp</TableHead>
                  </TableRow>
                </TableHeader>
                <TableBody>
                  {records.map((r) => (
                    <TableRow
                      key={r.path}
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
                      <TableCell className="font-medium whitespace-normal">{recordName(r, r.id)}</TableCell>
                      <TableCell className="hidden sm:table-cell">{formatCapturedAt(r.captured_at)}</TableCell>
                      <TableCell className="hidden sm:table-cell">
                        <div className="flex flex-wrap gap-1">
                          {r.panels.map((p) => (
                            <Badge key={p.id} variant="outline">
                              {p.id}: {p.id === 'B' ? positionLabel(p.tilt_deg, positions) : `${p.tilt_deg}°`}
                            </Badge>
                          ))}
                        </div>
                      </TableCell>
                      <TableCell className="hidden sm:table-cell">
                        <ProvenanceBadge source={r.source} />
                      </TableCell>
                      <TableCell className="text-right">{r.voc.toFixed(2)} V</TableCell>
                      <TableCell className="hidden sm:table-cell text-right">{formatCurrent(r.isc)}</TableCell>
                      <TableCell className="text-right">{formatPower(r.p_mpp)}</TableCell>
                    </TableRow>
                  ))}
                </TableBody>
              </Table>
            </div>
          )}
        </div>
      </CardContent>

      <CurveDetailDialog record={selected} onClose={() => setSelected(null)} />
    </Card>
  )
}
