import { act, cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { MeasurementPage } from './MeasurementPage'
import * as autoApi from '@/lib/autoApi'
import * as api from '@/lib/api'

vi.mock('@/lib/autoApi')
vi.mock('@/lib/api')

const session = { id: 's1', title: 'T', fields: {}, setup_items: [] }
const items = [
  { id: 'a', title: 'Place panel', how: 'Put it flat', expected: null, pass_criteria: 'Flat' },
  { id: 'b', title: 'Wire load', how: 'Connect R', expected: null, pass_criteria: 'Tight' },
]

beforeEach(() => {
  localStorage.clear()
  sessionStorage.clear()
  vi.mocked(autoApi.fetchProtocols).mockResolvedValue([
    { id: 'single-panel', title: 'Single panel', run_count: 5, estimated_s: 1500, needs_lamp: false },
  ])
  vi.mocked(api.fetchLamp).mockRejectedValue(new Error('off'))
  vi.mocked(api.fetchLiveSweep).mockReturnValue(new Promise(() => {}))
  vi.mocked(api.fetchLiveRun).mockReturnValue(new Promise(() => {}))
})
afterEach(() => {
  cleanup()
  vi.clearAllMocks()
})

function resume(status: Partial<autoApi.AutoStatus>) {
  localStorage.setItem('mpp-measurement-session', 's1')
  vi.mocked(api.fetchSession).mockResolvedValue(session as never)
  vi.mocked(autoApi.fetchAutoStatus).mockResolvedValue({
    session_id: 's1',
    item_count: 4,
    counts: { done: 1, failed: 0, skipped: 0, pending: 3 },
    ...status,
  } as autoApi.AutoStatus)
}

describe('MeasurementPage setup', () => {
  async function toChecklist(connected: boolean) {
    vi.mocked(autoApi.createProtocolSession).mockResolvedValue({
      ...session,
      setup_items: items,
    } as never)
    render(<MeasurementPage connected={connected} />)
    fireEvent.click(await screen.findByText('Single panel'))
    fireEvent.click(screen.getByLabelText('Use the lamp around each measurement'))
    fireEvent.click(screen.getByText('Next: check the bench'))
    await screen.findByText('Before you start')
  }

  const startButton = () =>
    screen.getByRole('button', { name: 'Start measuring' }) as HTMLButtonElement

  it('needs no tick without a lamp', async () => {
    await toChecklist(true)
    expect(screen.queryAllByRole('checkbox')).toHaveLength(0)
    expect(startButton().disabled).toBe(false)
  })

  it('waits for the Pico', async () => {
    await toChecklist(false)
    expect(startButton().disabled).toBe(true)
    expect(screen.getByText('The board is not connected. Power it and plug in the probe.')).toBeTruthy()
  })

  it('reuses the session it did not start after Back and Next', async () => {
    vi.mocked(api.fetchSession).mockResolvedValue(session as never)
    await toChecklist(true)
    fireEvent.click(screen.getByText('Back'))
    fireEvent.click(await screen.findByText('Single panel'))
    fireEvent.click(screen.getByLabelText('Use the lamp around each measurement'))
    fireEvent.click(screen.getByText('Next: check the bench'))
    await screen.findByText('Before you start')
    expect(autoApi.createProtocolSession).toHaveBeenCalledTimes(1)
  })

  it('asks before it starts with another ADC range', async () => {
    vi.mocked(autoApi.fetchSetupChecks).mockResolvedValue({
      auto: [
        { id: 'adc-range', title: 'Range', status: 'warn', value: 'Low', source: 's', note: null, confirm: 'Start anyway?' },
      ],
      operator: [],
      last: null,
    })
    const ask = vi.spyOn(window, 'confirm').mockReturnValue(false)
    await toChecklist(true)
    await screen.findByText('Range:')
    fireEvent.click(startButton())
    expect(ask).toHaveBeenCalledWith('Start anyway?')
    expect(autoApi.sendAutoAction).not.toHaveBeenCalled()
    ask.mockRestore()
  })

  async function withLamp(record: object) {
    vi.mocked(autoApi.fetchProtocols).mockResolvedValue([
      { id: 'single-panel', title: 'Single panel', run_count: 5, estimated_s: 1500, needs_lamp: true },
    ])
    vi.mocked(api.fetchLamp).mockResolvedValue({
      available: true, link_ok: true, mains: true, tripped: false, max_power: 0.98,
    } as never)
    vi.mocked(autoApi.createProtocolSession).mockResolvedValue({
      ...session,
      setup_items: [
        ...items,
        { id: 'dimmer-safety', kind: 'safety', title: 'Dimmer safety', how: 'Keep away.', expected: null, pass_criteria: '' },
      ],
      ...record,
    } as never)
    render(<MeasurementPage connected />)
    fireEvent.click(await screen.findByText('Single panel'))
    fireEvent.click(screen.getByText('Next: check the bench'))
    await screen.findByText('Before you start')
  }

  it('keeps Start disabled until the lamp safety line is confirmed', async () => {
    await withLamp({})
    expect(await screen.findByText('Confirm the safety line above.')).toBeTruthy()
    expect(startButton().disabled).toBe(true)
    fireEvent.click(screen.getByRole('checkbox'))
    expect(startButton().disabled).toBe(false)
  })

  it('shows the facts stored in this session, not those of an older one', async () => {
    vi.mocked(autoApi.fetchSetupChecks).mockResolvedValue({
      auto: [], operator: [], last: { fields: { panel_a: 'Old A', lamp_position: 'mark 2' }, distance_cm: 40 },
    })
    vi.mocked(api.patchSession).mockResolvedValue({} as never)
    vi.mocked(autoApi.sendAutoAction).mockResolvedValue({ state: 'running', session_id: 's1' })
    await withLamp({ fields: { panel_a: 'Saved A', lamp_position: '', panels_cleaned: '' } })
    await waitFor(() => expect(autoApi.fetchSetupChecks).toHaveBeenCalled())
    await act(async () => {})
    expect(screen.getByDisplayValue('Saved A')).toBeTruthy()
    expect(screen.queryByDisplayValue('Old A')).toBeNull()
    fireEvent.change(screen.getByLabelText(/Lamp position/), { target: { value: 'mark 3' } })
    fireEvent.click(screen.getByLabelText(/Dimmer safety/))
    fireEvent.click(startButton())
    await waitFor(() => expect(autoApi.sendAutoAction).toHaveBeenCalledWith('s1', 'start'))
    expect(api.patchSession).toHaveBeenCalledWith('s1', { fields: { lamp_position: 'mark 3' } })
  })

  it('says why Start is disabled when the lamp dimmer has no mains', async () => {
    vi.mocked(autoApi.fetchProtocols).mockResolvedValue([
      { id: 'single-panel', title: 'Single panel', run_count: 5, estimated_s: 1500, needs_lamp: true },
    ])
    vi.mocked(api.fetchLamp).mockResolvedValue({ available: true, link_ok: true, mains: false, max_power: 0.98 } as never)
    vi.mocked(autoApi.createProtocolSession).mockResolvedValue({ ...session, setup_items: items } as never)
    render(<MeasurementPage connected />)
    fireEvent.click(await screen.findByText('Single panel'))
    fireEvent.click(screen.getByText('Next: check the bench'))
    expect(await screen.findByText('The lamp dimmer has no mains power. Plug it in.')).toBeTruthy()
  })
})

describe('MeasurementPage automatic checks', () => {
  it('shows a wrong voltage range but does not block the start', async () => {
    vi.mocked(autoApi.fetchSetupChecks).mockResolvedValue({
      auto: [
        { id: 'adc-range', title: 'ADC range', status: 'warn', value: 'Low', source: 'set', note: 'This measurement needs Mid.' },
      ],
      operator: [],
      last: null,
    })
    vi.mocked(autoApi.createProtocolSession).mockResolvedValue({ ...session, setup_items: items } as never)
    render(<MeasurementPage connected />)
    fireEvent.click(await screen.findByText('Single panel'))
    fireEvent.click(screen.getByLabelText('Use the lamp around each measurement'))
    fireEvent.click(screen.getByText('Next: check the bench'))
    expect(await screen.findByText('This measurement needs Mid.')).toBeTruthy()
    expect((screen.getByRole('button', { name: 'Start measuring' }) as HTMLButtonElement).disabled).toBe(false)
  })

  it('shows the second peak of a reference curve while it measures', async () => {
    resume({ state: 'running' })
    vi.mocked(autoApi.fetchLightCheck).mockResolvedValue({
      status: 'warn',
      levels: [
        { b_angle: 90, lamp_power: 0.59, curve_id: 'c', peaks: 2, voc: 38, isc: 0.12, p_max: 3.1, note: 'Second power peak at 90 degrees.' },
      ],
    })
    render(<MeasurementPage connected />)
    expect(await screen.findByText('Second power peak at 90 degrees.')).toBeTruthy()
    expect(screen.getByText(/2 peaks, Voc 38.0 V/)).toBeTruthy()
  })
})

describe('MeasurementPage start and progress', () => {
  it('shows the rehearsal and comparison cards first and preselects none', async () => {
    vi.mocked(autoApi.fetchProtocols).mockResolvedValue([
      { id: 'rehearsal', title: 'Short check', run_count: 14, estimated_s: 920, needs_lamp: true },
      { id: 'comparison', title: 'Hour at 90', run_count: 40, estimated_s: 3200, needs_lamp: true },
      { id: 'comparison-two-peaks-first', title: 'Hour at 57', run_count: 40, estimated_s: 3200, needs_lamp: true },
      { id: 'comparison-recall-two-peaks-first', title: 'Hour and recall', run_count: 54, estimated_s: 4500, needs_lamp: true },
      { id: 'recall', title: 'Recall only', run_count: 14, estimated_s: 1200, needs_lamp: true },
      { id: 'two-panel-angles-passes', title: 'All angles', run_count: 150, estimated_s: 13000, needs_lamp: true },
    ])
    render(<MeasurementPage connected />)
    for (const name of [/Short check/, /Hour at 90/, /Hour at 57/, /Hour and recall/, /Recall only/]) {
      const main = await screen.findByRole('button', { name })
      expect(main.getAttribute('aria-pressed')).toBe('false')
      expect(main.closest('details')).toBeNull()
    }
    expect(screen.getByText('Pick by the angle panel B is at now.')).toBeTruthy()
    expect(screen.getByText('All angles').closest('details')?.open).toBe(false)
    expect((screen.getByText('Next: check the bench').closest('button') as HTMLButtonElement).disabled).toBe(true)
  })

  it('counts measurement runs, not reference curves', async () => {
    resume({ state: 'running', eta_s: 13200, results: { sweep: 'done', r1: 'done', r2: 'running' } })
    const plan = { items: [{ id: 'sweep', kind: 'sweep' }, { id: 'r1', kind: 'run' }, { id: 'r2', kind: 'run' }] }
    vi.mocked(api.fetchSession).mockResolvedValue({ ...session, plan } as never)
    render(<MeasurementPage connected />)
    expect((await screen.findByText(/of 2 measurements, about 3 h 40 min left/)).textContent).toMatch(/^1 of 2/)
  })
})

describe('MeasurementPage states', () => {
  it('asks the operator and sends Continue', async () => {
    resume({ state: 'waiting_operator', message: 'Set panel B to 45 degrees' })
    vi.mocked(autoApi.sendAutoAction).mockResolvedValue({ state: 'running', session_id: 's1' })
    render(<MeasurementPage connected />)
    await screen.findByText('Set panel B to 45 degrees')
    fireEvent.click(screen.getByRole('button', { name: 'Continue' }))
    await waitFor(() => expect(autoApi.sendAutoAction).toHaveBeenCalledWith('s1', 'continue'))
  })

  it('offers retry, skip and a confirmed stop when paused', async () => {
    resume({ state: 'paused', last_error: 'Link lost', message: 'Run 2 failed' })
    vi.mocked(autoApi.sendAutoAction).mockResolvedValue({ state: 'aborted', session_id: 's1' })
    render(<MeasurementPage connected />)
    await screen.findByText(/Link lost/)
    expect(screen.getByRole('button', { name: 'Try again' })).toBeTruthy()
    expect(screen.getByRole('button', { name: 'Skip it' })).toBeTruthy()
    fireEvent.click(screen.getByRole('button', { name: 'Stop' }))
    expect(autoApi.sendAutoAction).not.toHaveBeenCalled()
    fireEvent.click(screen.getByRole('button', { name: 'Yes, stop now' }))
    await waitFor(() => expect(autoApi.sendAutoAction).toHaveBeenCalledWith('s1', 'abort'))
  })

  it('explains an aborted session and offers a new one', async () => {
    resume({ state: 'aborted' })
    render(<MeasurementPage connected />)
    expect(await screen.findByText('Stopped')).toBeTruthy()
    fireEvent.click(screen.getByRole('button', { name: 'New session' }))
    expect(await screen.findByText('What do you want to measure?')).toBeTruthy()
    expect(localStorage.getItem('mpp-measurement-session')).toBeNull()
  })

  it('shows the install hint when the PDF cannot be built', async () => {
    resume({ state: 'done' })
    vi.mocked(autoApi.fetchSessionReport).mockRejectedValue(new Error('Install TeX first'))
    render(<MeasurementPage connected />)
    fireEvent.click(await screen.findByRole('button', { name: /Download the report/ }))
    expect((await screen.findByRole('alert')).textContent).toContain('Install TeX first')
  })

  it('offers the scrubbed data bundle next to the PDF and shows its error', async () => {
    resume({ state: 'done' })
    vi.mocked(autoApi.fetchSessionBundle).mockRejectedValue(new Error('README.md: abs-path'))
    render(<MeasurementPage connected />)
    expect(await screen.findByText(/Read every file before you commit/)).toBeTruthy()
    fireEvent.click(await screen.findByRole('button', { name: /Download the data \(scrubbed\)/ }))
    expect((await screen.findByRole('alert')).textContent).toContain('README.md: abs-path')
    expect(autoApi.fetchSessionBundle).toHaveBeenCalledWith('s1')
    expect(autoApi.fetchSessionReport).not.toHaveBeenCalled()
  })
})

describe('MeasurementPage lamp and distance', () => {
  async function createSingle(before: () => void) {
    vi.mocked(autoApi.createProtocolSession).mockResolvedValue({ ...session, setup_items: items } as never)
    render(<MeasurementPage connected />)
    fireEvent.click(await screen.findByText('Single panel'))
    before()
    fireEvent.click(screen.getByText('Next: check the bench'))
    await screen.findByText('Before you start')
    return vi.mocked(autoApi.createProtocolSession).mock.calls[0][0]
  }

  it('uses the lamp at 130 degrees by default', async () => {
    const body = await createSingle(() => {})
    expect(body.lamp).toEqual({ alpha_deg: 130 })
    expect(body.distance_cm).toBeUndefined()
    expect(screen.getByText('Waiting for the lamp dimmer.')).toBeTruthy()
  })

  it('keeps 39 percent as the default for a dynamic preset, below the server cap', async () => {
    vi.mocked(autoApi.fetchProtocols).mockResolvedValue([
      { id: 'two-panel-dynamic', title: 'Dynamic', run_count: 5, estimated_s: 1500, needs_lamp: true },
    ])
    vi.mocked(api.fetchLamp).mockResolvedValue({ max_power: 0.97116 } as never)
    vi.mocked(autoApi.createProtocolSession).mockResolvedValue({ ...session, setup_items: items } as never)
    render(<MeasurementPage connected />)
    fireEvent.click(await screen.findByText('Dynamic'))
    await waitFor(() => expect((screen.getByLabelText(/Lamp power/) as HTMLInputElement).value).toBe('39'))
    fireEvent.click(screen.getByText('Next: check the bench'))
    await screen.findByText('Before you start')
    expect(vi.mocked(autoApi.createProtocolSession).mock.calls[0][0].lamp).toEqual({ power: 0.39 })
  })

  it('sends the typed power and the distance', async () => {
    const body = await createSingle(() => {
      fireEvent.change(screen.getByLabelText(/Lamp power/), { target: { value: '30' } })
      fireEvent.change(screen.getByLabelText(/Lamp to panel distance/), { target: { value: '45' } })
    })
    expect(body.lamp).toEqual({ power: 0.3 })
    expect(body.distance_cm).toBe(45)
  })

  it('sends no lamp when it is switched off', async () => {
    const body = await createSingle(() =>
      fireEvent.click(screen.getByLabelText('Use the lamp around each measurement')),
    )
    expect(body.lamp).toBeUndefined()
  })
})

describe('MeasurementPage angle campaign', () => {
  const campaign = {
    id: 'two-panel-angles-passes',
    title: 'All angles',
    run_count: 150,
    estimated_s: 13000,
    needs_lamp: true,
    lamp_power: 0.59,
    block_angles: [90, 60, 45],
    by_angle: true,
    passes: 10,
  }

  it('defaults to the board level, warns above it and sends the typed angles and passes', async () => {
    vi.mocked(autoApi.fetchProtocols).mockResolvedValue([campaign])
    vi.mocked(api.fetchLamp).mockResolvedValue({ max_power: 0.97116 } as never)
    vi.mocked(autoApi.fetchPlanEstimate).mockResolvedValue({ run_count: 10, sweep_count: 4, estimated_s: 900 })
    vi.mocked(autoApi.createProtocolSession).mockResolvedValue({ ...session, setup_items: items } as never)
    render(<MeasurementPage connected />)
    fireEvent.click(await screen.findByText('All angles'))
    await waitFor(() => expect((screen.getByLabelText(/Lamp power/) as HTMLInputElement).value).toBe('59'))
    expect(screen.queryByRole('alert')).toBeNull()
    fireEvent.change(screen.getByLabelText(/Lamp power/), { target: { value: '97' } })
    expect(screen.getByRole('alert').textContent).toContain('above the board and')
    for (const a of ['90', '60', '45']) fireEvent.click(screen.getByLabelText(`Remove ${a} degrees`))
    for (const a of ['88', '47']) {
      fireEvent.change(screen.getByLabelText('Add panel B angle'), { target: { value: 'other' } })
      fireEvent.change(screen.getByLabelText(/other angle/), { target: { value: a } })
      fireEvent.click(screen.getByText('Add'))
    }
    fireEvent.change(screen.getByLabelText('Passes'), { target: { value: '1' } })
    expect(await screen.findByText(/10 measurements and\s+4 reference curves/)).toBeTruthy()
    fireEvent.click(screen.getByText('Next: check the bench'))
    await screen.findByText('Before you start')
    expect(vi.mocked(autoApi.createProtocolSession).mock.calls[0][0]).toMatchObject({
      b_angles: [88, 47],
      passes: 1,
      lamp: { power: 0.97 },
    })
  })

  it('asks for the lamp power of a dimmed campaign, and fixes the angle of a baseline one', async () => {
    vi.mocked(autoApi.fetchProtocols).mockResolvedValue([campaign])
    vi.mocked(api.fetchLamp).mockResolvedValue({ max_power: 0.97116 } as never)
    vi.mocked(autoApi.fetchPlanEstimate).mockResolvedValue({ run_count: 10, sweep_count: 4, estimated_s: 900 })
    vi.mocked(autoApi.createProtocolSession).mockResolvedValue({ ...session, setup_items: items } as never)
    render(<MeasurementPage connected />)
    const type = await screen.findByLabelText(/^Type/)
    fireEvent.change(type, { target: { value: 'baseline' } })
    expect(screen.queryByLabelText('Add panel B angle')).toBeNull()
    await waitFor(() =>
      expect(vi.mocked(autoApi.fetchPlanEstimate).mock.lastCall?.[1].b_angles).toEqual([90]),
    )
    fireEvent.change(type, { target: { value: 'dimmed' } })
    const power = screen.getByLabelText(/Lamp power/) as HTMLInputElement
    expect(power.value).toBe('')
    expect((screen.getByText('Next: check the bench').closest('button') as HTMLButtonElement).disabled).toBe(true)
    fireEvent.change(power, { target: { value: '30' } })
    fireEvent.click(screen.getByText('Next: check the bench'))
    await screen.findByText('Before you start')
    expect(vi.mocked(autoApi.createProtocolSession).mock.lastCall?.[0]).toMatchObject({
      dimmed: true,
      b_angles: [90, 60, 45],
      lamp: { power: 0.3 },
    })
  })
})
