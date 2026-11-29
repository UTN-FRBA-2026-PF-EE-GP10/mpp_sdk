import { Check, Download, Lightbulb, Loader2 } from 'lucide-react'
import { useCallback, useEffect, useState } from 'react'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { usePolling } from '@/hooks/usePolling'
import { fetchLamp, fetchSession, type LampStatus } from '@/lib/api'
import {
  createProtocolSession,
  fetchAutoStatus,
  fetchProtocols,
  fetchSetupItems,
  fetchSessionReport,
  sendAutoAction,
  type AutoAction,
  type AutoStatus,
  type ProtocolSession,
  type ProtocolSummary,
} from '@/lib/autoApi'
import {
  AUTO_SESSION_KEY,
  currentLine,
  formatClock,
  formatEstimate,
  LAMP_DEFAULT_PCT,
  progressFraction,
  stateTitle,
  stepFor,
} from '@/lib/measurement'
import { cn } from '@/lib/utils'

const POLL_MS = 1000
const STORE_KEY = AUTO_SESSION_KEY

function readStored(): string | null {
  try {
    return localStorage.getItem(STORE_KEY)
  } catch {
    return null
  }
}

function writeStored(id: string | null) {
  try {
    if (id) localStorage.setItem(STORE_KEY, id)
    else localStorage.removeItem(STORE_KEY)
  } catch {
    // Private window: the page still works, it only cannot resume after a reload.
  }
}

function errorText(e: unknown): string {
  const text = e instanceof Error ? e.message : String(e)
  // Drop the route name the API layer puts in front.
  return text.replace(/^(GET|POST) \S+: /, '')
}

function Stepper({ step }: { step: 1 | 2 | 3 }) {
  const names = ['Setup', 'Measure', 'Report']
  return (
    <ol className="flex items-center gap-2" aria-label="Steps">
      {names.map((name, i) => {
        const n = i + 1
        const done = n < step
        const here = n === step
        return (
          <li
            key={name}
            aria-current={here ? 'step' : undefined}
            className="flex flex-1 items-center gap-2"
          >
            <span
              className={cn(
                'flex size-7 shrink-0 items-center justify-center rounded-full border text-sm font-medium',
                here && 'border-primary bg-primary text-primary-foreground',
                done && 'border-primary text-primary',
                !here && !done && 'text-muted-foreground',
              )}
            >
              {done ? <Check className="size-4" /> : n}
            </span>
            <span
              className={cn('text-sm', here ? 'font-medium' : 'text-muted-foreground')}
            >
              {name}
            </span>
            {n < 3 && <span className="h-px flex-1 bg-border" aria-hidden="true" />}
          </li>
        )
      })}
    </ol>
  )
}

function ErrorLine({ text }: { text: string | null }) {
  if (!text) return null
  return (
    <p role="alert" className="text-sm text-destructive">
      {text}
    </p>
  )
}

function ProtocolCard({
  protocol,
  selected,
  onSelect,
}: {
  protocol: ProtocolSummary
  selected: boolean
  onSelect: () => void
}) {
  return (
    <button
      type="button"
      onClick={onSelect}
      aria-pressed={selected}
      className={cn(
        'flex flex-col items-start gap-1 rounded-xl border p-4 text-left transition-colors hover:bg-muted/50',
        selected && 'border-primary bg-primary/5 ring-2 ring-primary/30',
      )}
    >
      <span className="font-medium">{protocol.title}</span>
      <span className="text-sm text-muted-foreground">
        {protocol.run_count} runs, {formatEstimate(protocol.estimated_s)}
      </span>
      {protocol.needs_lamp && (
        <span className="mt-1 inline-flex items-center gap-1 rounded-full bg-amber-500/15 px-2 py-0.5 text-xs font-medium text-amber-800 dark:text-amber-300">
          <Lightbulb className="size-3" /> Needs the lamp
        </span>
      )}
    </button>
  )
}

