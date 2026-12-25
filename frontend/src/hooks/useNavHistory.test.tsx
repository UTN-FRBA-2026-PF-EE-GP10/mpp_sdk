import { StrictMode } from 'react'
import { fireEvent, render, waitFor } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'
import { useBackToClose } from '@/hooks/useNavHistory'

function Probe({ open, close }: { open: boolean; close: () => void }) {
  useBackToClose(open, close)
  return null
}

describe('useBackToClose', () => {
  it('closes on Back, and drops its entry when the dialog closes itself', async () => {
    const close = vi.fn()
    const view = render(<Probe open close={close} />, { wrapper: StrictMode })
    await new Promise((r) => setTimeout(r, 20))
    // StrictMode runs the effect twice. The dialog must stay open.
    expect(close).not.toHaveBeenCalled()
    expect(window.history.state?.dialog).toBe(true)

    fireEvent.popState(window)
    expect(close).toHaveBeenCalledOnce()

    const back = vi.spyOn(window.history, 'back')
    view.unmount()
    render(<Probe open close={close} />).unmount()
    await waitFor(() => expect(back).toHaveBeenCalled())
    back.mockRestore()
  })
})
