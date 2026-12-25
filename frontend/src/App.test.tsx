import { act, cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import App from './App'
import { CaptureModeProvider } from '@/components/CaptureModeProvider'
import { SetupModeProvider } from '@/components/SetupModeProvider'
import { ThemeProvider } from '@/components/ThemeProvider'
import { UnitsProvider } from '@/components/UnitsProvider'
import type { CurveRecord } from '@/types'

vi.mock('@/lib/api', () => ({
  fetchLiveSweep: vi.fn(() => new Promise(() => {})),
  fetchLiveRun: vi.fn(() => new Promise(() => {})),
  fetchLamp: vi.fn(() => new Promise(() => {})),
  fetchCurves: vi.fn(),
  fetchMeasurementKinds: vi.fn(() => Promise.resolve([])),
  fetchRuns: vi.fn(),
  fetchSessions: vi.fn(() => Promise.resolve([])),
  saveCurve: vi.fn(),
  startSweep: vi.fn(),
  startDemoSweep: vi.fn(),
  releaseRelay: vi.fn(),
  fetchRun: vi.fn(),
  deleteRun: vi.fn(),
  deleteCurve: vi.fn(),
}))

// Switching capture mode re-renders CurveWorkbench's LiveChart with a
// fresh (empty) data array, a genuine chart.js update that crashes under
// jsdom regardless of content - see the same note in
// CurveWorkbench.test.tsx. This suite is about what data/controls are on
// screen, not chart rendering, so the chart itself is stubbed out.
vi.mock('react-chartjs-2', () => ({ Line: () => null }))

import { fetchCurves, fetchLiveSweep, fetchRuns } from '@/lib/api'

function liveCurve(n: number): CurveRecord {
  return {
    id: `live-${n}`,
    path: `/data/curves/live-${n}.json`,
    captured_at: '2026-01-01T00:00:00Z',
    label: `Live bench curve ${n}`,
    measurement: 'baseline',
    panels: [],
    notes: '',
    n_points: 2,
    source: 'hardware',
    voc: 20,
    isc: 0.2,
    p_mpp: 3,
    points: [
      { v: 0, i: 0.2 },
      { v: 20, i: 0 },
    ],
  }
}

afterEach(() => {
  cleanup()
  vi.clearAllMocks()
  window.localStorage.clear()
})

function goTo(page: 'Measure' | 'Results' | 'Tools') {
  fireEvent.click(within(screen.getByRole('navigation', { name: 'Main' })).getByRole('button', { name: page }))
}

/** Results with only the curves listed shows one button per curve type,
 * with its count. */
function showCurveTypes() {
  goTo('Results')
  fireEvent.click(screen.getByRole('button', { name: /^Curves/ }))
}

// Some CurveWorkbench buttons (Start Measurement, Hand panel to converter, Save
// curve) carry a `title` explaining a demo-mode disablement, so they use
// focusableWhenDisabled (aria-disabled, not the native attribute) to keep
// that title reachable by hover/focus - see button.tsx and
// CurveDashboardPane's note on the same fix. This checks either form.
function isDisabled(el: HTMLElement): boolean {
  return (el as HTMLButtonElement).disabled || el.getAttribute('aria-disabled') === 'true'
}

function renderApp() {
  // The app opens on Measure; these tests start on the manual tools.
  const view = render(
    <ThemeProvider>
      <UnitsProvider>
        <SetupModeProvider>
          <CaptureModeProvider>
            <App />
          </CaptureModeProvider>
        </SetupModeProvider>
      </UnitsProvider>
    </ThemeProvider>,
  )
  goTo('Tools')
  return view
}

/** Opens the connection indicator's menu and picks the named mode -
 * mirrors how an operator actually switches capture mode. */
async function pickCaptureMode(name: 'PICO connected' | 'Replay on the board' | 'Demo') {
  fireEvent.click(screen.getByRole('button', { name: /capture mode/i }))
  const label = await screen.findByText(name)
  fireEvent.click(label)
}

describe('App capture mode', () => {
  it('loads live curves on start, swaps to the bundled fixture in Demo mode, and restores live data going back', async () => {
    vi.mocked(fetchCurves).mockResolvedValue([liveCurve(1), liveCurve(2)])
    vi.mocked(fetchRuns).mockResolvedValue([])

    renderApp()
    showCurveTypes()

    await screen.findByRole('button', { name: 'Baseline (2)' })
    // Once on load, once more on opening Results.
    expect(fetchCurves).toHaveBeenCalledTimes(2)

    await pickCaptureMode('Demo')

    await waitFor(() => expect(screen.getByText(/bundled sample data/i)).toBeTruthy())
    // DEMO_CURVE_BRIGHT is the only baseline fixture
    await screen.findByRole('button', { name: 'Baseline (1)' })
    // No extra fetch while sandboxed - the fixture swap does not touch the API.
    expect(fetchCurves).toHaveBeenCalledTimes(2)

    await pickCaptureMode('PICO connected')

    await waitFor(() => expect(fetchCurves).toHaveBeenCalledTimes(3))
    await screen.findByRole('button', { name: 'Baseline (2)' })
    expect(screen.queryByText(/bundled sample data/i)).toBeNull()
  })

  it('presents the Measure pane as inert, not silently dead, in Demo mode', async () => {
    vi.mocked(fetchCurves).mockResolvedValue([])
    vi.mocked(fetchRuns).mockResolvedValue([])
    renderApp()

    await pickCaptureMode('Demo')

    await waitFor(() => expect(isDisabled(screen.getByText('Start Measurement').closest('button')!)).toBe(true))
    expect(isDisabled(screen.getByText('Hand panel to converter').closest('button')!)).toBe(true)
    expect(isDisabled(screen.getByText('Replay curve (bright)').closest('button')!)).toBe(false)
  })

  it('cannot select Replay on the board while disconnected - the option is unavailable, not silently broken', async () => {
    vi.mocked(fetchCurves).mockResolvedValue([])
    vi.mocked(fetchRuns).mockResolvedValue([])
    renderApp()

    // fetchLiveSweep never resolves (mocked above), so the link stays
    // 'connecting' - not 'connected' - for the life of this test.
    fireEvent.click(screen.getByRole('button', { name: /capture mode/i }))
    const item = (await screen.findByText('Replay on the board')).closest('[role="menuitemradio"]')
    expect(item?.getAttribute('aria-disabled')).toBe('true')
  })

  it(
    'stops polling the link in Demo mode and resumes promptly on leaving it',
    async () => {
      vi.mocked(fetchCurves).mockResolvedValue([])
      vi.mocked(fetchRuns).mockResolvedValue([])
      vi.mocked(fetchLiveSweep).mockResolvedValue({
        points: [],
        partial: [],
        active: false,
        link: 'ok',
        seq: 0,
        commandError: null,
        demoSource: false,
      })
      renderApp()
      await waitFor(() => expect(fetchLiveSweep).toHaveBeenCalled())

      await pickCaptureMode('Demo')
      const callsAtSwitch = vi.mocked(fetchLiveSweep).mock.calls.length

      // useConnectionStatus polls every 2s (POLL_MS) - wait comfortably
      // past one interval and confirm no further call landed.
      await new Promise((r) => setTimeout(r, 2500))
      expect(vi.mocked(fetchLiveSweep).mock.calls.length).toBe(callsAtSwitch)

      await pickCaptureMode('PICO connected')
      // Resumes right away rather than waiting out a full interval.
      await waitFor(
        () => expect(vi.mocked(fetchLiveSweep).mock.calls.length).toBeGreaterThan(callsAtSwitch),
        { timeout: 500 },
      )
    },
    5000,
  )
})

describe('App results page', () => {
  it('lists everything, filters it, clears the filters and opens a curve', async () => {
    vi.mocked(fetchCurves).mockResolvedValue([liveCurve(1), liveCurve(2)])
    vi.mocked(fetchRuns).mockResolvedValue([])
    renderApp()
    goTo('Results')
    await screen.findByText('Live bench curve 1')

    fireEvent.change(screen.getByLabelText('Search'), { target: { value: 'curve 2' } })
    expect(screen.queryByText('Live bench curve 1')).toBeNull()

    fireEvent.click(screen.getByRole('button', { name: /^Runs/ }))
    expect(screen.getByText('Nothing matches these filters.')).toBeTruthy()

    fireEvent.click(screen.getByRole('button', { name: 'Clear filters' }))
    fireEvent.click(screen.getByText('Live bench curve 1'))
    expect(await screen.findByRole('dialog')).toBeTruthy()
  })
})

describe('App load errors', () => {
  it('shows a banner naming what failed, with a way to retry, instead of a silently empty library', async () => {
    vi.mocked(fetchCurves).mockRejectedValue(new Error('network error'))
    vi.mocked(fetchRuns).mockResolvedValue([])
    renderApp()

    await waitFor(() => expect(screen.getByText(/Couldn't load your saved curves/)).toBeTruthy())
    expect(screen.getByText(/network error/)).toBeTruthy()
    expect(screen.queryByText(/Couldn't load your saved runs/)).toBeNull()

    vi.mocked(fetchCurves).mockResolvedValue([liveCurve(1)])
    fireEvent.click(screen.getByText('Retry'))

    await waitFor(() => expect(screen.queryByText(/Couldn't load your saved curves/)).toBeNull())
    showCurveTypes()
    await screen.findByRole('button', { name: 'Baseline (1)' })
  })

  it('ignores a stale answer from an older request after a newer retry', async () => {
    vi.mocked(fetchCurves).mockRejectedValue(new Error('network error'))
    vi.mocked(fetchRuns).mockResolvedValue([])
    renderApp()
    await waitFor(() => expect(screen.getByText(/Couldn't load your saved curves/)).toBeTruthy())

    let resolveStale: (value: CurveRecord[]) => void = () => {}
    vi.mocked(fetchCurves).mockReturnValueOnce(
      new Promise<CurveRecord[]>((resolve) => {
        resolveStale = resolve
      }),
    )
    fireEvent.click(screen.getByText('Retry'))
    vi.mocked(fetchCurves).mockRejectedValueOnce(new Error('still broken'))
    fireEvent.click(screen.getByText('Retry'))
    await waitFor(() => expect(screen.getByText(/still broken/)).toBeTruthy())

    await act(async () => resolveStale([liveCurve(1)]))
    expect(screen.getByText(/still broken/)).toBeTruthy()
  })

  it('never shows a load-error banner in Demo mode, where nothing is fetched', async () => {
    vi.mocked(fetchCurves).mockRejectedValue(new Error('network error'))
    vi.mocked(fetchRuns).mockResolvedValue([])
    renderApp()

    await waitFor(() => expect(screen.getByText(/Couldn't load your saved curves/)).toBeTruthy())

    await pickCaptureMode('Demo')

    expect(screen.queryByText(/Couldn't load your saved curves/)).toBeNull()
  })
})

describe('App setup mode', () => {
  it('toggles between Full and Single from the header and persists the choice', async () => {
    vi.mocked(fetchCurves).mockResolvedValue([])
    vi.mocked(fetchRuns).mockResolvedValue([])
    renderApp()

    const toggle = screen.getByTitle(/Setup: Two panels/i)
    expect(toggle.textContent).toBe('Two panels')

    fireEvent.click(toggle)

    expect(screen.getByTitle(/Setup: One panel/i).textContent).toBe('One panel')
    expect(window.localStorage.getItem('mpp-sdk.setup-mode')).toBe('single')
  })

  it('shows the Full-setup ADC reminder only after switching into it, and dismisses on request', async () => {
    vi.mocked(fetchCurves).mockResolvedValue([])
    vi.mocked(fetchRuns).mockResolvedValue([])
    renderApp()

    // Full is the default - nothing was switched into, so no reminder yet.
    expect(screen.queryByText(/Move the ADC jumpers to Mid/)).toBeNull()

    fireEvent.click(screen.getByTitle(/Setup: Two panels/i)) // -> single
    expect(screen.queryByText(/Move the ADC jumpers to Mid/)).toBeNull()

    fireEvent.click(screen.getByTitle(/Setup: One panel/i)) // -> full
    expect(screen.getByText(/Move the ADC jumpers to Mid/)).toBeTruthy()

    fireEvent.click(screen.getByText('Dismiss'))
    expect(screen.queryByText(/Move the ADC jumpers to Mid/)).toBeNull()
  })
})
