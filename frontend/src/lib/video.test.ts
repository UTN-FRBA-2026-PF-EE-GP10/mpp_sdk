import { afterEach, describe, expect, it } from 'vitest'
import { formatBytes, isMetered, MultipartParser, readChoice, startsPaused, writeChoice } from './video'

afterEach(() => localStorage.clear())

describe('startsPaused', () => {
  it('is paused on every metered link, whatever the stored choice', () => {
    const links = [
      { type: 'cellular' }, { saveData: true },
      { effectiveType: 'slow-2g' }, { effectiveType: '2g' }, { effectiveType: '3g' },
    ]
    for (const link of links) {
      expect(isMetered(link)).toBe(true)
      expect(startsPaused(link, 'play')).toBe(true)
    }
  })

  it('follows the stored choice on a good link', () => {
    const wifi = { type: 'wifi', effectiveType: '4g', saveData: false }
    expect(startsPaused(wifi, null)).toBe(false)
    expect(startsPaused(wifi, 'pause')).toBe(true)
  })

  it('needs a choice when the browser does not tell the link', () => {
    expect(startsPaused(undefined, null)).toBe(true)
    expect(startsPaused(undefined, 'play')).toBe(false)
  })
})

it('stores the choice', () => {
  expect(readChoice()).toBeNull()
  writeChoice('play')
  expect(readChoice()).toBe('play')
})

it('formats a data amount', () => {
  expect(formatBytes(25_400)).toBe('25 kB')
  expect(formatBytes(3_210_000)).toBe('3.2 MB')
})

it('splits the stream into pictures at any chunk size', () => {
  const part = (s: string) => `--frame\r\nContent-Type: image/jpeg\r\nContent-Length: ${s.length}\r\n\r\n${s}\r\n`
  const bytes = new TextEncoder().encode(part('one\r\n\r\nx') + part('two'))
  const parser = new MultipartParser()
  const out: string[] = []
  for (let i = 0; i < bytes.length; i += 5) {
    for (const f of parser.feed(bytes.subarray(i, i + 5))) out.push(new TextDecoder().decode(f))
  }
  expect(out).toEqual(['one\r\n\r\nx', 'two'])
})