function SetupForm({
  onCreated,
}: {
  onCreated: (session: ProtocolSession, needsLamp: boolean) => void
}) {
  const [protocols, setProtocols] = useState<ProtocolSummary[] | null>(null)
  const [loadError, setLoadError] = useState<string | null>(null)
  const [selectedId, setSelectedId] = useState<string | null>(null)
  const [operator, setOperator] = useState('')
  const [lampPct, setLampPct] = useState(LAMP_DEFAULT_PCT)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    let current = true
    fetchProtocols()
      .then((list) => {
        if (!current) return
        setProtocols(list)
        // One choice needs no click.
        if (list.length === 1) setSelectedId(list[0].id)
      })
      .catch((e) => current && setLoadError(errorText(e)))
    return () => {
      current = false
    }
  }, [])

  const selected = protocols?.find((p) => p.id === selectedId) ?? null

  async function create() {
    if (!selected) return
    setBusy(true)
    setError(null)
    try {
      const session = await createProtocolSession({
        protocol_id: selected.id,
        operator: operator.trim() || undefined,
        lamp: selected.needs_lamp ? { power: lampPct / 100 } : undefined,
      })
      onCreated(session, selected.needs_lamp)
    } catch (e) {
      setError(errorText(e))
    } finally {
      setBusy(false)
    }
  }

  return (
    <Card>
      <CardHeader>
        <CardTitle>What do you want to measure?</CardTitle>
        <CardDescription>Pick one. The time is an estimate.</CardDescription>
      </CardHeader>
      <CardContent className="flex flex-col gap-4">
        <ErrorLine text={loadError} />
        {protocols === null && !loadError && (
          <p className="text-sm text-muted-foreground">Loading...</p>
        )}
        <div className="grid gap-3 sm:grid-cols-2">
          {protocols?.map((p) => (
            <ProtocolCard
              key={p.id}
              protocol={p}
              selected={p.id === selectedId}
              onSelect={() => setSelectedId(p.id)}
            />
          ))}
        </div>

        <div className="flex flex-col gap-3 sm:flex-row">
          <label className="flex flex-1 flex-col gap-1 text-sm">
            Your name (optional)
            <input
              type="text"
              value={operator}
              maxLength={100}
              onChange={(e) => setOperator(e.target.value)}
              className="h-9 rounded-lg border bg-background px-3 text-base"
            />
          </label>
          {selected?.needs_lamp && (
            <label className="flex flex-col gap-1 text-sm">
              Lamp power (%)
              <input
                type="number"
                inputMode="numeric"
                min={10}
                max={100}
                step={5}
                value={lampPct}
                onChange={(e) => setLampPct(Number(e.target.value))}
                className="h-9 w-full rounded-lg border bg-background px-3 text-base sm:w-32"
              />
            </label>
          )}
        </div>

        <ErrorLine text={error} />
        <div>
          <Button size="lg" disabled={!selected || busy} onClick={create}>
            {busy && <Loader2 className="animate-spin" />}
            Next: check the bench
          </Button>
        </div>
      </CardContent>
    </Card>
  )
}

function StatusChip({ ok, label }: { ok: boolean; label: string }) {
  return (
    <span
      className={cn(
        'inline-flex items-center gap-1.5 rounded-full border px-3 py-1 text-sm',
        ok ? 'border-emerald-500/40 text-emerald-700 dark:text-emerald-400' : 'text-muted-foreground',
      )}
    >
      {ok ? <Check className="size-4" /> : <Loader2 className="size-4 animate-spin" />}
      {label}
    </span>
  )
}

