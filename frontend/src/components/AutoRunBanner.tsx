import { useCallback, useState } from 'react'
import { usePolling } from '@/hooks/usePolling'
import { fetchAutoStatus, type AutoState } from '@/lib/autoApi'
import { AUTO_SESSION_KEY } from '@/lib/measurement'

const BUSY: AutoState[] = ['running', 'cooling', 'waiting_operator', 'paused']

function storedId(): string | null {
  try {
    return localStorage.getItem(AUTO_SESSION_KEY)
  } catch {
    return null
  }
}

/**
 * Shown on the old pages while an automatic session runs. The server
 * refuses manual sweeps, runs, lamp and board settings in that time (409),
 * so the operator gets the reason here instead of a bare error.
 */
export function AutoRunBanner({ onOpen }: { onOpen: () => void }) {
  const [busy, setBusy] = useState(false)
  const id = storedId()
  usePolling(
    useCallback(() => fetchAutoStatus(id ?? ''), [id]),
    (s) => setBusy(BUSY.includes(s.state)),
    () => setBusy(false),
    3000,
    id !== null,
  )
  if (!busy) return null
  return (
    <div
      role="status"
      className="flex flex-wrap items-center justify-between gap-2 border-b border-amber-500/40 bg-amber-500/10 px-4 py-1.5 text-xs font-medium text-amber-900 dark:text-amber-200 print:hidden"
    >
      <span>
        A measurement session is running. Manual measuring, lamp and board settings are off until it
        ends.
      </span>
      <button
        type="button"
        onClick={onOpen}
        className="rounded-md border border-amber-500/40 px-2 py-0.5 hover:bg-amber-500/20"
      >
        Go to Measurement
      </button>
    </div>
  )
}
