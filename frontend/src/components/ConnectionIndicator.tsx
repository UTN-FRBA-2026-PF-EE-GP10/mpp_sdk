import { Menu } from '@base-ui/react/menu'
import { useState } from 'react'
import { statusFromLink } from '@/hooks/useConnectionStatus'
import { fetchLiveSweep } from '@/lib/api'
import { CAPTURE_MODE_LABEL, useCaptureMode, type CaptureMode } from '@/lib/captureMode'
import { cn } from '@/lib/utils'
import type { ConnectionStatus } from '@/types'

const STATUS_LABEL: Record<ConnectionStatus, string> = {
  connecting: 'Checking PICO...',
  connected: 'PICO connected',
  disconnected: 'PICO not connected',
  demo: 'Simulated board', // curve_tracer_server.py --demo, a server-side status - distinct from CaptureMode's client-side 'simulated', see lib/captureMode.ts
}

// 'firmware-replay' ("Replay on the board") needs a real board on the
// other end of a real link - the server's own --demo status ("Simulated
// board") is itself a simulated stand-in with nothing to replay from, so
// it doesn't count.
function firmwareReplayAvailable(status: ConnectionStatus): boolean {
  return status === 'connected'
}

function displayLabel(status: ConnectionStatus, mode: CaptureMode): string {
  if (mode === 'simulated') return CAPTURE_MODE_LABEL.simulated
  if (status === 'demo') return STATUS_LABEL.demo
  if (status === 'connected') return CAPTURE_MODE_LABEL[mode === 'firmware-replay' ? 'firmware-replay' : 'hardware']
  return STATUS_LABEL[status]
}

function dotClass(status: ConnectionStatus, mode: CaptureMode): string {
  if (mode === 'simulated') return 'bg-violet-500'
  if (status === 'demo') return 'bg-sky-500'
  if (status === 'connected') return mode === 'firmware-replay' ? 'bg-indigo-500' : 'bg-emerald-500'
  if (status === 'connecting') return 'bg-amber-500'
  return 'bg-red-500'
}

// No opacity on disabled items: it pushes their explanation below readable
// contrast, so they are greyed by colour instead.
const itemClass =
  'group flex cursor-pointer items-center gap-2 rounded-md px-2.5 py-1.5 text-sm outline-none data-[highlighted]:bg-foreground/10 data-[disabled]:pointer-events-none data-[disabled]:text-muted-foreground'

const descriptionClass =
  'text-xs text-popover-foreground/75 group-data-[disabled]:text-muted-foreground'

/**
 * The connection status pill - and, by clicking it, the three-way capture
 * mode menu (lib/captureMode.ts): 'hardware' ("PICO connected"),
 * 'firmware-replay' ("Replay on the board", needs a live link), 'simulated'
 * ("Demo", fully offline). Only one of the three is ever shown, and the
 * label always matches whichever `source` a curve captured right now
 * would be stamped with - see captureMode.ts's docstring.
 */
