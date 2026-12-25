import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { SessionView } from './SessionView'
import type { SessionRecord, SessionStep } from '@/lib/sessions'

afterEach(cleanup)

function step(over: Partial<SessionStep>): SessionStep {
  return {
    id: 's',
    section: 'Sec',
    title: 'A step',
    instructions: '',
    kind: 'check',
    status: 'todo',
    value: null,
    unit: null,
    notes: '',
    curve_ids: [],
    run_ids: [],
    repeats: 1,
    ...over,
  }
}

function session(steps: SessionStep[]): SessionRecord {
  return {
    id: 'sess-1',
    title: 'Bench',
    template_id: 't',
    template_version: 1,
    setup: 'single',
    created_at: '2026-01-01T00:00:00Z',
    updated_at: '2026-01-01T00:00:00Z',
    fields: {},
    steps,
    open_questions: [],
  }
}

function setup(steps: SessionStep[]) {
  const record = session(steps)
  const onPatch = vi.fn().mockResolvedValue(record)
  render(<SessionView session={record} readOnly={false} onPatch={onPatch} />)
  return onPatch
}

describe('SessionView', () => {
  it('sends a status change at once', async () => {
    const onPatch = setup([step({ id: 'a' })])
    fireEvent.change(screen.getByLabelText('Step status'), { target: { value: 'done' } })
    await waitFor(() =>
      expect(onPatch).toHaveBeenCalledWith({ steps: [{ id: 'a', status: 'done' }] }),
    )
  })

  it('sends a typed note after the debounce', async () => {
    const onPatch = setup([step({ id: 'a' })])
    fireEvent.change(screen.getByPlaceholderText('Notes...'), { target: { value: 'hello' } })
    await waitFor(
      () => expect(onPatch).toHaveBeenCalledWith({ steps: [{ id: 'a', notes: 'hello' }] }),
      { timeout: 3000 },
    )
  })

  it('sends a number value as a number', async () => {
    const onPatch = setup([step({ id: 'n', kind: 'number', unit: '%' })])
    fireEvent.change(screen.getByRole('spinbutton'), { target: { value: '97.5' } })
    await waitFor(
      () => expect(onPatch).toHaveBeenCalledWith({ steps: [{ id: 'n', value: 97.5 }] }),
      { timeout: 3000 },
    )
  })

  it('shows how many curves and runs a step holds', () => {
    setup([
      step({ id: 'c', kind: 'curve', curve_ids: ['x', 'y', 'z'] }),
      step({ id: 'r', kind: 'run', run_ids: ['q'] }),
    ])
    expect(screen.getByText('3 curves saved')).toBeTruthy()
    expect(screen.getByText('1 run saved')).toBeTruthy()
  })
})

describe('SessionView of an automatic session', () => {
  it('hides the template checklist, which the session never ticks', () => {
    const record = { ...session([step({ id: 'a' })]), plan: { items: [{ id: 'r', kind: 'run' }] } }
    render(<SessionView session={record} readOnly onPatch={vi.fn()} />)
    expect(screen.queryByText('A step')).toBeNull()
    expect(screen.getByText('0 of 1 measurements done')).toBeTruthy()
  })
})