function Checklist({
  session,
  needsLamp,
  connected,
  starting,
  error,
  onStart,
  onCancel,
}: {
  session: ProtocolSession
  needsLamp: boolean
  connected: boolean
  starting: boolean
  error: string | null
  onStart: () => void
  onCancel: () => void
}) {
  const [ticked, setTicked] = useState<Set<string>>(new Set())
  const [lamp, setLamp] = useState<LampStatus | null>(null)
  const items = session.setup_items
  const all = ticked.size === items.length
  const lampReady = lamp !== null && lamp.available && lamp.link_ok && !lamp.tripped
  const blocker = !connected
    ? 'Waiting for the Pico.'
    : needsLamp && !lampReady
      ? 'Waiting for the lamp dimmer.'
      : !all
        ? 'Tick every item above.'
        : null

  useEffect(() => {
    if (!needsLamp) return
    let current = true
    const poll = () =>
      fetchLamp()
        .then((l) => current && setLamp(l))
        .catch(() => current && setLamp(null))
    poll()
    const timer = setInterval(poll, 3000)
    return () => {
      current = false
      clearInterval(timer)
    }
  }, [needsLamp])

  function toggle(id: string) {
    setTicked((prev) => {
      const next = new Set(prev)
      if (next.has(id)) next.delete(id)
      else next.add(id)
      return next
    })
  }

  return (
    <Card>
      <CardHeader>
        <CardTitle>Check the bench</CardTitle>
        <CardDescription>Do each item, then tick it. The start button opens when all are ticked.</CardDescription>
      </CardHeader>
      <CardContent className="flex flex-col gap-4">
        <ul className="flex flex-col gap-2">
          {items.map((item) => (
            <li key={item.id}>
              <label
                className={cn(
                  'flex cursor-pointer items-start gap-3 rounded-lg border p-3',
                  ticked.has(item.id) && 'border-primary/40 bg-primary/5',
                )}
              >
                <input
                  type="checkbox"
                  checked={ticked.has(item.id)}
                  onChange={() => toggle(item.id)}
                  className="mt-1 size-5 shrink-0"
                />
                <span className="flex flex-col gap-0.5 text-sm">
                  <span className="font-medium">{item.title}</span>
                  <span className="text-muted-foreground">{item.how}</span>
                  <span className="text-muted-foreground">Good when: {item.pass_criteria}</span>
                </span>
              </label>
            </li>
          ))}
        </ul>
        <div className="flex flex-wrap gap-2">
          <StatusChip ok={connected} label={connected ? 'Pico connected' : 'Pico not connected'} />
          {needsLamp && (
            <StatusChip ok={lampReady} label={lampReady ? 'Lamp dimmer ready' : 'Lamp dimmer not ready'} />
          )}
        </div>
        <ErrorLine text={error} />
        <div className="flex flex-wrap items-center gap-2">
          <Button size="lg" disabled={blocker !== null || starting} onClick={onStart}>
            {starting && <Loader2 className="animate-spin" />}
            Start measuring
          </Button>
          {blocker && <span className="text-sm text-muted-foreground">{blocker}</span>}
          <Button
            size="lg"
            variant="outline"
            onClick={() => setTicked(new Set(all ? [] : items.map((i) => i.id)))}
          >
            {all ? 'Clear all' : 'Tick all'}
          </Button>
          <Button size="lg" variant="ghost" onClick={onCancel}>
            Back
          </Button>
        </div>
      </CardContent>
    </Card>
  )
}

