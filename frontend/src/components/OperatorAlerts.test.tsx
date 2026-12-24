import { act, render, screen } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { OperatorAlerts } from '@/components/OperatorAlerts'
import * as alerts from '@/lib/alerts'
import * as api from '@/lib/autoApi'

afterEach(() => {
  vi.useRealTimers()
  vi.restoreAllMocks()
})

const advance = (ms: number) => act(() => vi.advanceTimersByTimeAsync(ms))

describe('OperatorAlerts', () => {
  it('repeats the sound while waiting and flashes the end until seen', async () => {
    vi.useFakeTimers()
    document.title = 'Workbench'
    const beep = vi.spyOn(alerts, 'beep').mockImplementation(() => {})
    const current = vi.spyOn(api, 'fetchAutoCurrent').mockResolvedValue({ session_id: 's1' } as never)
    const status = vi
      .spyOn(api, 'fetchAutoStatus')
      .mockResolvedValue({ state: 'waiting_operator', session_id: 's1', item_index: 0 })
    let ready = false
    vi.spyOn(alerts, 'soundReady').mockImplementation(() => ready)
    const unlock = vi.spyOn(alerts, 'unlockAlerts').mockImplementation(() => void (ready = true))
    render(<OperatorAlerts />)

    await advance(2000)
    expect(beep).toHaveBeenCalledTimes(1)
    await advance(1000)
    expect(document.title).toBe('*** Your turn ***')
    await advance(20_000)
    expect(beep).toHaveBeenCalledTimes(2)

    act(() => screen.getByRole('button', { name: 'Click to turn sound on' }).click())
    expect(unlock).toHaveBeenCalled()
    await advance(1000)
    act(() => screen.getByRole('button', { name: 'Sound is on' }).click())
    await advance(20_000)
    expect(beep).toHaveBeenCalledTimes(2)

    current.mockRejectedValue(new Error('down'))
    await advance(10_000)
    expect(screen.getByRole('alert').textContent).toContain('Session lost')

    current.mockResolvedValue({ session_id: null } as never)
    status.mockResolvedValue({ state: 'done', session_id: 's1', item_index: 3 })
    await advance(3000)
    expect(document.title).toContain('All measurements are done')
    act(() => void window.dispatchEvent(new Event('focus')))
    await advance(2000)
    expect(document.title).toBe('Workbench')
  })
})
