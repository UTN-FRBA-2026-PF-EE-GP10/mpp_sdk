import { cleanup, render, screen } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { ResultsSummary } from './ResultsSummary'
import { fetchSessionResults, type AlgorithmResult } from '@/lib/api'

vi.mock('@/lib/api', () => ({ fetchSessionResults: vi.fn() }))

afterEach(cleanup)

function row(algorithm: string, eff: number, over: Partial<AlgorithmResult> = {}): AlgorithmResult {
  return {
    algorithm,
    n: 3,
    efficiency_pct: eff,
    efficiency_q1_pct: eff - 0.2,
    efficiency_q3_pct: eff + 0.2,
    settling_s: 1.5,
    never_settled: 0,
    power_w: 2,
    ...over,
  }
}

function show(...algorithms: AlgorithmResult[]) {
  vi.mocked(fetchSessionResults).mockResolvedValue({
    angles: [{ angle: 45, title: 'panel B at 45 degrees', reference_w: 2.9, algorithms }],
  })
  render(<ResultsSummary sessionId="s1" />)
}

describe('ResultsSummary', () => {
  it('names the winner when the lead is clear', async () => {
    show(row('Scan&Track', 98.2), row('P&O', 80, { settling_s: null, never_settled: 3 }))
    expect(
      await screen.findByText('Best at 45 degrees: Scan&Track, 98.2 % of the available power.'),
    ).toBeTruthy()
    expect(screen.getByText('Best')).toBeTruthy()
    expect(screen.getByText(/did not settle in 3 of 3 runs/)).toBeTruthy()
  })

  it('does not name a winner when the results overlap', async () => {
    show(row('P&O', 82.1), row('InCond', 82.0))
    expect(await screen.findByText('Too close to tell at 45 degrees: P&O, InCond.')).toBeTruthy()
    expect(screen.queryByText('Best')).toBeNull()
  })

  it('does not name a winner with too few runs', async () => {
    show(row('P&O', 90, { n: 2 }), row('PSO', 50))
    expect(await screen.findByText(/Too few runs at 45 degrees/)).toBeTruthy()
  })
})
