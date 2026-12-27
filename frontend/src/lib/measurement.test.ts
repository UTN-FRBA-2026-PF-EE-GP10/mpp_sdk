import { describe, expect, it } from 'vitest'
import { currentLine, formatEstimate, stepFor } from './measurement'

describe('formatEstimate', () => {
  it('rounds to a plain phrase', () => {
    expect(formatEstimate(0)).toBe('a few seconds')
    expect(formatEstimate(60)).toBe('about 1 min')
    expect(formatEstimate(23 * 60)).toBe('about 25 min')
    expect(formatEstimate(3 * 3600)).toBe('about 3.0 h')
  })
})

describe('stepFor', () => {
  it('maps the runner state to the three steps', () => {
    expect(stepFor(null)).toBe(1)
    expect(stepFor('idle')).toBe(1)
    expect(stepFor('running')).toBe(2)
    expect(stepFor('paused')).toBe(2)
    expect(stepFor('aborted')).toBe(2)
    expect(stepFor('done')).toBe(3)
  })
})

describe('currentLine', () => {
  it('hides the raw item id', () => {
    expect(
      currentLine({
        state: 'running',
        session_id: 's',
        message: 'Measuring a reference curve (sweep-single-before)',
      }),
    ).toBe('Measuring a reference curve')
  })

  it('prefers the server message', () => {
    expect(currentLine({ state: 'running', session_id: 's', message: 'Measuring P&O' })).toBe(
      'Measuring P&O',
    )
  })

  it('hides the server message on the cooling card', () => {
    expect(
      currentLine({ state: 'cooling', session_id: 's', message: 'Lamp cooling down, about 0 s left.' }),
    ).toBe('')
  })

  it('ignores an empty or None message', () => {
    for (const message of ['', '  ', 'None', null]) {
      expect(currentLine({ state: 'paused', session_id: 's', message } as never)).toBe('')
    }
  })
})
