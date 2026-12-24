import { cleanup, fireEvent, render, screen, within } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { MeasurePane } from './MeasurePane'
import { ThemeProvider } from '@/components/ThemeProvider'
import { UnitsProvider } from '@/components/UnitsProvider'
import { CaptureModeContext, type CaptureMode } from '@/lib/captureMode'
import { SetupModeContext, type SetupMode } from '@/lib/setupMode'
import type { ConnectionStatus, CurveRecord } from '@/types'

vi.mock('@/lib/api', () => ({
  fetchLiveSweep: vi.fn(() => new Promise(() => {})),
  startSweep: vi.fn(),
  startDemoSweep: vi.fn(),
  releaseRelay: vi.fn(),
  saveCurve: vi.fn(),
  fetchRunConfig: vi.fn(() => new Promise(() => {})),
  fetchRuns: vi.fn(() => new Promise(() => {})),
  fetchRun: vi.fn(),
  deleteRun: vi.fn(),
  startRun: vi.fn(),
  stopRun: vi.fn(),
  fetchLiveRun: vi.fn(() => new Promise(() => {})),
  fetchPicoConfig: vi.fn(() => new Promise(() => {})),
  sendPicoConfig: vi.fn(),
  resetPicoCutoff: vi.fn(),
}))

afterEach(cleanup)

function renderPane(
  mode: CaptureMode,
  connectionStatus: ConnectionStatus = 'connected',
  opts: { setup?: SetupMode; kinds?: string[] } = {},
) {
  const kinds = opts.kinds ?? ['baseline']
  const byKind = new Map<string, CurveRecord[]>(kinds.map((k) => [k, []]))
  const tree = (setup: SetupMode) => (
    <ThemeProvider>
      <UnitsProvider>
        <SetupModeContext.Provider value={{ mode: setup, setMode: vi.fn() }}>
          <CaptureModeContext.Provider value={{ mode, setMode: vi.fn() }}>
            <MeasurePane
              kinds={kinds}
              byKind={byKind}
              curves={[]}
              connected
              connectionStatus={connectionStatus}
              onSaved={vi.fn()}
              onRunSaved={vi.fn()}
            />
          </CaptureModeContext.Provider>
        </SetupModeContext.Provider>
      </UnitsProvider>
    </ThemeProvider>
  )
  const result = render(tree(opts.setup ?? 'full'))
  // Same tree with another setup: the pane stays mounted, as with the
  // header toggle.
  return { ...result, setSetup: (setup: SetupMode) => result.rerender(tree(setup)) }
}

function button(text: string) {
  const el = screen.getByText(text).closest('button')
  if (!el) throw new Error(`no button ancestor for "${text}"`)
  return el
}

// Start Measurement/Hand panel to converter carry a `title` explaining a demo-mode
// disablement, so they use focusableWhenDisabled (aria-disabled, not the
// native attribute) to keep that title reachable by hover/focus - see
// button.tsx and CurveDashboardPane's note on the same fix. This checks
// either form.
function isDisabled(el: HTMLElement): boolean {
  return (el as HTMLButtonElement).disabled || el.getAttribute('aria-disabled') === 'true'
}

describe('MeasurePane', () => {
  it('shows live capture controls in hardware mode', () => {
    renderPane('hardware')
    expect(isDisabled(button('Start Measurement'))).toBe(false)
  })

  it('leaves everything live in firmware-replay mode too - only simulated is offline', () => {
    renderPane('firmware-replay')
    expect(isDisabled(button('Start Measurement'))).toBe(false)
    expect(isDisabled(button('Replay curve (bright)'))).toBe(false)
    expect(screen.getByText(/Replay on the board:/)).toBeTruthy()
  })

  it('disables the hardware-only controls in simulated mode and explains why', () => {
    renderPane('simulated')
    expect(isDisabled(button('Start Measurement'))).toBe(true)
    expect(isDisabled(button('Hand panel to converter'))).toBe(true)
    expect(screen.getByText(/Demo:/)).toBeTruthy()
  })

  it('still lets the demo-curve buttons work in simulated mode', () => {
    renderPane('simulated')
    expect(isDisabled(button('Replay curve (bright)'))).toBe(false)
    expect(isDisabled(button('Replay curve (dim)'))).toBe(false)
  })

  it('defaults to the curve tab, with Run an algorithm reachable alongside it', () => {
    renderPane('hardware')
    expect(screen.getByLabelText('Type')).toBeTruthy()
    expect(screen.getByText('Run an algorithm')).toBeTruthy()
  })

  it('switches to the run pane without disturbing the curve flow', () => {
    renderPane('hardware')
    fireEvent.click(screen.getByText('Run an algorithm'))
    expect(screen.getByText('Live MPPT run')).toBeTruthy()
    expect(screen.queryByLabelText('Type')).toBeNull()

    fireEvent.click(screen.getByText('Capture a curve'))
    expect(screen.getByLabelText('Type')).toBeTruthy()
    expect(isDisabled(button('Start Measurement'))).toBe(false)
  })

  it('offers a simulated run in simulated (demo) mode instead of blocking it', () => {
    renderPane('simulated')
    fireEvent.click(screen.getByText('Run an algorithm'))
    // A simulated run needs no board, so demo mode does not disable
    // starting one the way it disables Start Measurement above - it
    // labels the run as simulated instead (RunPane's own tests cover the
    // labelling in detail; this only checks the two panes stay
    // consistent about what demo mode blocks and what it doesn't).
    expect(screen.queryByText(/unavailable in demo mode/i)).toBeNull()
    expect(screen.getByText(/drives a simulated converter/i)).toBeTruthy()
  })

  it('blocks starting a run with no live link to the board', () => {
    renderPane('hardware', 'disconnected')
    fireEvent.click(screen.getByText('Run an algorithm'))
    expect(isDisabled(button('Start run'))).toBe(true)
    expect(screen.getByText(/No live link to the board/)).toBeTruthy()
  })
})

describe('MeasurePane setup mode', () => {
  const options = () =>
    within(screen.getByLabelText('Type')).getAllByRole('option').map((o) => o.textContent)

  it('offers Tilted as a kind to capture in Full setup', () => {
    renderPane('hardware', 'connected', { setup: 'full', kinds: ['baseline', 'tilted'] })
    expect(options()).toEqual(['Baseline', 'Tilted'])
  })

  it('hides Tilted as a kind to capture in Single setup, with a one-line note why', () => {
    renderPane('hardware', 'connected', { setup: 'single', kinds: ['baseline', 'tilted'] })
    expect(options()).toEqual(['Baseline'])
    expect(screen.getByText(/Tilted needs panel B/)).toBeTruthy()
  })

  it('moves off Tilted when the setup switches to Single while Tilted is selected', () => {
    const view = renderPane('hardware', 'connected', { setup: 'full', kinds: ['baseline', 'tilted'] })
    const type = () => screen.getByLabelText('Type') as HTMLSelectElement
    fireEvent.change(type(), { target: { value: 'tilted' } })
    expect(type().value).toBe('tilted')

    view.setSetup('single')
    expect(options()).toEqual(['Baseline'])
    expect(type().value).toBe('baseline')
  })
})
