import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { RunDatePane } from './RunDatePane'
import { SetupModeProvider } from '@/components/SetupModeProvider'
import { ThemeProvider } from '@/components/ThemeProvider'
import { CaptureModeContext } from '@/lib/captureMode'
import type { RunSummary } from '@/lib/runs'
import type { CurveRecord } from '@/types'

vi.mock('@/lib/api', () => ({
  deleteRunsBatch: vi.fn(),
  fetchRun: vi.fn(),
  deleteRun: vi.fn(),
}))

import { deleteRunsBatch } from '@/lib/api'

afterEach(() => {
  cleanup()
  vi.resetAllMocks()
})

// RunPlayerDialog (rendered by RunDatePane, closed by default here) reads
// the theme via useTheme - the provider is enough, no UnitsProvider is
// needed since none of these tests open a run. SetupModeProvider is
// needed too - the pane's Export button reads the current setup mode for
// the session file it builds.
function renderPane(ui: Parameters<typeof render>[0]) {
  return render(
    <ThemeProvider>
      <SetupModeProvider>{ui}</SetupModeProvider>
    </ThemeProvider>,
  )
}

function renderPaneInSandbox(ui: Parameters<typeof render>[0]) {
  return render(
    <ThemeProvider>
      <SetupModeProvider>
        <CaptureModeContext.Provider value={{ mode: 'simulated', setMode: vi.fn() }}>
          {ui}
        </CaptureModeContext.Provider>
      </SetupModeProvider>
    </ThemeProvider>,
  )
}

function run(overrides: Partial<RunSummary> = {}): RunSummary {
  return {
    id: 'run-a',
    path: '/data/runs/run-a.json',
    captured_at: '2026-09-13T08:00:00Z',
    label: 'run a',
    algorithm: 'P&O',
    n_samples: 100,
    duration_s: 5.0,
    aborted: false,
    curve_ref: null,
    notes: '',
    source: 'hardware',
    ...overrides,
  }
}

function twoRuns(): RunSummary[] {
  return [run({ id: 'run-a', label: 'run a' }), run({ id: 'run-b', label: 'run b' })]
}

