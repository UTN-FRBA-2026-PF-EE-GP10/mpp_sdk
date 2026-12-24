import { useEffect, useRef, useState } from 'react'
import { beep, desktopNotice, startTicker } from '@/lib/alerts'
import { fetchAutoCurrent, fetchAutoStatus, type AutoState } from '@/lib/autoApi'
import { stateTitle } from '@/lib/measurement'

const TICK_MS = 1000
const POLL_TICKS = 2
const REPEAT_TICKS = 20
const WAITING: AutoState[] = ['waiting_operator', 'paused']
const ENDED: AutoState[] = ['done', 'failed']

/**
 * Calls the operator back when the automatic session needs them or ends. It
 * stays mounted on every page and polls by itself.
 */
export function OperatorAlerts() {
  const [state, setState] = useState<AutoState | null>(null)
  const [muted, setMuted] = useState(false)
  const mutedRef = useRef(muted)

  useEffect(() => {
    const title = document.title
    let sessionId: string | null = null
    let seen = ''
    let alert: string | null = null
    let ended = false
    let ticks = 0
    let waited = 0
    let polling = false
    let cancelled = false

    function sound() {
      if (!mutedRef.current) beep()
    }

    function stopAlert() {
      alert = null
      document.title = title
    }

    async function poll() {
      const current = await fetchAutoCurrent()
      const id = current?.session_id ?? sessionId
      if (!id) return
      const status = await fetchAutoStatus(id)
      if (cancelled) return
      sessionId = id
      setState(status.state)
      const key = `${id} ${status.state} ${status.item_index}`
      if (key === seen) return
      seen = key
      stopAlert()
      ended = ENDED.includes(status.state)
      if (!ended && !WAITING.includes(status.state)) return
      alert = stateTitle(status.state)
      waited = 0
      sound()
      desktopNotice(alert, status.message ?? '')
    }

    function tick() {
      ticks += 1
      if (alert) {
        document.title = ticks % 2 ? `*** ${alert} ***` : title
        waited += 1
        if (!ended && waited % REPEAT_TICKS === 0) sound()
      }
      if (ticks % POLL_TICKS === 0 && !polling) {
        polling = true
        poll()
          .catch(() => {}) // server or network down: the next poll tries again
          .finally(() => (polling = false))
      }
    }

    // An end needs no action, so looking at the page is enough to stop it.
    function acknowledge() {
      if (ended) stopAlert()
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

  if (!state || !(state === 'running' || state === 'cooling' || WAITING.includes(state))) return null
  const port = window.location.port || '80'
  return (
    <div className="flex flex-wrap items-center gap-x-3 gap-y-1 border-b px-4 py-1 text-xs text-muted-foreground print:hidden">
      <button
        type="button"
        onClick={() => {
          mutedRef.current = !muted
          setMuted(!muted)
        }}
        className="rounded-md border px-2 py-0.5 hover:bg-muted"
      >
        {muted ? 'Sound is off' : 'Sound is on'}
      </button>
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
