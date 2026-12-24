import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { MeasurementPage } from './MeasurementPage'
import * as autoApi from '@/lib/autoApi'
import * as api from '@/lib/api'
import { ApiError } from '@/lib/apiError'

vi.mock('@/lib/autoApi')
vi.mock('@/lib/api')

const KEY = 'mpp-measurement-session'
const session = { id: 's1', title: 'T', setup_items: [] }
const items = [
  { id: 'a', title: 'Place panel', how: 'Put it flat', expected: null, pass_criteria: 'Flat' },
  { id: 'b', title: 'Wire load', how: 'Connect R', expected: null, pass_criteria: 'Tight' },
]

beforeEach(() => {
  localStorage.clear()
  vi.mocked(autoApi.fetchAutoCurrent).mockReset()
  vi.mocked(autoApi.sendAutoAction).mockReset()
  vi.mocked(autoApi.fetchProtocols).mockResolvedValue([
    { id: 'single-panel', title: 'Single panel', run_count: 5, estimated_s: 1500, needs_lamp: false },
  ])
  vi.mocked(api.fetchLamp).mockRejectedValue(new Error('off'))
})
afterEach(() => {
  cleanup()
  vi.clearAllMocks()
  vi.mocked(autoApi.fetchAutoStatus).mockReset()
})

function resume(status: Partial<autoApi.AutoStatus>) {
  localStorage.setItem(KEY, 's1')
  vi.mocked(api.fetchSession).mockResolvedValue(session as never)
  vi.mocked(autoApi.fetchAutoStatus).mockResolvedValue({
    session_id: 's1',
    item_count: 4,
    counts: { done: 1, failed: 0, skipped: 0, pending: 3 },
    ...status,
  } as autoApi.AutoStatus)
}

