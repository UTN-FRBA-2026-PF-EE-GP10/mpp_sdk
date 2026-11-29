import { cleanup, render, screen } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { CaptureModeContext } from '@/lib/captureMode'
import { useReadOnly } from '@/lib/readOnly'

afterEach(cleanup)

function Probe() {
  const readOnly = useReadOnly()
  return (
    <div>
      <span data-testid="enabled">{String(readOnly.enabled)}</span>
      <span data-testid="reason">{readOnly.reason ?? ''}</span>
    </div>
  )
}

describe('useReadOnly', () => {
  it('is off outside demo mode', () => {
    render(<Probe />)
    expect(screen.getByTestId('enabled').textContent).toBe('false')
  })

  it('is on with reason "demo" in demo (sandbox) mode', () => {
    render(
      <CaptureModeContext.Provider value={{ mode: 'simulated', setMode: vi.fn() }}>
        <Probe />
      </CaptureModeContext.Provider>,
    )
    expect(screen.getByTestId('enabled').textContent).toBe('true')
    expect(screen.getByTestId('reason').textContent).toBe('demo')
  })
})
