import { cleanup, render, screen, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { ThemeProvider } from '@/components/ThemeProvider'
import { UnitsProvider } from '@/components/UnitsProvider'
import * as api from '@/lib/api'
import { LivePanel } from './LivePanel'

vi.mock('@/lib/api')
vi.mock('react-chartjs-2', () => ({
  Line: ({ data }: { data: { datasets: { label: string }[] } }) => (
    <div data-testid="chart">{data.datasets.map((d) => d.label).join('|')}</div>
  ),
}))

const curve = [{ v: 1, i: 0.5 }, { v: 10, i: 0.4 }]
const sweepState = { points: [], partial: [], active: false, seq: 1, commandError: null, demoSource: false }
const runState = {
  status: 'running', algorithm: 'P&O', n_samples: 1, saved_run_id: null,
  samples: [{ t: 3, v: 9, i: 0.4, d: 0.42 }], reference_points: curve,
}

beforeEach(() => {
  vi.mocked(api.fetchLiveSweep).mockResolvedValue(sweepState as never)
  vi.mocked(api.fetchLiveRun).mockResolvedValue({ ...runState, status: 'idle', samples: [] } as never)
})
afterEach(() => {
  cleanup()
  vi.clearAllMocks()
})

const show = (visible = true) =>
  render(
    <ThemeProvider>
      <UnitsProvider>
        <LivePanel step={{ now: 'Testing', position: 'Step 2 of 5', next: 'Fuzzy' }} visible={visible} />
      </UnitsProvider>
    </ThemeProvider>,
  )
const charts = () => screen.queryAllByTestId('chart').map((c) => c.textContent)

describe('LivePanel', () => {
  it('draws a run with its reference, peak lines and readouts', async () => {
    vi.mocked(api.fetchLiveRun).mockResolvedValue(runState as never)
    show()
    await screen.findByText('Live')
    expect(charts()[0]).toContain('Reference P(V)|MPP_th (I)')
    expect(charts()[1]).toBe('Power|Pmax|95 % of Pmax')
    expect(screen.getByText('P&O')).toBeTruthy()
    expect(screen.getByText('42.0 %')).toBeTruthy()
    expect(screen.getByText('Step 2 of 5 - Testing - Next: Fuzzy')).toBeTruthy()
  })

  it('draws the last sweep without peak lines when the run has no reference', async () => {
    vi.mocked(api.fetchLiveSweep).mockResolvedValue({ ...sweepState, points: curve } as never)
    vi.mocked(api.fetchLiveRun).mockResolvedValue({ ...runState, reference_points: [] } as never)
    show()
    await screen.findByText(/The grey line is the last sweep/)
    expect(charts()[0]).toContain('Reference P(V)')
    expect(charts()[0]).not.toContain('MPP_th')
    expect(charts()[1]).toBe('Power')
  })

  it('draws a sweep, and is idle with nothing to show', async () => {
    show()
    await waitFor(() => expect(api.fetchLiveRun).toHaveBeenCalled())
    expect(await screen.findByText('Idle')).toBeTruthy()
    expect(charts()).toHaveLength(0)
    cleanup()
    vi.mocked(api.fetchLiveSweep).mockResolvedValue({ ...sweepState, active: true, partial: curve } as never)
    show()
    await screen.findByText('Live')
    expect(charts()).toHaveLength(1)
  })

  it('says "No data" when the server does not answer', async () => {
    vi.spyOn(console, 'error').mockImplementation(() => {})
    vi.mocked(api.fetchLiveSweep).mockRejectedValue(new Error('down'))
    vi.mocked(api.fetchLiveRun).mockRejectedValue(new Error('down'))
    show()
    expect(await screen.findByText('No data')).toBeTruthy()
  })

  it('does not poll in a hidden tab', () => {
    show(false)
    expect(api.fetchLiveRun).not.toHaveBeenCalled()
    expect(api.fetchLiveSweep).not.toHaveBeenCalled()
  })
})
