import { afterEach, describe, expect, it, vi } from 'vitest'
import { fetchSessionReport, sendAutoAction } from './autoApi'

afterEach(() => vi.unstubAllGlobals())

function stubFetch(status: number, body: unknown) {
  const fn = vi.fn().mockResolvedValue(
    new Response(JSON.stringify(body), {
      status,
      headers: { 'Content-Type': 'application/json' },
    }),
  )
  vi.stubGlobal('fetch', fn)
  return fn
}

describe('autoApi', () => {
  it('posts the action to the session', async () => {
    const fn = stubFetch(200, { state: 'running', session_id: 's1' })
    const status = await sendAutoAction('s1', 'continue')
    expect(status.state).toBe('running')
    expect(fn).toHaveBeenCalledWith('/api/sessions/s1/auto/continue', { method: 'POST' })
  })

  it('maps a 409 detail to an error message', async () => {
    stubFetch(409, { detail: 'not waiting' })
    await expect(sendAutoAction('s1', 'continue')).rejects.toThrow(/not waiting/)
  })

  it('carries the install hint of a 503 report', async () => {
    stubFetch(503, { detail: 'Install TeX to build the report' })
    await expect(fetchSessionReport('s1')).rejects.toThrow(/Install TeX/)
  })
})
