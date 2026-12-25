import { useEffect, useRef, useState } from 'react'
import { fetchLiveRun } from '@/lib/api'
import { selectView, type LiveKind } from '@/lib/liveView'
import type { LiveRunState } from '@/lib/runs'
import { useLiveSweep } from './useLiveSweep'
import { usePolling } from './usePolling'

const RUN_POLL_MS = 1000
const IDLE_POLL_MS = 3000
// Enough for the picture, and small enough for a phone link.
const MAX_SAMPLES = 150

/** Polls the sweep and the run of the server and picks what to draw. */
export function useLiveView(enabled: boolean) {
  const sweep = useLiveSweep(enabled)
  const [run, setRun] = useState<LiveRunState | null>(null)
  const [stale, setStale] = useState(false)
  const [last, setLast] = useState<LiveKind | null>(null)
  const held = useRef<LiveRunState | null>(null)
  const running = run?.status === 'running'

  async function fetchRun(): Promise<LiveRunState> {
    const old = held.current
    if (old && old.status !== 'running') {
      // A finished run does not change: ask for two samples, not for all again.
      const probe = await fetchLiveRun(2)
      if (
        probe.status === old.status &&
        probe.n_samples === old.n_samples &&
        probe.saved_run_id === old.saved_run_id
      ) {
        return old
      }
    }
    return fetchLiveRun(MAX_SAMPLES)
  }

  usePolling(
    fetchRun,
    (next) => {
      held.current = next
      setRun(next)
      setStale(false)
    },
    () => setStale(true),
    running ? RUN_POLL_MS : IDLE_POLL_MS,
    enabled,
  )

  useEffect(() => {
    if (running) setLast('run')
    else if (sweep.active) setLast('sweep')
  }, [running, sweep.active])

  const view = selectView(
    {
      active: sweep.active,
      partial: sweep.partial,
      points: sweep.points,
      incomplete: sweep.incomplete,
      demo: sweep.demoSource,
    },
    run,
    last,
  )
  const loading = run === null && !stale
  return { view, stale, loading, partial: sweep.partial, points: sweep.points, sweepLamp: sweep.lampPhase }
}
