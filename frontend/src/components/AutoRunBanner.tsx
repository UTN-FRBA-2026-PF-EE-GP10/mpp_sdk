import { useCallback, useState } from 'react'
import { usePolling } from '@/hooks/usePolling'
import { fetchAutoCurrent } from '@/lib/autoApi'

/**
 * Shown on the old pages while an automatic session runs. The server
 * refuses manual sweeps, runs, lamp and board settings in that time (409),
 * so the operator gets the reason here instead of a bare error. It asks the
 * runner itself, so it shows even when this browser never saw the session.
 */
export function AutoRunBanner({ onOpen }: { onOpen: () => void }) {
  const [busy, setBusy] = useState(false)
  usePolling(
    useCallback(() => fetchAutoCurrent(), []),
    (c) => setBusy(Boolean(c?.session_id)),
    () => setBusy(false),
    3000,
  )
  if (!busy) return null
  return (
    <div
      role="status"
      className="flex flex-wrap items-center justify-between gap-2 border-b border-amber-500/40 bg-amber-500/10 px-4 py-1.5 text-xs font-medium text-amber-900 dark:text-amber-200 print:hidden"
    >
      <span>
        A measurement session is running. Manual measuring, Lamp on and board settings are off until
        it ends. Lamp Off still works and pauses the session.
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
