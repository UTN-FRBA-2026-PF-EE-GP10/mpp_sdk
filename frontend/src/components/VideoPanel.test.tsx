import { act, cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import * as video from '@/lib/video'
import { VideoPanel } from './VideoPanel'

vi.mock('@/lib/video', async (original) => ({
  ...(await original<typeof import('@/lib/video')>()),
  fetchVideoStatus: vi.fn(),
  fetchSnapshot: vi.fn(),
  readStream: vi.fn(),
}))

let signals: AbortSignal[] = []
const wifi = { type: 'wifi', effectiveType: '4g' }

function setConnection(value: unknown) {
  Object.defineProperty(navigator, 'connection', { value, configurable: true })
}
function setVisibility(value: string) {
  Object.defineProperty(document, 'visibilityState', { value, configurable: true })
  act(() => void document.dispatchEvent(new Event('visibilitychange')))
}

beforeEach(() => {
  localStorage.clear()
  signals = []
  setConnection(wifi)
  URL.createObjectURL = vi.fn(() => 'blob:x')
  URL.revokeObjectURL = vi.fn()
  vi.mocked(video.fetchVideoStatus).mockResolvedValue({ available: true } as never)
  vi.mocked(video.fetchSnapshot).mockResolvedValue(new Blob(['x'.repeat(5000)]))
  vi.mocked(video.readStream).mockImplementation((signal, onFrame, onBytes) => {
    signals.push(signal)
    onBytes(12_000)
    onFrame(new Blob(['x']))
    return new Promise(() => {})
  })
})
afterEach(() => {
  cleanup()
  setVisibility('visible')
  vi.clearAllMocks()
})

describe('VideoPanel', () => {
  it('says so when the workbench has no camera', async () => {
    vi.mocked(video.fetchVideoStatus).mockResolvedValue({ available: false } as never)
    render(<VideoPanel />)
    expect(await screen.findByText('The workbench has no camera.')).toBeTruthy()
    expect(video.readStream).not.toHaveBeenCalled()
  })

  it('plays on Wi-Fi, counts the data, and stops the stream on Pause', async () => {
    render(<VideoPanel />)
    const pause = await screen.findByRole('button', { name: 'Pause video' })
    expect(await screen.findByText('12 kB received')).toBeTruthy()
    expect(screen.getByAltText('Bench camera')).toBeTruthy()
    fireEvent.click(pause)
    expect(signals[0].aborted).toBe(true)
    expect(screen.getByText('Paused - no video data used')).toBeTruthy()
    expect(video.readChoice()).toBe('pause')
  })

  it('starts paused on cellular and gives one picture on request', async () => {
    setConnection({ type: 'cellular' })
    video.writeChoice('play')
    render(<VideoPanel />)
    fireEvent.click(await screen.findByRole('button', { name: 'Take one picture' }))
    expect(await screen.findByText('5 kB received')).toBeTruthy()
    expect(video.readStream).not.toHaveBeenCalled()
    fireEvent.click(screen.getByRole('button', { name: 'Play video' }))
    expect(video.readStream).toHaveBeenCalledTimes(1)
  })

  it('pauses when the link becomes cellular', async () => {
    const link = Object.assign(new EventTarget(), wifi)
    setConnection(link)
    render(<VideoPanel />)
    await screen.findByRole('button', { name: 'Pause video' })
    link.type = 'cellular'
    act(() => void link.dispatchEvent(new Event('change')))
    expect(signals[0].aborted).toBe(true)
  })

  it('stops in a hidden tab and comes back', async () => {
    render(<VideoPanel />)
    await screen.findByRole('button', { name: 'Pause video' })
    setVisibility('hidden')
    expect(signals[0].aborted).toBe(true)
    setVisibility('visible')
    expect(video.readStream).toHaveBeenCalledTimes(2)
  })

  it('asks "Still watching?" after the idle limit', async () => {
    render(<VideoPanel idleLimitMs={30} />)
    expect(await screen.findByText(/Still watching/)).toBeTruthy()
    expect(signals[0].aborted).toBe(true)
    expect(video.readChoice()).toBeNull()
    fireEvent.click(screen.getByRole('button', { name: 'Resume video' }))
    expect(video.readStream).toHaveBeenCalledTimes(2)
  })
})