function MeasureView({
  status,
  busy,
  error,
  onAction,
  onNew,
}: {
  status: AutoStatus
  busy: boolean
  error: string | null
  onAction: (action: AutoAction) => void
  onNew: () => void
}) {
  const [confirmAbort, setConfirmAbort] = useState(false)
  const frac = progressFraction(status)
  const count = status.item_count ?? 0
  const finished = (status.counts?.done ?? 0) + (status.counts?.skipped ?? 0)
  const state = status.state
  const active = state === 'running'

  return (
    <Card>
      <CardHeader>
        <CardTitle>{stateTitle(state)}</CardTitle>
        <CardDescription>{currentLine(status)}</CardDescription>
      </CardHeader>
      <CardContent className="flex flex-col gap-4">
        <div className="flex flex-col gap-1">
          <div
            role="progressbar"
            aria-valuemin={0}
            aria-valuemax={100}
            aria-valuenow={Math.round(frac * 100)}
            className="h-3 overflow-hidden rounded-full bg-muted"
          >
            <div className="h-full bg-primary transition-all" style={{ width: `${frac * 100}%` }} />
          </div>
          <div className="flex flex-wrap justify-between gap-x-4 text-sm text-muted-foreground">
            <span>
              {finished} of {count} steps done
            </span>
            {(active || state === 'cooling') && <span>About {formatClock(status.eta_s ?? 0)} left</span>}
          </div>
        </div>

        {active && status.current?.lamp_phase === 'warming' && (
          <p className="text-sm text-muted-foreground">The lamp is warming up.</p>
        )}

        {state === 'cooling' && (
          <p className="rounded-lg border bg-muted/50 p-3 text-sm">
            The lamp is off while it cools down.
            {status.current?.cooling_s_left !== undefined &&
              ` About ${formatClock(status.current.cooling_s_left)} left.`}{' '}
            The next step starts by itself.
          </p>
        )}

        {state === 'waiting_operator' && (
          <p className="rounded-lg border border-amber-500/40 bg-amber-500/10 p-3 text-sm">
            Do this step, then press Continue.
          </p>
        )}

        {state === 'paused' && (
          <p className="rounded-lg border border-destructive/40 bg-destructive/10 p-3 text-sm">
            {status.last_error
              ? `${status.last_error}. `
              : 'This measurement did not work. '}
            Try it again, skip it, or stop the whole session.
          </p>
        )}

        {(state === 'failed' || state === 'aborted') && (
          <p className="text-sm text-muted-foreground">
            {state === 'failed' && status.last_error ? `${status.last_error}. ` : ''}
            What was measured is saved. Resume goes on after the last finished item.
          </p>
        )}

        <ErrorLine text={error} />

        <div className="flex flex-wrap gap-2">
          {state === 'waiting_operator' && (
            <Button size="lg" disabled={busy} onClick={() => onAction('continue')}>
              Continue
            </Button>
          )}
          {state === 'paused' && (
            <>
              <Button size="lg" disabled={busy} onClick={() => onAction('retry')}>
                Try again
              </Button>
              <Button size="lg" variant="outline" disabled={busy} onClick={() => onAction('skip')}>
                Skip it
              </Button>
            </>
          )}
          {(state === 'aborted' || state === 'failed') && (
            <>
              <Button size="lg" disabled={busy} onClick={() => onAction('start')}>
                Resume
              </Button>
              <Button size="lg" variant="outline" onClick={onNew}>
                New session
              </Button>
            </>
          )}
          {(state === 'running' || state === 'cooling' || state === 'paused' || state === 'waiting_operator') &&
            (confirmAbort ? (
              <>
                <Button
                  size="lg"
                  variant="destructive"
                  disabled={busy}
                  onClick={() => onAction('abort')}
                >
                  Yes, stop now
                </Button>
                <Button size="lg" variant="ghost" onClick={() => setConfirmAbort(false)}>
                  Keep going
                </Button>
              </>
            ) : (
              <Button size="lg" variant="outline" onClick={() => setConfirmAbort(true)}>
                Stop
              </Button>
            ))}
        </div>
      </CardContent>
    </Card>
  )
}

