import { describe, expect, it } from 'vitest'
import { currentLine, formatEta, operatorSetupItems } from './measurement'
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

describe('operatorSetupItems', () => {
  const item = (id: string, kind?: 'auto' | 'fact' | 'remind' | 'safety') => ({
    id, kind, title: id, how: '', expected: null, pass_criteria: '',
  })
  const items = [item('adc-range', 'auto'), item('clean', 'fact'), item('wiring', 'remind'), item('dimmer-safety', 'safety')]
  it('leaves out what the server reads and what the form asks', () => {
    const { safety, reminders } = operatorSetupItems(items, true)
    expect(safety.map((i) => i.id)).toEqual(['dimmer-safety'])
    expect(reminders.map((i) => i.id)).toEqual(['wiring'])
  })
  it('has no safety line without a lamp', () => {
    expect(operatorSetupItems(items, false).safety).toEqual([])
  })
  it('keeps the safety line of an older server that sends no kind', () => {
    expect(operatorSetupItems([item('dimmer-safety')], true).safety).toHaveLength(1)
  })
})
