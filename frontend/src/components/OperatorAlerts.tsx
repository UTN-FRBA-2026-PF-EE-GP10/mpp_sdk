import { useEffect, useRef, useState } from 'react'
import { beep, desktopNotice, soundReady, startTicker, unlockAlerts } from '@/lib/alerts'
import { fetchAutoCurrent, fetchAutoStatus, type AutoState } from '@/lib/autoApi'
import { stateTitle } from '@/lib/measurement'

const TICK_MS = 1000
const POLL_TICKS = 2
const REPEAT_TICKS = 20
const LOST_POLLS = 5 // unanswered polls in a row
const WAITING: AutoState[] = ['waiting_operator', 'paused']
const ENDED: AutoState[] = ['done', 'failed', 'aborted']

/**
 * Calls the operator back when the automatic session needs them or ends. It
 * stays mounted on every page and polls by itself.
 */
export function OperatorAlerts() {
  const [state, setState] = useState<AutoState | null>(null)
  const [lost, setLost] = useState(false)
  const [ready, setReady] = useState(soundReady)
  const [muted, setMuted] = useState(false)
  const mutedRef = useRef(muted)

  useEffect(() => {
    const title = document.title
    let sessionId: string | null = null
    let seen = ''
    let alert: string | null = null
    let ended = false // the sound plays once
    let stopOnSight = false // no action needed: looking at the page stops the flashing
    let ticks = 0
    let waited = 0
    let polling = false
    let active = false // the last answer showed a session that was not over
    let misses = 0
    let cancelled = false

    function sound() {
      if (!mutedRef.current) beep()
    }

    function stopAlert() {
      alert = null
      stopOnSight = false
      document.title = title
    }

    function raise(text: string, body: string, once: boolean) {
      alert = text
      ended = once
      waited = 0
      sound()
      desktopNotice(text, body)
    }

    function lose() {
      active = false
      seen = '' // a session that comes back alerts again
      stopAlert()
      setLost(true)
      raise('Session lost', 'Go and check the bench.', false)
      stopOnSight = true
    }

    async function read() {
      const current = await fetchAutoCurrent()
      const id = current?.session_id ?? sessionId
      if (!id) return null
      return { id, running: Boolean(current?.session_id), status: await fetchAutoStatus(id) }
    }

    async function poll() {
      let answer
      try {
        answer = await read()
      } catch {
        // Server or network down: the next poll tries again.
        misses += 1
        if (!cancelled && active && misses >= LOST_POLLS) lose()
        return
      }
      if (cancelled || !answer) return
      misses = 0
      const { id, running, status } = answer
      sessionId = id
      const over = ENDED.includes(status.state)
      if (active && !running && !over) return lose()
      active = running && !over
      setState(status.state)
      setLost(false)
      const key = `${id} ${status.state} ${status.item_index}`
      if (key === seen) return
      seen = key
      stopAlert()
      // An abort is the operator's own action: no alert.
      if (status.state === 'aborted' || !(over || WAITING.includes(status.state))) return
      stopOnSight = over
      raise(stateTitle(status.state), status.message ?? '', over)
    }

    function tick() {
      ticks += 1
      setReady(soundReady())
      if (alert) {
        document.title = ticks % 2 ? `*** ${alert} ***` : title
        waited += 1
        if (!ended && waited % REPEAT_TICKS === 0) sound()
      }
      if (ticks % POLL_TICKS === 0 && !polling) {
        polling = true
        poll()
          .catch(() => {})
          .finally(() => (polling = false))
      }
    }

    // An end needs no action, so looking at the page is enough to stop it.
    function acknowledge() {
      if (stopOnSight) stopAlert()
    }

    const stop = startTicker(tick, TICK_MS)
    window.addEventListener('focus', acknowledge)
    window.addEventListener('pointerdown', acknowledge)
    return () => {
      cancelled = true
      stop()
      window.removeEventListener('focus', acknowledge)
      window.removeEventListener('pointerdown', acknowledge)
      document.title = title
    }
  }, [])

  const open = state === 'running' || state === 'cooling' || (state !== null && WAITING.includes(state))
  if (!open && !lost) return null
  const port = window.location.port || '80'
  return (
    <div className="flex flex-wrap items-center gap-x-3 gap-y-1 border-b px-4 py-1 text-xs text-muted-foreground print:hidden">
      <button
        type="button"
        onClick={() => {
          // Without audio yet, this click is what turns it on.
          if (!ready) unlockAlerts()
          mutedRef.current = ready && !muted
          setMuted(mutedRef.current)
        }}
        className="rounded-md border px-2 py-0.5 hover:bg-muted"
      >
        {!ready ? 'Click to turn sound on' : muted ? 'Sound is off' : 'Sound is on'}
      </button>
      {lost && (
        <span role="alert" className="font-medium text-destructive">
          Session lost: go and check the bench.
        </span>
      )}
      {!window.isSecureContext && (
        <span>
          No desktop notifications over plain http. To get them, run{' '}
          <code>
            ssh -L 8000:localhost:{port} &lt;user&gt;@{window.location.hostname}
          </code>
          , then open http://localhost:8000.
        </span>
      )}
    </div>
  )
}
