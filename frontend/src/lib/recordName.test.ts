import { describe, expect, it } from 'vitest'
import { recordName } from './recordName'

describe('recordName', () => {
  it('shows the readable title when there is one', () => {
    const r = { label: '20261129-1423-2p-po-b45-d035-r2', title: 'Perturb & Observe, run 2 of 5' }
    expect(recordName(r)).toBe('Perturb & Observe, run 2 of 5')
  })

  it('falls back to the label for an old record', () => {
    expect(recordName({ label: 'my run' })).toBe('my run')
    expect(recordName({ label: 'my run', title: null })).toBe('my run')
    expect(recordName({ label: 'my run', title: '  ' })).toBe('my run')
  })

  it('falls back to the given text, such as the id', () => {
    expect(recordName({ label: '' }, 'a-b')).toBe('a-b')
    expect(recordName({ label: '' }, 'Untitled run')).toBe('Untitled run')
  })
})
