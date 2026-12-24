import { describe, expect, it } from 'vitest'
import { currentLine, formatEta, plainSetupItems } from './measurement'
import type { AutoStatus } from './autoApi'

describe('formatEta', () => {
  it('formats the time left and rejects bad values', () => {
    expect(formatEta(90)).toBe('About 1 min 30 s left')
    expect(formatEta(86401)).toBe('More than a day')
    expect(formatEta(-1)).toBeNull()
    expect(formatEta(Number.NaN)).toBeNull()
    expect(formatEta(null)).toBeNull()
  })
})

describe('currentLine', () => {
  it('never prints an item id', () => {
    const status = { state: 'paused', message: 'item sweep-single-before failed. Retry, skip or abort.' }
    expect(currentLine(status as AutoStatus)).toBe('A measurement did not finish.')
  })
})

describe('currentLine for a stopped session', () => {
  it('ignores the raw server message', () => {
    const status = { state: 'aborted', message: 'Measuring None (item 1 of 22)' }
    expect(currentLine(status as AutoStatus)).toBe('This session stopped before it finished.')
  })
})

describe('plainSetupItems', () => {
  const items = [
    { id: 'dimmer-safety', title: 'Dimmer safety', how: '', expected: null, pass_criteria: '' },
    {
      id: 'adc',
      title: 'ADC range',
      how: 'Check the ADC.',
      expected: null,
      pass_criteria: 'The PICO connected pill is shown.',
    },
  ]
  it('hides lamp items without a lamp and uses plain words', () => {
    const plain = plainSetupItems(items, false)
    expect(plain.map((i) => i.id)).toEqual(['adc'])
    expect(plain[0].title).toBe('Voltage range')
    expect(plain[0].pass_criteria).not.toContain('PICO')
    expect(plain[0].how).not.toContain('ADC')
  })
  it('keeps lamp items for a lamp protocol', () => {
    expect(plainSetupItems(items, true)).toHaveLength(2)
  })
})
