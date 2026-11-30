import { describe, expect, it } from 'vitest'
import { labelOrDefault, manualLabel } from './manualLabel'

describe('manualLabel', () => {
  const at = new Date(2026, 10, 9, 7, 5)

  it('builds manual-YYYYMMDD-HHMM with zero padding', () => {
    expect(manualLabel(at)).toBe('manual-20261109-0705')
  })

  it('is safe for an id', () => {
    expect(manualLabel(at)).toMatch(/^[A-Za-z0-9_.-]+$/)
  })

  it('keeps what was typed and falls back when the field is empty', () => {
    expect(labelOrDefault('both flat', at)).toBe('both flat')
    expect(labelOrDefault('', at)).toBe('manual-20261109-0705')
    expect(labelOrDefault('   ', at)).toBe('manual-20261109-0705')
  })
})
