import { describe, expect, it } from 'vitest'
import type { AutoStatus } from './autoApi'
import { selectView, stepInfo, type SweepSnapshot } from './liveView'
import type { LiveRunState } from './runs'

const A = [{ v: 1, i: 0.5 }]
const B = [{ v: 2, i: 0.4 }]
const sweep = (s: Partial<SweepSnapshot> = {}): SweepSnapshot => ({
  active: false, partial: [], points: [], incomplete: false, demo: false, ...s,
})
const run = (r: Partial<LiveRunState> = {}) =>
  ({ status: 'done', samples: [{ t: 0, v: 1, i: 1, d: 0.5 }], reference_points: A, ...r }) as LiveRunState

describe('selectView', () => {
  it('draws the running algorithm over its own reference curve', () => {
    const view = selectView(sweep({ points: B }), run({ status: 'running' }), null)
    expect(view).toMatchObject({ kind: 'run', live: true, background: { points: A, source: 'run' } })
  })

  it('uses the last full sweep when the run has no reference', () => {
    const live = run({ status: 'running', reference_points: [] })
    expect(selectView(sweep({ points: B }), live, null)).toMatchObject({
      background: { points: B, source: 'last-sweep' },
    })
    expect(selectView(sweep(), live, null)).toMatchObject({ background: null })
    expect(selectView(sweep({ points: B, incomplete: true }), live, null)).toMatchObject({ background: null })
    expect(selectView(sweep({ points: B, demo: true }), live, null)).toMatchObject({ background: null })
  })

  it('draws an active sweep, also over an older finished run', () => {
    expect(selectView(sweep({ active: true }), run(), 'run')).toEqual({ kind: 'sweep', live: true })
  })

  it('shows the last result when nothing runs', () => {
    const s = sweep({ points: B })
    expect(selectView(s, run(), 'sweep')).toEqual({ kind: 'sweep', live: false })
    expect(selectView(s, run(), 'run')).toMatchObject({ kind: 'run', live: false })
    expect(selectView(s, run(), null)).toMatchObject({ kind: 'run', live: false })
    expect(selectView(s, run({ status: 'idle', samples: [] }), null)).toEqual({ kind: 'sweep', live: false })
    expect(selectView(sweep(), null, null)).toEqual({ kind: 'empty', live: false })
  })
})

describe('stepInfo', () => {
  const plan = [
    { id: 'a', kind: 'sweep' },
    { id: 'b', kind: 'run', algorithm: 'P&O' },
    { id: 'c', kind: 'run', algorithm: 'Fuzzy' },
  ]
  const status = { state: 'running', session_id: 's', item_index: 0, item_count: 3, current: { kind: 'sweep' } } as AutoStatus

  it('names the step now and the next open one', () => {
    expect(stepInfo(status, plan)).toEqual({
      now: 'Measuring the panel curve', position: '0 of 2 measurements', next: 'P&O',
    })
    expect(stepInfo({ ...status, results: { b: 'done' } }, plan)?.next).toBe('Fuzzy')
    expect(stepInfo({ ...status, item_index: 2 }, plan)?.next).toBeNull()
  })

  it('says nothing when no session runs', () => {
    expect(stepInfo(null, plan)).toBeNull()
    expect(stepInfo({ ...status, state: 'done' }, plan)).toBeNull()
  })
})
