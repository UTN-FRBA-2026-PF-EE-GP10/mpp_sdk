import { describe, expect, it } from 'vitest'
import { blockAngles, parseAngles, parsePasses } from '@/lib/angles'

describe('angles', () => {
  it('parses a list of measured angles', () => {
    expect(parseAngles('88, 47')).toEqual([88, 47])
    expect(parseAngles('90 60,45')).toEqual([90, 60, 45])
    for (const bad of ['', '91', '45, 45', '4.5', '-1', '1,2,3,4,5,6,7']) {
      expect(parseAngles(bad)).toBeNull()
    }
    expect(parseAngles('88', 2)).toBeNull()
  })
  it('maps the typed angles to the blocks', () => {
    expect(blockAngles([90, 90, 45], [88, 47])).toEqual([88, 88, 47])
  })
  it('limits the passes', () => {
    expect(parsePasses('1')).toBe(1)
    expect(parsePasses('21')).toBeNull()
    expect(parsePasses('0')).toBeNull()
  })
})