describe('RunDatePane - batch delete', () => {
  it('shows the readable title, not the label, and falls back to the label', () => {
    const titled = run({
      id: 'run-t',
      label: '20261129-1423-2p-po-b45-d035-r2',
      title: 'Perturb & Observe, panel B at 45 degrees, run 2 of 5',
    })
    const plain = run({ id: 'run-p', label: 'bench run', title: null })
    renderPane(
      <RunDatePane date="2026-09-13" runs={[titled, plain]} curves={[]} onRunsChanged={vi.fn()} />,
    )
    expect(screen.getByText('Perturb & Observe, panel B at 45 degrees, run 2 of 5')).toBeTruthy()
    expect(screen.queryByText('20261129-1423-2p-po-b45-d035-r2')).toBeNull()
    expect(screen.getByText('bench run')).toBeTruthy()
  })

  it('ranks algorithms only inside one reference curve, stopped runs apart', () => {
    const runs = [
      run({ id: '1', curve_ref: 'dim', algorithm: 'PSO', power_w: 3 }),
      run({ id: '2', curve_ref: 'dim', algorithm: 'P&O', power_w: 4 }),
      run({ id: '3', curve_ref: 'bright', algorithm: 'PSO', power_w: 7 }),
      run({ id: '4', curve_ref: 'dim', algorithm: 'PSO', power_w: 9, aborted: true }),
    ]
    const curves = ['dim', 'bright'].map(
      (id) => ({ id, path: id, label: id, p_mpp: 8 }) as CurveRecord,
    )
    renderPane(<RunDatePane date="2026-09-13" runs={runs} curves={curves} onRunsChanged={vi.fn()} />)
    const dim = screen.getByRole('region', { name: 'Reference curve dim' })
    const names = [...dim.querySelectorAll('li span.font-medium')].map((e) => e.textContent)
    expect(names).toEqual(['P&O', 'PSO'])
    expect(dim.textContent).toContain('1 stopped early (not counted)')
    expect(screen.getByRole('region', { name: 'Reference curve bright' })).toBeTruthy()
  })

  it('has no Select toggle when no runs were captured this date', () => {
    renderPane(<RunDatePane date="2026-09-13" runs={[]} curves={[]} onRunsChanged={vi.fn()} />)
    expect(screen.queryByRole('button', { name: 'Select' })).toBeNull()
  })

  it('shows a checkbox per row once Select is toggled on', () => {
    renderPane(
      <RunDatePane date="2026-09-13" runs={twoRuns()} curves={[]} onRunsChanged={vi.fn()} />,
    )
    expect(screen.queryByLabelText('Select "run a" for batch delete')).toBeNull()

    fireEvent.click(screen.getByRole('button', { name: 'Select' }))

    expect(screen.getByLabelText('Select "run a" for batch delete')).toBeTruthy()
    expect(screen.getByLabelText('Select "run b" for batch delete')).toBeTruthy()
  })

  it('names the count in one confirm, then deletes the selected runs and refreshes', async () => {
    vi.mocked(deleteRunsBatch).mockResolvedValue({ deleted: ['run-a'], failed: [] })
    const confirmSpy = vi.spyOn(window, 'confirm').mockReturnValue(true)
    const onRunsChanged = vi.fn()

    renderPane(
      <RunDatePane
        date="2026-09-13"
        runs={twoRuns()}
        curves={[]}
        onRunsChanged={onRunsChanged}
      />,
    )
    fireEvent.click(screen.getByRole('button', { name: 'Select' }))
    fireEvent.click(screen.getByLabelText('Select "run a" for batch delete'))
    fireEvent.click(screen.getByRole('button', { name: /Delete 1 selected/ }))

    expect(confirmSpy).toHaveBeenCalledTimes(1)
    expect(confirmSpy.mock.calls[0][0]).toContain('1 selected run')
    expect(confirmSpy.mock.calls[0][0]).toContain('2026-09-13')

    await waitFor(() => expect(deleteRunsBatch).toHaveBeenCalledWith(['run-a']))
    await waitFor(() => expect(onRunsChanged).toHaveBeenCalled())
    await waitFor(() => expect(screen.getByRole('button', { name: 'Select' })).toBeTruthy())
  })

  it('deletes nothing when the confirmation is declined', () => {
    vi.spyOn(window, 'confirm').mockReturnValue(false)

    renderPane(
      <RunDatePane date="2026-09-13" runs={twoRuns()} curves={[]} onRunsChanged={vi.fn()} />,
    )
    fireEvent.click(screen.getByRole('button', { name: 'Select' }))
    fireEvent.click(screen.getByLabelText('Select "run a" for batch delete'))
    fireEvent.click(screen.getByRole('button', { name: /Delete 1 selected/ }))

    expect(deleteRunsBatch).not.toHaveBeenCalled()
  })

  it('on a partial failure, reports which run failed and keeps only it selected', async () => {
    vi.mocked(deleteRunsBatch).mockResolvedValue({
      deleted: ['run-a'],
      failed: [{ id: 'run-b', error: 'boom' }],
    })
    vi.spyOn(window, 'confirm').mockReturnValue(true)

    renderPane(
      <RunDatePane date="2026-09-13" runs={twoRuns()} curves={[]} onRunsChanged={vi.fn()} />,
    )
    fireEvent.click(screen.getByRole('button', { name: 'Select' }))
    fireEvent.click(screen.getByLabelText('Select all'))
    fireEvent.click(screen.getByRole('button', { name: /Delete 2 selected/ }))

    await waitFor(() => expect(screen.getByText(/Failed to delete 1 run/)).toBeTruthy())
    expect(screen.getByText(/run b.*boom/)).toBeTruthy()
    const checkbox = screen.getByLabelText('Select "run b" for batch delete') as HTMLInputElement
    expect(checkbox.checked).toBe(true)
  })

  it('is unavailable in demo (simulated) mode - the button is disabled and nothing is ever sent', () => {
    const confirmSpy = vi.spyOn(window, 'confirm')

    renderPaneInSandbox(
      <RunDatePane date="2026-09-13" runs={twoRuns()} curves={[]} onRunsChanged={vi.fn()} />,
    )
    fireEvent.click(screen.getByRole('button', { name: 'Select' }))
    fireEvent.click(screen.getByLabelText('Select "run a" for batch delete'))

    // Distinct from RunPlayerDialog's own single-run delete button, which
    // is not even mounted here (no row is open) but shares the same
    // disabled title text elsewhere in the app - matched by its visible
    // "Delete 1 selected" label instead.
    const button = screen.getByRole('button', { name: /Delete 1 selected/ })
    expect(button.getAttribute('aria-disabled')).toBe('true')
    expect(button.getAttribute('title')).toBe('Deleting is unavailable in demo mode')

    fireEvent.click(button)
    expect(confirmSpy).not.toHaveBeenCalled()
    expect(deleteRunsBatch).not.toHaveBeenCalled()
  })
})

describe('Compare runs', () => {
  it('does not rank runs whose light changes during the run', () => {
    const changing = (algorithm: string, block: string, power_w: number) =>
      run({ id: `${algorithm}-${block}`, label: `20261226-0018-2p-x-${block}-r1`, algorithm, curve_ref: block, power_w })
    const runs = ['dyn57', 'rec57', 'new57'].flatMap((b) => [changing('PSO', b, 1), changing('AEE', b, 2)])
    renderPane(<RunDatePane date="2026-09-13" runs={runs} curves={[]} onRunsChanged={vi.fn()} />)
    expect(screen.getAllByText('Light changes, see the session results.')).toHaveLength(3)
    for (const note of screen.getAllByText('Light changes, see the session results.')) {
      expect(note.closest('section')?.textContent).not.toMatch(/\d W|% of peak/)
    }
  })
})