describe('MeasurementPage recovery', () => {
  it('keeps the stored id after a server error and retries', async () => {
    localStorage.setItem(KEY, 's1')
    vi.mocked(api.fetchSession).mockResolvedValue(session as never)
    vi.mocked(autoApi.fetchAutoStatus)
      .mockRejectedValueOnce(new ApiError('GET: HTTP 503', 503, 'HTTP 503'))
      .mockResolvedValue({ state: 'running', session_id: 's1', item_count: 4 } as autoApi.AutoStatus)
    render(<MeasurementPage connected />)
    expect((await screen.findAllByText(/Lost the link to the workbench/)).length).toBeGreaterThan(0)
    expect(localStorage.getItem(KEY)).toBe('s1')
    expect(await screen.findByText('Measuring', {}, { timeout: 6000 })).toBeTruthy()
  })

  it('forgets the stored id on 404 only', async () => {
    localStorage.setItem(KEY, 'gone')
    vi.mocked(api.fetchSession).mockRejectedValue(new ApiError('x', 404, 'session not found'))
    vi.mocked(autoApi.fetchAutoStatus).mockRejectedValue(new ApiError('x', 404, 'session not found'))
    render(<MeasurementPage connected />)
    expect(await screen.findByText('What do you want to measure?')).toBeTruthy()
    expect(localStorage.getItem(KEY)).toBeNull()
  })

  it('offers Open it and Stop for a session found without a stored id', async () => {
    vi.mocked(autoApi.fetchAutoCurrent).mockResolvedValue({ session_id: 'other', state: 'running' })
    vi.mocked(autoApi.sendAutoAction).mockResolvedValue({ state: 'aborted', session_id: 'other' })
    render(<MeasurementPage connected />)
    expect(await screen.findByText('A session is running')).toBeTruthy()
    fireEvent.click(screen.getByRole('button', { name: 'Stop' }))
    fireEvent.click(screen.getByRole('button', { name: 'Yes, stop now' }))
    await waitFor(() => expect(autoApi.sendAutoAction).toHaveBeenCalledWith('other', 'abort'))
  })

  it('opens the running session when the stored id differs', async () => {
    resume({ state: 'done' })
    vi.mocked(autoApi.fetchAutoCurrent).mockResolvedValue({ session_id: 'other', state: 'paused' })
    render(<MeasurementPage connected />)
    fireEvent.click(await screen.findByRole('button', { name: 'Open it' }))
    await waitFor(() => expect(localStorage.getItem(KEY)).toBe('other'))
  })

  it('offers an unfinished session from the server when no id is stored', async () => {
    resume({ state: 'idle', results: { a: 'done', b: 'pending' } })
    localStorage.clear()
    vi.mocked(api.fetchSessions).mockResolvedValue([
      { id: 's0', title: 'Finished', created_at: '2026-01-02T00:00:00Z', auto: { done: 4, total: 4, complete: true } },
      { id: 's1', title: 'Half campaign', created_at: '2026-01-01T00:00:00Z', auto: { done: 1, total: 4, complete: false } },
    ] as never)
    render(<MeasurementPage connected />)
    expect(await screen.findByText(/Half campaign.*1 of 4 steps done/)).toBeTruthy()
    expect(screen.queryByText(/Finished,/)).toBeNull()
    fireEvent.click(screen.getByRole('button', { name: 'Open' }))
    expect(await screen.findByRole('button', { name: 'Resume' })).toBeTruthy()
    expect(localStorage.getItem(KEY)).toBe('s1')
  })

  it('shows Resume and the report for an idle session with results', async () => {
    resume({ state: 'idle', results: { a: 'done', b: 'pending' } })
    render(<MeasurementPage connected />)
    expect(await screen.findByRole('button', { name: 'Resume' })).toBeTruthy()
    expect(screen.getByRole('button', { name: /Get the report/ })).toBeTruthy()
  })

  it('shows the report for an idle session where everything ran', async () => {
    resume({ state: 'idle', results: { a: 'done', b: 'skipped' } })
    render(<MeasurementPage connected />)
    expect(await screen.findByRole('button', { name: /Download the report/ })).toBeTruthy()
  })

  it('shows Unknown state with a Stop button', async () => {
    resume({ state: 'zzz' as autoApi.AutoState })
    render(<MeasurementPage connected />)
    expect(await screen.findByText('Unknown state')).toBeTruthy()
    expect(screen.getByRole('button', { name: 'Stop' })).toBeTruthy()
  })

  it('copes with null fields', async () => {
    resume({ state: 'running', eta_s: null as never, current: null as never, counts: null as never })
    render(<MeasurementPage connected />)
    expect(await screen.findByText('Measuring')).toBeTruthy()
    expect(screen.getByText(/of 4 steps done/).textContent).toMatch(/^0 of 4/)
  })

  it.each(['paused', 'cooling', 'waiting_operator'] as const)('keeps polling in %s', async (state) => {
    resume({ state })
    render(<MeasurementPage connected />)
    await screen.findByRole('progressbar')
    await waitFor(
      () => expect(vi.mocked(autoApi.fetchAutoStatus).mock.calls.length).toBeGreaterThan(2),
      { timeout: 6000 },
    )
  })

  it('sends one Start for a double click', async () => {
    vi.mocked(autoApi.createProtocolSession).mockResolvedValue({ ...session, setup_items: items } as never)
    vi.mocked(autoApi.sendAutoAction).mockReturnValue(new Promise(() => {}))
    render(<MeasurementPage connected />)
    fireEvent.click(await screen.findByText('Single panel'))
    fireEvent.click(screen.getByLabelText('Use the lamp around each measurement'))
    fireEvent.click(screen.getByText('Next: check the bench'))
    await screen.findByText('Place panel')
    screen.getAllByRole('checkbox').forEach((c) => fireEvent.click(c))
    const start = screen.getByRole('button', { name: 'Start measuring' })
    fireEvent.click(start)
    fireEvent.click(start)
    expect(autoApi.sendAutoAction).toHaveBeenCalledTimes(1)
  })

  it('blocks Start for a lamp protocol until the dimmer is ready', async () => {
    vi.mocked(autoApi.fetchProtocols).mockResolvedValue([
      { id: 'dyn', title: 'Dynamic', run_count: 5, estimated_s: 1500, needs_lamp: true },
    ])
    vi.mocked(autoApi.createProtocolSession).mockResolvedValue({ ...session, setup_items: items } as never)
    // Only the setup form's read of the cap answers; the checklist polls keep failing.
    vi.mocked(api.fetchLamp).mockResolvedValueOnce({ max_power: 0.39 } as never)
    render(<MeasurementPage connected />)
    fireEvent.click(await screen.findByText('Dynamic'))
    fireEvent.click(screen.getByText('Next: check the bench'))
    await screen.findByText('Place panel')
    screen.getAllByRole('checkbox').forEach((c) => fireEvent.click(c))
    const start = screen.getByRole('button', { name: 'Start measuring' }) as HTMLButtonElement
    expect(start.disabled).toBe(true)
    expect(screen.getByText('Waiting for the lamp dimmer.')).toBeTruthy()
  })

  it('shows the dimmer reason when the lamp is not ready', async () => {
    vi.mocked(autoApi.fetchProtocols).mockResolvedValue([
      { id: 'dyn', title: 'Dynamic', run_count: 5, estimated_s: 1500, needs_lamp: true },
    ])
    vi.mocked(api.fetchLamp).mockResolvedValue({
      available: false,
      link_ok: false,
      tripped: false,
      error: 'Dimmer link is down',
      max_power: 0.39,
    } as never)
    vi.mocked(autoApi.createProtocolSession).mockResolvedValue({ ...session, setup_items: items } as never)
    render(<MeasurementPage connected />)
    fireEvent.click(await screen.findByText('Dynamic'))
    fireEvent.click(screen.getByText('Next: check the bench'))
    await screen.findByText('Place panel')
    screen.getAllByRole('checkbox').forEach((c) => fireEvent.click(c))
    expect(await screen.findByText('Dimmer link is down')).toBeTruthy()
  })

  it.each(['', '0', '150', 'abc'])('rejects lamp power "%s"', async (text) => {
    vi.mocked(autoApi.fetchProtocols).mockResolvedValue([
      { id: 'dyn', title: 'Dynamic', run_count: 5, estimated_s: 1500, needs_lamp: true },
    ])
    render(<MeasurementPage connected />)
    fireEvent.click(await screen.findByText('Dynamic'))
    const input = screen.getByLabelText(/Lamp power/) as HTMLInputElement
    fireEvent.change(input, { target: { value: text } })
    expect(screen.getByText('Lamp power: enter 1 to 100 percent')).toBeTruthy()
    expect((screen.getByText('Next: check the bench').closest('button') as HTMLButtonElement).disabled).toBe(true)
  })

  it('takes the lamp default and maximum from the server cap', async () => {
    vi.mocked(autoApi.fetchProtocols).mockResolvedValue([
      { id: 'dyn', title: 'Dynamic', run_count: 5, estimated_s: 1500, needs_lamp: true },
    ])
    vi.mocked(api.fetchLamp).mockResolvedValue({ max_power: 0.39 } as never)
    render(<MeasurementPage connected />)
    fireEvent.click(await screen.findByText('Dynamic'))
    const input = screen.getByLabelText(/Lamp power/) as HTMLInputElement
    await waitFor(() => expect(input.value).toBe('39'))
    expect(input.max).toBe('39')
    fireEvent.change(input, { target: { value: '40' } })
    expect(screen.getByText('Lamp power: enter 1 to 39 percent')).toBeTruthy()
    expect((screen.getByText('Next: check the bench').closest('button') as HTMLButtonElement).disabled).toBe(true)
  })

  it('leaves the lamp field empty when the server cap cannot be read', async () => {
    vi.mocked(autoApi.fetchProtocols).mockResolvedValue([
      { id: 'dyn', title: 'Dynamic', run_count: 5, estimated_s: 1500, needs_lamp: true },
    ])
    vi.mocked(api.fetchLamp).mockRejectedValue(new Error('offline'))
    render(<MeasurementPage connected />)
    fireEvent.click(await screen.findByText('Dynamic'))
    await waitFor(() => expect(api.fetchLamp).toHaveBeenCalled())
    expect((screen.getByLabelText(/Lamp power/) as HTMLInputElement).value).toBe('')
    expect((screen.getByText('Next: check the bench').closest('button') as HTMLButtonElement).disabled).toBe(true)
  })

  it('pauses polling in a hidden tab and refreshes once when visible', async () => {
    resume({ state: 'running' })
    render(<MeasurementPage connected />)
    await screen.findByRole('progressbar')
    const hide = (v: 'hidden' | 'visible') => {
      Object.defineProperty(document, 'visibilityState', { configurable: true, value: v })
      document.dispatchEvent(new Event('visibilitychange'))
    }
    hide('hidden')
    await new Promise((r) => setTimeout(r, 50))
    const calls = vi.mocked(autoApi.fetchAutoStatus).mock.calls.length
    await new Promise((r) => setTimeout(r, 2500))
    expect(vi.mocked(autoApi.fetchAutoStatus).mock.calls.length).toBe(calls)
    hide('visible')
    await waitFor(() => expect(vi.mocked(autoApi.fetchAutoStatus).mock.calls.length).toBe(calls + 1))
  })

  it('shows the time with the lamp for a lamp protocol', async () => {
    vi.mocked(autoApi.fetchProtocols).mockResolvedValue([
      { id: 'dyn', title: 'Dynamic', run_count: 5, estimated_s: 1200, estimated_s_with_lamp: 3600, needs_lamp: true },
      { id: 'one', title: 'One', run_count: 5, estimated_s: 1200, estimated_s_with_lamp: 3600, needs_lamp: false },
    ])
    render(<MeasurementPage connected />)
    // The lamp is on by default, so both estimates include it.
    expect(await screen.findAllByText(/5 measurements, about 60 min with the lamp/)).toHaveLength(2)
    fireEvent.click(screen.getByText('One'))
    fireEvent.click(screen.getByLabelText('Use the lamp around each measurement'))
    expect(screen.getByText(/5 measurements, about 20 min$/)).toBeTruthy()
  })
})
