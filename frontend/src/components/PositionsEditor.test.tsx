import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { PositionsEditor } from '@/components/PositionsEditor'
import { AnglePicker } from '@/components/AnglePicker'

const list = { positions: [{ name: 'Perpendicular', angle: 90 }, { name: 'Low', angle: 33 }], error: null }

function stubFetch() {
  const fn = vi.fn(async (_url: string, init?: RequestInit) => ({
    ok: true,
    status: 200,
    json: async () => (init?.body ? { ...JSON.parse(init.body as string), error: null } : list),
  }))
  vi.stubGlobal('fetch', fn)
  return fn
}

afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
})

describe('mount positions', () => {
  it('lists the positions of the rig in the angle picker', async () => {
    stubFetch()
    render(<AnglePicker label="Panel B" value="" onChange={() => {}} />)
    expect(await screen.findByRole('option', { name: 'Low (about 33°)' })).toBeTruthy()
    expect(screen.getByRole('option', { name: 'Other angle...' })).toBeTruthy()
  })

  it('renames a position and saves the list', async () => {
    const fn = stubFetch()
    render(<PositionsEditor />)
    fireEvent.change(await screen.findByLabelText('Name of position 2'), { target: { value: 'Medium' } })
    fireEvent.click(screen.getByRole('button', { name: 'Save positions' }))
    expect(await screen.findByText('Saved.')).toBeTruthy()
    const body = JSON.parse(fn.mock.calls[1][1]?.body as string)
    expect(body.positions[1]).toEqual({ name: 'Medium', angle: 33 })
  })

  it('blocks a repeated angle', async () => {
    stubFetch()
    render(<PositionsEditor />)
    fireEvent.change(await screen.findByLabelText('Angle of position 2'), { target: { value: '90' } })
    expect(screen.getByText('Two positions have the same angle.')).toBeTruthy()
    expect(screen.getByRole('button', { name: 'Save positions' })).toHaveProperty('disabled', true)
  })
})
