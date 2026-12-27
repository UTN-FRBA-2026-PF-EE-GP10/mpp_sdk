import { useCallback, useRef, useState } from 'react'
import {
  fetchLiveSweep,
  releaseRelay as releaseRelayRequest,
  startDemoSweep as startDemoSweepRequest,
  startSweep as startSweepRequest,
} from '@/lib/api'
import type { LiveSweepState } from '@/lib/api'
import type { LampPhase, LampRequest } from '@/lib/lamp'
import type { CurvePoint } from '@/types'
import { usePolling } from './usePolling'

const POLL_MS = 700

// Inactive polls with no new sweep before a leftover live trace is taken
// as abandoned. The server's own bulk fetch blocks for up to a second
// while a finished sweep is collected, so a normal sweep can spend two
// polls here with its result still on the way - this has to stay clear
// of that, or clearing the trace becomes the flicker it replaced.
const STALE_PARTIAL_POLLS = 4

// Shared so `setPartial(EMPTY)` on a poll that changed nothing is a
// no-op: React bails out on Object.is, and a fresh `[]` every tick would
// re-render the page (and re-feed chart.js) 1.4 times a second forever.
const EMPTY: CurvePoint[] = []

/**
 * Polls GET /api/data on a timer. While `active`, `partial` is drawn
 * live, redrawn every tick - it has no seq of its own, and waiting for
 * one would show nothing move. A completed sweep arrives in `points`,
 * gated on the server's `seq` counter so it is not re-applied on every
 * poll.
 *
 * `partial` is deliberately *not* cleared the moment `active` goes
 * false. The firmware reports the sweep finished before the server has
 * fetched the bulk result, and in that gap `points` still holds the
 * previous sweep - clearing here made the chart snap back to the old
 * curve for a poll or two before the new one landed, which read as a
 * flicker. Instead the live trace stays on screen until the completed
 * curve that supersedes it arrives - except when the sweep never
 * produces one at all (an abort, a dropped link): after
 * STALE_PARTIAL_POLLS inactive polls with no new seq, nothing is
 * coming, so the stale partial is cleared rather than lingering
 * forever.
 *
 * `enabled` (default true) stops polling `/api/data` altogether - passed
 * `false` in client demo mode, where CurveWorkbench uses useDemoCapture
 * instead and this hook must not reach the network at all.
 */
export function useLiveSweep(enabled = true) {
  const [partial, setPartial] = useState<CurvePoint[]>(EMPTY)
  const [points, setPoints] = useState<CurvePoint[]>(EMPTY)
  // Server id of `points`, sent with Save.
  const [sweepId, setSweepId] = useState<number | undefined>(undefined)
  // Counts the sweeps since the server started.
  const [seq, setSeq] = useState(0)
  const [active, setActive] = useState(false)
  const [commandError, setCommandError] = useState<string | null>(null)
  // A request the server refused outright (e.g. 409) never reaches the
  // command queue, so the polled `commandError` cannot report it.
  const [actionError, setActionError] = useState<string | null>(null)
  const [demoSource, setDemoSource] = useState(false)
  const [incomplete, setIncomplete] = useState(false)
  const [psuAlert, setPsuAlert] = useState<string | null>(null)
  const [lampPhase, setLampPhase] = useState<LampPhase | null>(null)
  const [lampWarmupLeftS, setLampWarmupLeftS] = useState<number | null>(null)
  const lastSeq = useRef(-1)
  // Counts inactive polls that carried no new sweep - reset the moment a
  // sweep is active again or a new seq lands. Counting them (rather than
  // clearing on the first one) is what lets a finished sweep's own gap
  // before its bulk result arrives pass through without flickering - see
  // the docstring above.
  const inactiveWithNoResult = useRef(0)

  const handleData = (data: LiveSweepState) => {
    setActive(data.active)
    setCommandError(data.commandError)
    setDemoSource(data.demoSource)
    setIncomplete(Boolean(data.incomplete))
    setPsuAlert(data.psuAlert ?? null)
    setLampPhase(data.lampPhase ?? null)
    setLampWarmupLeftS(data.lampWarmupLeftS ?? null)
    const id = data.sweepId ?? data.seq
    if (id !== lastSeq.current) {
      // A completed sweep landed: it replaces the live trace outright.
      setPoints(data.points)
      setSweepId(id)
      setSeq(data.seq)
      lastSeq.current = id
      setPartial(EMPTY)
      inactiveWithNoResult.current = 0
    } else if (data.active) {
      setPartial(data.partial)
      inactiveWithNoResult.current = 0
    } else {
      inactiveWithNoResult.current += 1
      if (inactiveWithNoResult.current >= STALE_PARTIAL_POLLS) setPartial(EMPTY)
    }
  }

  const handleError = (e: unknown) => {
    console.error('polling /api/data failed', e)
  }

  usePolling(fetchLiveSweep, handleData, handleError, POLL_MS, enabled)

  const send = useCallback((label: string, request: () => Promise<unknown>) => {
    setActionError(null)
    request().catch((e) =>
      setActionError(`${label} failed: ${e instanceof Error ? e.message : String(e)}`),
    )
  }, [])

  const start = useCallback(
    (lamp?: LampRequest) => send('start-sweep', () => startSweepRequest(lamp)),
    [send],
  )

  const releaseRelay = useCallback(() => send('release-relay', releaseRelayRequest), [send])

  const startDemo = useCallback(
    (bright: boolean) => send('start-demo-sweep', () => startDemoSweepRequest(bright)),
    [send],
  )

  return {
    partial,
    points,
    sweepId,
    seq,
    active,
    commandError: actionError ?? commandError,
    demoSource,
    incomplete,
    psuAlert,
    lampPhase,
    lampWarmupLeftS,
    start,
    startDemo,
    releaseRelay,
  }
}
