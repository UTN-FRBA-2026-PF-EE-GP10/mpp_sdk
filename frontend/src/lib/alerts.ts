// Browser side of the operator alerts: ticker, sound and desktop notification.

let audio: AudioContext | null = null

/**
 * Call from a click. Browsers allow sound only after a user action, and ask
 * for the notification permission only from one.
 */
export function unlockAlerts(): void {
  if (typeof AudioContext !== 'undefined') {
    audio ??= new AudioContext()
    void audio.resume()
  }
  if (window.isSecureContext && typeof Notification !== 'undefined') {
    if (Notification.permission === 'default') void Notification.requestPermission()
  }
}

export function soundReady(): boolean {
  return audio?.state === 'running'
}

export function beep(): void {
  if (!audio) return
  for (const at of [0, 0.35]) {
    const osc = audio.createOscillator()
    const gain = audio.createGain()
    osc.frequency.value = 880
    gain.gain.value = 0.2
    osc.connect(gain).connect(audio.destination)
    osc.start(audio.currentTime + at)
    osc.stop(audio.currentTime + at + 0.25)
  }
}

export function desktopNotice(title: string, body: string): void {
  if (!window.isSecureContext || typeof Notification === 'undefined') return
  if (Notification.permission !== 'granted') return
  try {
    new Notification(title, { body, tag: 'mpp-session' })
  } catch {
    // Some mobile browsers have no constructor. Sound and title still work.
  }
}

/**
 * setInterval that keeps its pace in a background tab: browsers slow page
 * timers down there, down to once a minute, but not worker timers.
 */
export function startTicker(tick: () => void, ms: number): () => void {
  if (typeof Worker === 'undefined') {
    const timer = setInterval(tick, ms)
    return () => clearInterval(timer)
  }
  const url = URL.createObjectURL(
    new Blob([`setInterval(() => postMessage(0), ${ms})`], { type: 'text/javascript' }),
  )
  const worker = new Worker(url)
  worker.onmessage = tick
  return () => {
    worker.terminate()
    URL.revokeObjectURL(url)
  }
}
