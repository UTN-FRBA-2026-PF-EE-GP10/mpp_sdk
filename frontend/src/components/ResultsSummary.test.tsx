import { cleanup, render, screen, within } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { ResultsSummary } from './ResultsSummary'
import { ThemeProvider } from '@/components/ThemeProvider'
import {
  fetchSessionResults,
  type DynamicScenario,
  type Scenario,
  type StaticRow,
  type StaticScenario,
} from '@/lib/api'

vi.mock('@/lib/api', () => ({ fetchSessionResults: vi.fn() }))
vi.mock('react-chartjs-2', () => ({
  Line: ({ data }: { data: { datasets: { label: string }[] } }) => (
    <div data-testid="chart">{data.datasets.map((d) => d.label).join('|')}</div>
  ),
}))

afterEach(cleanup)

const spread = (median: number, n = 3) => ({ median, min: median - 0.5, max: median + 0.5, n })

function row(algorithm: string, over: Partial<StaticRow> = {}): StaticRow {
  return {
    algorithm,
    counted: 3,
    left_out: 0,
    reached: 3,
    outcome_text: 'reached in all 3 runs',
    time_s: spread(6),
    kept_pct: spread(99),
    energy_pct: spread(91),
    by_duty: [],
    fastest: false,
    strongest: false,
    ...over,
  }
}

const base = {
  title: 'Panel B at 57 degrees',
  headline: 'Scan&Track is the fastest.',
  reference_w: 2.9,
  not_measured: 0,
  left_out: [],
  warnings: [],
  chart: {
    y_label: 'Power [% of the best power]',
    series: [{ algorithm: 'P&O', points: [[0, 10]] as [number, number][] }],
    target: [[0, 95]] as [number, number][],
  },
}

function staticScenario(algorithms: StaticRow[], over: Partial<StaticScenario> = {}): StaticScenario {
  return { ...base, kind: 'static', peaks: 2, algorithms, ...over }
}

async function show(...scenarios: Scenario[]) {
  vi.mocked(fetchSessionResults).mockResolvedValue({ scenarios, how_to_read: ['100 % is the best power.'] })
  render(
    <ThemeProvider>
      <ResultsSummary sessionId="s1" />
    </ThemeProvider>,
  )
  await screen.findByLabelText('Results')
}

describe('ResultsSummary', () => {
  it('shows the headline, the spread, the chart and the meaning of 100 %', async () => {
    await show(staticScenario([row('Scan&Track', { fastest: true, time_s: spread(2.5) }), row('P&O')]))
    expect(screen.getByText('Scan&Track is the fastest.')).toBeTruthy()
    const best = screen.getByText('Fastest').closest('tr') as HTMLElement
    expect(within(best).getByText('2.5')).toBeTruthy()
    expect(within(best).getByText('2.0 - 3.0')).toBeTruthy()
    expect(screen.getByTestId('chart').textContent).toBe('P&O|95 % line')
    expect(screen.getByText('100 % is the best power.')).toBeTruthy()
  })

  it('shows a block without a reference curve', async () => {
    await show(
      staticScenario([], {
        headline: 'Not measured.',
        reference_w: null,
        peaks: null,
        chart: { y_label: 'Power', series: [], target: [] },
      }),
    )
    expect(screen.getByText('Not measured.')).toBeTruthy()
    expect(screen.queryByText(/Best power:/)).toBeNull()
  })

  it('says "never" and why, instead of a time', async () => {
    await show(
      staticScenario([row('P&O', { reached: 0, time_s: null, outcome_text: 'stuck on a local peak in all 3 runs' })]),
    )
    expect(screen.getByText('never')).toBeTruthy()
    expect(screen.getByText('stuck on a local peak in all 3 runs')).toBeTruthy()
  })

  it('names each run that is left out, with the reason', async () => {
    const left_out = [{ algorithm: 'InCond', pass_no: 9, run: 'r9', reason: 'stopped early, after 26 of 40 s' }]
    await show(staticScenario([row('InCond', { left_out: 1 })], { left_out }))
    expect(screen.getByText('Left out: InCond, pass 9: stopped early, after 26 of 40 s.')).toBeTruthy()
    expect(screen.getByText('1 left out')).toBeTruthy()
  })

  it('splits the time by start duty', async () => {
    const duty = (d: number, t: number) => ({
      duty: d,
      counted: 1,
      reached: 1,
      time_s: { median: t, min: t, max: t, n: 1 },
      outcome_text: '',
    })
    await show(staticScenario([row('P&O', { by_duty: [duty(0.35, 3.2), duty(0.7, 9.4)] }), row('PSO')]))
    expect(screen.getByText('Start at 0.35')).toBeTruthy()
    expect(screen.getByText('9.4')).toBeTruthy()
    expect(screen.getAllByText('1 run')).toHaveLength(2)
  })

  it('shows the recovery after each change of light', async () => {
    const s: DynamicScenario = {
      ...base,
      kind: 'dynamic',
      title: 'Changing light',
      steps: [
        { index: 0, light: '100 %', change: 'start' },
        { index: 1, light: '60 %', change: 'less light' },
      ],
      algorithms: [
        {
          algorithm: 'P&O',
          counted: 2,
          left_out: 0,
          energy_pct: spread(93, 2),
          strongest: false,
          levels: [
            { recovery_s: spread(5, 2), recovered: 2, counted: 2 },
            { recovery_s: null, recovered: 0, counted: 2 },
          ],
        },
      ],
    }
    await show(s)
    expect(screen.getByText('Back at 95 % after the step to 60 % [s]')).toBeTruthy()
    expect(screen.getByText('never')).toBeTruthy()
    expect(screen.getByText('0 of 2 runs')).toBeTruthy()
  })

  it('does not show a range that leaves out the runs that never reached', async () => {
    await show(
      staticScenario([
        row('P&O', { reached: 2, counted: 8, time_s: { median: null, min: 0.2, max: 0.2, n: 2 } }),
        row('AEE', { reached: 4, counted: 7, time_s: { median: 2.7, min: 1.9, max: 2.7, n: 4 } }),
      ]),
    )
    expect(screen.getByText('best 0.2')).toBeTruthy()
    expect(screen.getByText('1.9 - never')).toBeTruthy()
    expect(screen.queryByText('0.2 - 0.2')).toBeNull()
    expect(screen.queryByText(/not measured/)).toBeNull()
  })

  it('says how many planned runs were not measured', async () => {
    await show(staticScenario([row('P&O')], { not_measured: 20 }))
    expect(screen.getByText('Planned runs that were not measured: 20.')).toBeTruthy()
  })
})
