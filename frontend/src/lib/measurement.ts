// Plain-English helpers of the Measurement page. No React here.

import type { AutoState, AutoStatus, SetupItem } from '@/lib/autoApi'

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
    case 'idle':
      return 'Ready'
    default:
      return 'Unknown state'
  }
}

/** Share of the measurements that are finished, 0 to 1. */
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

/** Server messages start in lower case here and there. */
export function upperFirst(text: string): string {
  return text.charAt(0).toUpperCase() + text.slice(1)
}

/** A server text, or null when it is empty or the literal None. */
export function usableText(text: string | null | undefined): string | null {
  const t = typeof text === 'string' ? text.trim() : ''
  return t === '' || /^none$/i.test(t) || /^null$/i.test(t) ? null : t
}

/** Short line about what is measured now. */
export function currentLine(status: AutoStatus): string {
  if (status.state === 'aborted') return 'This session stopped before it finished.'
  // The server adds the raw item id in brackets. The operator does not need it.
  // The cooling card already shows the time left.
  const message = status.state === 'cooling' ? null : usableText(status.message)
  if (message) {
    const text = message
      .replace(/\s*\(([a-z0-9]+-)+[a-z0-9]+\)/gi, '')
      .replace(/^(item\s+)?([a-z0-9]+-){2,}[a-z0-9]+ failed\.?\s*Retry, skip or abort\.?$/i, 'A measurement did not finish.')
      .replace(/^item\s+/i, '')
      .replace(/\b([a-z0-9]+-){2,}[a-z0-9]+\b/g, 'this measurement')
    return upperFirst(text)
  }
  const cur = status.current
  if (!cur) return ''
  if (cur.kind === 'sweep') return 'Measuring the panel curve'
  if (cur.kind === 'operator') return cur.description || 'Do the step, then press Continue.'
  return `Testing the ${cur.algorithm ?? 'algorithm'} method`
}

const DAY_S = 24 * 3600

/** Time left, or null when the server value is not usable. */
export function formatEta(seconds: number | undefined | null): string | null {
  if (typeof seconds !== 'number' || !Number.isFinite(seconds) || seconds < 0) return null
  if (seconds > DAY_S) return 'More than a day'
  const s = Math.round(seconds)
  if (s >= 3600) return `About ${Math.floor(s / 3600)} h ${Math.floor((s % 3600) / 60)} min left`
  if (s >= 60) return `About ${Math.floor(s / 60)} min ${s % 60} s left`
  return `About ${s} s left`
}

export const KNOWN_STATES: readonly string[] = [
  'idle',
  'running',
  'waiting_operator',
  'paused',
  'cooling',
  'done',
  'aborted',
  'failed',
]

/** Setup items the operator sees. The lamp items only matter for a lamp protocol. */
export function plainSetupItems(items: SetupItem[], needsLamp: boolean): SetupItem[] {
  return items
    .filter((i) => needsLamp || !['dimmer-safety', 'lamp', 'light-calibration'].includes(i.id))
    .map((i) => ({
      ...i,
      title: i.title === 'ADC range' ? 'Voltage range' : i.title,
      how: i.how.replace(/\bADC\b/g, 'voltage input'),
      pass_criteria: i.pass_criteria
        .replace('You read hardware/dimmer/README.md.', 'You read the dimmer safety page in the docs.')
        .replace('The PICO connected pill is shown.', 'The page shows that the board is connected.'),
    }))
}
