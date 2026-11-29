// Plain-English helpers of the Measurement page. No React here.

import type { AutoState, AutoStatus } from '@/lib/autoApi'

export const LAMP_DEFAULT_PCT = 80

/** localStorage key of the session the Measurement page follows. */
export const AUTO_SESSION_KEY = 'mpp-measurement-session'

/** "about 25 min", "about 1.7 h". Rounded, because it is an estimate. */
export function formatEstimate(seconds: number): string {
  if (!Number.isFinite(seconds) || seconds <= 0) return 'a few seconds'
  if (seconds < 90) return 'about 1 min'
  const min = seconds / 60
  if (min < 90) return `about ${Math.max(5, Math.round(min / 5) * 5)} min`
  return `about ${(seconds / 3600).toFixed(1)} h`
}

/** "12:05" for the time left. */
export function formatClock(seconds: number): string {
  const s = Math.max(0, Math.round(seconds))
  const m = Math.floor(s / 60)
  return `${m}:${String(s % 60).padStart(2, '0')}`
}

/** The state names the operator sees. */
export function stateTitle(state: AutoState): string {
  switch (state) {
    case 'running':
      return 'Measuring'
    case 'waiting_operator':
      return 'Your turn'
    case 'cooling':
      return 'Lamp cooling down'
    case 'paused':
      return 'A measurement stopped'
    case 'done':
      return 'All measurements are done'
    case 'aborted':
      return 'Stopped'
    case 'failed':
      return 'The measurement stopped by itself'
    default:
      return 'Ready'
  }
}

/** Share of the items that are finished, 0 to 1. */
export function progressFraction(status: AutoStatus): number {
  const c = status.counts
  const n = status.item_count ?? 0
  if (!c || n <= 0) return 0
  return Math.min(1, (c.done + c.skipped) / n)
}

/** The step the stepper highlights: 1 Setup, 2 Measure, 3 Report. */
export function stepFor(state: AutoState | null): 1 | 2 | 3 {
  if (state === null || state === 'idle') return 1
  if (state === 'done') return 3
  return 2
}

/** Short line about what is measured now. */
/** Server messages start in lower case here and there. */
export function upperFirst(text: string): string {
  return text.charAt(0).toUpperCase() + text.slice(1)
}

export function currentLine(status: AutoStatus): string {
  // The server adds the raw item id in brackets. The operator does not need it.
  if (status.message) {
    const text = status.message
      .replace(/\s*\(([a-z0-9]+-)+[a-z0-9]+\)/gi, '')
      .replace(/^([a-z0-9]+-){2,}[a-z0-9]+ failed\.?\s*Retry, skip or abort\.?$/i, 'A step did not finish.')
      .replace(/\b([a-z0-9]+-){2,}[a-z0-9]+\b/g, 'this step')
    return upperFirst(text)
  }
  const cur = status.current
  if (!cur) return ''
  if (cur.kind === 'sweep') return 'Measuring the panel curve'
  if (cur.kind === 'operator') return cur.description || 'Do the step, then press Continue.'
  return `Testing the ${cur.algorithm ?? 'algorithm'} method`
}