export function ConnectionIndicator({
  status,
  link,
}: {
  status: ConnectionStatus
  /** Raw `link` field from the last poll (useConnectionStatus), for the
   * debug readout at the bottom of the menu. Optional so existing
   * callers/tests that only care about `status` still compile - falls
   * back to the one-shot demo-mode check below, or is left out entirely
   * when neither is available. */
  link?: string
}) {
  const { mode, setMode } = useCaptureMode()
  const label = displayLabel(status, mode)
  const dot = dotClass(status, mode)
  const pulsing = mode === 'simulated' || status === 'connected' || status === 'demo'

  // In 'hardware'/'firmware-replay' the background link poll (see
  // useConnectionStatus) keeps `status` live, so it already answers
  // whether 'firmware-replay' can be selected. In 'simulated' mode that
  // poll is stopped outright - demo mode promises no background network
  // activity - so `status` is whatever it was the moment demo mode was
  // entered, not the truth. A one-shot check, fired only when this menu
  // is actually opened, is demo mode's only source of truth for this;
  // `null` (never opened, or still in flight) reads as unavailable, same
  // as a failed check - "Replay on the board" must never be selectable on
  // stale or missing information.
  const [demoLink, setDemoLink] = useState<{ status: ConnectionStatus; link: string } | null>(
    null,
  )
  const replayAvailable =
    mode === 'simulated'
      ? demoLink !== null && firmwareReplayAvailable(demoLink.status)
      : firmwareReplayAvailable(status)

  function handleOpenChange(open: boolean) {
    if (!open || mode !== 'simulated') return
    fetchLiveSweep()
      .then((data) => setDemoLink({ status: statusFromLink(data.link), link: data.link }))
      .catch(() => setDemoLink({ status: 'disconnected', link: '' }))
  }

  // The raw link text for the debug readout at the bottom of the menu:
  // the one-shot check's answer in 'simulated' mode (see handleOpenChange
  // above - the background poll is stopped there), otherwise whatever the
  // caller's own poll last saw. Never shown when there is nothing to show.
  const rawLink = mode === 'simulated' ? (demoLink?.link ?? '') : (link ?? '')

  return (
    <Menu.Root onOpenChange={handleOpenChange}>
      <Menu.Trigger
        aria-label={`Capture mode: ${label}. Click to change.`}
        title="Click to change capture mode"
        className={cn(
          'flex cursor-pointer items-center gap-2 rounded-full border px-3 py-1 text-sm text-muted-foreground transition-colors',
          'hover:bg-muted hover:text-foreground',
          'outline-none focus-visible:ring-3 focus-visible:ring-ring/50',
          mode === 'simulated' &&
            'border-violet-500/40 bg-violet-500/10 text-violet-700 dark:text-violet-300',
          mode === 'firmware-replay' &&
            status === 'connected' &&
            'border-indigo-500/40 bg-indigo-500/10 text-indigo-700 dark:text-indigo-300',
        )}
      >
        <span className="relative flex size-2.5">
          {pulsing && (
            <span
              className={cn(
                'absolute inline-flex size-full animate-ping rounded-full opacity-60',
                dot,
              )}
            />
          )}
          <span className={cn('relative inline-flex size-2.5 rounded-full', dot)} />
        </span>
        {label}
      </Menu.Trigger>
      <Menu.Portal>
        <Menu.Positioner align="end" sideOffset={6} className="z-50">
          <Menu.Popup className="min-w-56 rounded-lg border border-foreground/30 bg-popover p-1 text-popover-foreground shadow-xl shadow-black/20 outline-none dark:shadow-black/70">
            <Menu.RadioGroup
              value={mode}
              onValueChange={(value) => setMode(value as CaptureMode)}
            >
              <Menu.RadioItem value="hardware" closeOnClick className={itemClass}>
                <div className="flex flex-col">
                  <span>{CAPTURE_MODE_LABEL.hardware}</span>
                  <span className={descriptionClass}>
                    Live measurement off a real panel.
                  </span>
                </div>
              </Menu.RadioItem>
              <Menu.RadioItem
                value="firmware-replay"
                disabled={!replayAvailable}
                closeOnClick
                className={itemClass}
              >
                <div className="flex flex-col">
                  <span>{CAPTURE_MODE_LABEL['firmware-replay']}</span>
                  <span className={descriptionClass}>
                    {replayAvailable
                      ? 'Real board, a curve replayed from the firmware.'
                      : 'Needs a live link to the Pi.'}
                  </span>
                </div>
              </Menu.RadioItem>
              <Menu.RadioItem value="simulated" closeOnClick className={itemClass}>
                <div className="flex flex-col">
                  <span>Demo</span>
                  <span className={descriptionClass}>
                    No board - bundled sample data only.
                  </span>
                </div>
              </Menu.RadioItem>
            </Menu.RadioGroup>
            {rawLink && (
              // Unobtrusive debug readout, not a status: the raw `link`
              // field folds "ok" and "waiting for sweep" into the same
              // "PICO connected" label above (see useConnectionStatus),
              // so this is the only place either can still be told apart
              // from the other - e.g. to confirm a sweep really is idle.
              <div className="mt-1 border-t border-foreground/15 px-2.5 pt-1.5 text-xs text-popover-foreground/75">
                Raw link: <span className="font-mono">{rawLink}</span>
              </div>
            )}
          </Menu.Popup>
        </Menu.Positioner>
      </Menu.Portal>
    </Menu.Root>
  )
}