function ReportView({
  session,
  status,
  onNew,
}: {
  session: ProtocolSession
  status: AutoStatus
  onNew: () => void
}) {
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const skipped = status.counts?.skipped ?? 0

  async function download() {
    setBusy(true)
    setError(null)
    try {
      const blob = await fetchSessionReport(session.id)
      const url = URL.createObjectURL(blob)
      try {
        const a = document.createElement('a')
        a.href = url
        a.download = `${session.id}_report.pdf`
        document.body.appendChild(a)
        a.click()
        a.remove()
      } finally {
        URL.revokeObjectURL(url)
      }
    } catch (e) {
      setError(errorText(e))
    } finally {
      setBusy(false)
    }
  }

  return (
    <Card>
      <CardHeader>
        <CardTitle>All measurements are done</CardTitle>
        <CardDescription>
          All {status.item_count ?? 0} steps finished
          {skipped > 0 ? `, ${skipped} skipped` : ''}. The report has the curves and the results.
        </CardDescription>
      </CardHeader>
      <CardContent className="flex flex-col gap-4">
        <ErrorLine text={error} />
        <div className="flex flex-wrap gap-2">
          <Button size="lg" disabled={busy} onClick={download}>
            {busy ? <Loader2 className="animate-spin" /> : <Download />}
            {busy ? 'Building the report...' : 'Download the report (PDF)'}
          </Button>
          <Button size="lg" variant="outline" onClick={onNew}>
            New session
          </Button>
        </div>
      </CardContent>
    </Card>
  )
}

export function MeasurementPage({ connected }: { connected: boolean }) {
  const [needsLamp, setNeedsLamp] = useState(false)
  const [session, setSession] = useState<ProtocolSession | null>(null)
  const [status, setStatus] = useState<AutoStatus | null>(null)
  const [busy, setBusy] = useState(false)
  const [actionError, setActionError] = useState<string | null>(null)
  const [pollError, setPollError] = useState<string | null>(null)

  const sessionId = session?.id ?? null

  // Pick up a session that is already running (page reload, second tab).
  useEffect(() => {
    const stored = readStored()
    if (!stored) return
    let current = true
    Promise.all([fetchAutoStatus(stored), fetchSession(stored)])
      .then(async ([auto, record]) => {
        if (!current) return
        const setup_items = auto.state === 'idle' ? await fetchSetupItems(stored) : []
        if (!current) return
        setSession({ ...record, setup_items })
        setStatus(auto)
      })
      .catch(() => writeStored(null))
    return () => {
      current = false
    }
  }, [])

  const polling = sessionId !== null && status !== null && status.state !== 'idle' && status.state !== 'done'
  usePolling(
    useCallback(() => fetchAutoStatus(sessionId ?? ''), [sessionId]),
    (s) => {
      // An old action error is stale once the runner moved on.
      if (s.state !== status?.state) setActionError(null)
      setStatus(s)
      setPollError(null)
    },
    (e) => setPollError(`The server does not answer: ${errorText(e)}`),
    POLL_MS,
    polling,
  )

  function created(s: ProtocolSession, lamp: boolean) {
    setNeedsLamp(lamp)
    writeStored(s.id)
    setSession(s)
    setStatus({ state: 'idle', session_id: s.id })
    setActionError(null)
  }

  function reset() {
    writeStored(null)
    setSession(null)
    setStatus(null)
    setActionError(null)
    setPollError(null)
  }

  async function act(action: AutoAction) {
    if (!sessionId) return
    setBusy(true)
    setActionError(null)
    try {
      setStatus(await sendAutoAction(sessionId, action))
    } catch (e) {
      setActionError(errorText(e))
    } finally {
      setBusy(false)
    }
  }

  const state = status?.state ?? null
  const step = stepFor(state)

  return (
    <div className="flex flex-col gap-4">
      <Stepper step={step} />
      <ErrorLine text={pollError} />
      {session === null || status === null ? (
        <SetupForm onCreated={created} />
      ) : state === 'idle' ? (
        <Checklist
          session={session}
          needsLamp={needsLamp}
          connected={connected}
          starting={busy}
          error={actionError}
          onStart={() => act('start')}
          onCancel={reset}
        />
      ) : state === 'done' ? (
        <ReportView session={session} status={status} onNew={reset} />
      ) : (
        <MeasureView status={status} busy={busy} error={actionError} onAction={act} onNew={reset} />
      )}
    </div>
  )
}
