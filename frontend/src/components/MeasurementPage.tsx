import { Check, Download, Lightbulb, Loader2, X } from 'lucide-react'
import { positionLabel, usePositions } from '@/lib/positions'
import { useCallback, useEffect, useRef, useState } from 'react'
import { AnglePicker } from '@/components/AnglePicker'
import { ResultsSummary } from '@/components/ResultsSummary'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { usePolling } from '@/hooks/usePolling'
import { unlockAlerts } from '@/lib/alerts'
import { fetchLamp, fetchPicoConfig, fetchSession, fetchSessions, type LampStatus, type PicoConfig } from '@/lib/api'
import { ApiError } from '@/lib/apiError'
import {
  createProtocolSession,
  fetchAutoCurrent,
  fetchAutoStatus,
  fetchPlanEstimate,
  fetchProtocols,
  fetchSetupItems,
  fetchSessionBundle,
  fetchSessionReport,
  sendAutoAction,
  type AutoAction,
  type AutoStatus,
  type PlanEstimate,
  type ProtocolSession,
  type ProtocolSummary,
  type RunningSession,
} from '@/lib/autoApi'
import { formatCapturedAt } from '@/lib/format'
import type { SessionSummary } from '@/lib/sessions'
import { ANGLES_MAX, PASSES_MAX, blockAngles, distinctAngles, parseAngles, parsePasses } from '@/lib/angles'
import { MAX_DISTANCE_CM, parseDistanceCm } from '@/lib/distance'
import {
  LAMP_BOARD_MAX_PCT,
  LAMP_SESSION_DEFAULT_ALPHA_DEG,
  LAMP_SESSION_DYNAMIC_DEFAULT_PCT,
  LAMP_SESSION_MIN_ALPHA_DEG,
  powerForAlpha,
} from '@/lib/lamp'
import {
  AUTO_SESSION_KEY,
  currentLine,
  formatEstimate,
  formatEta,
  usableText,
  KNOWN_STATES,
  plainSetupItems,
  stateTitle,
  stepFor,
  upperFirst,
} from '@/lib/measurement'
import { cn } from '@/lib/utils'
import { getMeasurementKindInfo } from '@/types'

const POLL_MS = 1000
const RETRY_MS = 3000
/** The angle campaign: the protocol the start screen recommends. */
const RECOMMENDED_ID = 'two-panel-angles-passes'

function readStored(): string | null {
  try {
    return localStorage.getItem(AUTO_SESSION_KEY)
  } catch {
    return null
  }
}

function writeStored(id: string | null) {
  try {
    if (id) localStorage.setItem(AUTO_SESSION_KEY, id)
    else localStorage.removeItem(AUTO_SESSION_KEY)
  } catch {
    // Private window: the page still works, it only cannot resume after a reload.
  }
}

function percentAt(alphaDeg: number): number {
  return Math.floor(powerForAlpha((alphaDeg * Math.PI) / 180) * 100 + 1e-6)
}

function errorText(e: unknown): string {
  const text = e instanceof Error ? e.message : String(e)
  // Drop the route name the API layer puts in front.
  const plain = text.replace(/^(GET|POST) \S+: /, '')
  if (/already running/i.test(plain)) {
    return 'Another measurement session is still running on this bench. Stop it first.'
  }
  return plain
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
  useLamp,
  onSelect,
  recommended = false,
}: {
  recommended?: boolean
  useLamp: boolean
  protocol: ProtocolSummary
  selected: boolean
  onSelect: () => void
}) {
  const lit = useLamp || protocol.needs_lamp
  return (
    <button
      type="button"
      onClick={onSelect}
      aria-pressed={selected}
      className={cn(
        'flex flex-col items-start gap-1 rounded-xl border p-4 text-left transition-colors hover:bg-muted/50',
        selected && 'border-primary bg-primary/5 ring-2 ring-primary/30',
        recommended && 'gap-2 p-5',
      )}
    >
      {recommended && (
        <span className="rounded-full bg-primary px-2 py-0.5 text-xs font-medium text-primary-foreground">
          Recommended
        </span>
      )}
      <span className={cn('font-medium', recommended && 'text-lg')}>{protocol.title}</span>
      {recommended && (
        <span className="text-sm">
          You set panel B to each angle when the screen asks. The bench does the rest.
        </span>
      )}
      <span className={cn(recommended ? 'text-xl font-semibold' : 'text-sm text-muted-foreground')}>
        {protocol.run_count} measurements,{' '}
        {formatEstimate(lit ? (protocol.estimated_s_with_lamp ?? protocol.estimated_s) : protocol.estimated_s)}
        {lit && ' with the lamp'}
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
  const [useLamp, setUseLamp] = useState(true)
  const [distanceText, setDistanceText] = useState('')
  // null keeps the default angle until the operator types a value.
  const [ownLampText, setLampText] = useState<string | null>(null)
  const [capPct, setCapPct] = useState<number | null>(null)
  // null keeps the default of the protocol until the operator types.
  const [ownAnglesText, setAnglesText] = useState<string | null>(null)
  const [ownPassesText, setPassesText] = useState<string | null>(null)
  // The type and the angle list apply only to a protocol that is `by_angle`.
  const [type, setType] = useState<'baseline' | 'tilted' | 'dimmed'>('tilted')
  const [ownAngleList, setAngleList] = useState<number[] | null>(null)
  const [angleDraft, setAngleDraft] = useState('')
  const positions = usePositions()
  const [estimate, setEstimate] = useState<{ key: string; value: PlanEstimate } | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    let current = true
    fetchProtocols()
      .then((list) => {
        if (!current) return
        setProtocols(list)
        // The recommended card, or the only choice, needs no click.
        const first = list.find((p) => p.id === RECOMMENDED_ID) ?? (list.length === 1 ? list[0] : null)
        if (first) setSelectedId(first.id)
      })
      .catch((e) => current && setLoadError(errorText(e)))
    return () => {
      current = false
    }
  }, [])

  useEffect(() => {
    let current = true
    fetchLamp()
      .then((s) => {
        if (!current || !Number.isFinite(s.max_power)) return
        setCapPct(Math.floor(s.max_power * 100 + 1e-6))
      })
      // Without the cap the operator types a value and the server checks it.
      .catch(() => {})
    return () => {
      current = false
    }
  }, [])

  const selected = protocols?.find((p) => p.id === selectedId) ?? null
  // Dynamic presets start higher than static ones: their low plateaus scale from
  // this level and would be too dim from a moderate one.
  // A preset with its own lamp level. The operator may still type up to the cap.
  const presetPower = selected?.lamp_power ?? null
  const dynamic = selected?.needs_lamp === true && presetPower === null
  const maxPct =
    dynamic || presetPower !== null
      ? (capPct ?? 100)
      : Math.min(capPct ?? 100, percentAt(LAMP_SESSION_MIN_ALPHA_DEG))
  const defaultPct = percentAt(LAMP_SESSION_DEFAULT_ALPHA_DEG)
  const dynamicText = capPct === null ? '' : String(Math.min(capPct, LAMP_SESSION_DYNAMIC_DEFAULT_PCT))
  const staticText = String(Math.min(defaultPct, maxPct))
  const presetText = String(Math.min(Math.round((presetPower ?? 0) * 100), maxPct))
  const byAngle = selected?.by_angle === true
  const dimmed = byAngle && type === 'dimmed'
  // A dimmed level has no sensible default: the operator types it.
  const defaultText = dimmed ? '' : presetPower !== null ? presetText : dynamic ? dynamicText : staticText
  const lampText = ownLampText ?? defaultText
  const lampPct = Number(lampText)
  const lampOn = selected !== null && (selected.needs_lamp || useLamp)
  const lampBad =
    lampOn && (lampText.trim() === '' || !Number.isFinite(lampPct) || lampPct < 1 || lampPct > maxPct)
  const distance = parseDistanceCm(distanceText)

  const blocks = selected?.block_angles ?? null
  // A free list starts with the positions of the rig, if one campaign can hold them.
  const rigAngles =
    byAngle && positions && positions.length <= ANGLES_MAX ? positions.map((p) => p.angle) : null
  const defaultAngles = rigAngles ?? (blocks ? distinctAngles(blocks) : [])
  const anglesText = ownAnglesText ?? defaultAngles.join(', ')
  const angleList = ownAngleList ?? defaultAngles
  const listAngles = type === 'baseline' ? [90] : angleList.length > 0 ? angleList : null
  const angles = !blocks
    ? null
    : byAngle
      ? listAngles
      : parseAngles(anglesText, defaultAngles.length)
  const draft = /^\d{1,2}$/.test(angleDraft) && Number(angleDraft) <= 90 ? Number(angleDraft) : null
  const passesText = ownPassesText ?? String(selected?.passes ?? '')
  const passes = selected?.passes ? parsePasses(passesText) : null
  const planBad = (blocks !== null && angles === null) || (!!selected?.passes && passes === null)
  const typed =
    rigAngles !== null ||
    ownAnglesText !== null ||
    ownPassesText !== null ||
    (byAngle && (ownAngleList !== null || type === 'baseline'))
  const planAngles = blocks && angles ? (byAngle ? angles : blockAngles(blocks, angles)) : undefined
  // One string, so the effect below runs only when the request changes.
  const estimateKey =
    selected && typed && !planBad
      ? JSON.stringify([selected.id, planAngles ?? [], passes, lampOn])
      : null
  const shownEstimate = estimate && estimate.key === estimateKey ? estimate.value : null

  useEffect(() => {
    if (estimateKey === null) return
    let current = true
    const [id, b_angles, n, use_lamp] = JSON.parse(estimateKey) as [string, number[], number | null, boolean]
    fetchPlanEstimate(id, { b_angles, passes: n ?? undefined, use_lamp })
      .then((value) => current && setEstimate({ key: estimateKey, value }))
      // Without an estimate the card keeps the default numbers; create reports errors.
      .catch(() => {})
    return () => {
      current = false
    }
  }, [estimateKey])

  function select(id: string) {
    setSelectedId(id)
    setAnglesText(null)
    setPassesText(null)
    setType('tilted')
    setAngleList(null)
    setAngleDraft('')
  }

  function addAngle(angle: number) {
    if (angleList.length < ANGLES_MAX && !angleList.includes(angle)) setAngleList([...angleList, angle])
    setAngleDraft('')
  }

  function lampLevel() {
    // Untouched preset level: let the server fill it in, under its cap.
    if (presetPower !== null && ownLampText === null) return undefined
    if (!dynamic && ownLampText === null && defaultPct <= maxPct) return { alpha_deg: LAMP_SESSION_DEFAULT_ALPHA_DEG }
    return { power: lampPct / 100 }
  }

  async function create() {
    if (!selected) return
    setBusy(true)
    setError(null)
    try {
      const session = await createProtocolSession({
        protocol_id: selected.id,
        operator: operator.trim() || undefined,
        lamp: lampOn ? lampLevel() : undefined,
        distance_cm: distance ?? undefined,
        b_angles: ownAnglesText !== null || byAngle ? planAngles : undefined,
        passes: passes ?? undefined,
        dimmed: dimmed || undefined,
      })
      onCreated(session, lampOn)
    } catch (e) {
      setError(errorText(e))
    } finally {
      setBusy(false)
    }
  }

  const recommended = protocols?.find((p) => p.id === RECOMMENDED_ID)
  const others = protocols?.filter((p) => p !== recommended) ?? []
  const card = (p: ProtocolSummary) => (
    <ProtocolCard
      key={p.id}
      protocol={p}
      selected={p.id === selectedId}
      recommended={p === recommended}
      useLamp={useLamp}
      onSelect={() => select(p.id)}
    />
  )
  const otherCards = <div className="grid gap-3 sm:grid-cols-2">{others.map(card)}</div>

  return (
    <Card>
      <CardHeader>
        <CardTitle>What do you want to measure?</CardTitle>
        <CardDescription>Times are estimates.</CardDescription>
      </CardHeader>
      <CardContent className="flex flex-col gap-4">
        <ErrorLine text={loadError} />
        {protocols === null && !loadError && (
          <p className="text-sm text-muted-foreground">Loading...</p>
        )}
        {recommended ? (
          <>
            {card(recommended)}
            {others.length > 0 && (
              <details>
                <summary className="min-h-11 cursor-pointer content-center text-sm font-medium">
                  Other measurements
                </summary>
                <div className="pt-2">{otherCards}</div>
              </details>
            )}
          </>
        ) : (
          otherCards
        )}

        <div className="flex flex-col gap-3 sm:flex-row">
          <label className="flex flex-1 flex-col gap-1 text-sm">
            Your name (optional)
            <input
              type="text"
              value={operator}
              maxLength={100}
              onChange={(e) => setOperator(e.target.value)}
              className="h-11 rounded-lg border bg-background px-3 text-base"
            />
          </label>
          <label className="flex flex-col gap-1 text-sm">
            Lamp to panel distance (cm, optional)
            <input
              type="number"
              inputMode="decimal"
              min={0}
              max={MAX_DISTANCE_CM}
              value={distanceText}
              onChange={(e) => setDistanceText(e.target.value)}
              aria-invalid={distance === null}
              className="h-11 w-full rounded-lg border bg-background px-3 text-base sm:w-32"
            />
            {distance === null && (
              <span className="text-destructive">Distance: above 0, at most {MAX_DISTANCE_CM} cm</span>
            )}
          </label>
          {lampOn && (
            <label className="flex flex-col gap-1 text-sm">
              Lamp power (%)
              <input
                type="number"
                inputMode="numeric"
                min={1}
                max={maxPct}
                step={1}
                value={lampText}
                onChange={(e) => setLampText(e.target.value)}
                aria-invalid={lampBad}
                className="h-11 w-full rounded-lg border bg-background px-3 text-base sm:w-32"
              />
              {lampBad && <span className="text-destructive">Lamp power: enter 1 to {maxPct} percent</span>}
              {!lampBad && lampPct > LAMP_BOARD_MAX_PCT && (
                <span role="alert" className="max-w-xs text-amber-800 dark:text-amber-300">
                  Above {LAMP_BOARD_MAX_PCT} percent the lamp takes more than 1000 W: above the board and
                  fuse rating (estimate).
                </span>
              )}
            </label>
          )}
        </div>

        {selected && blocks && (
          <div className="flex flex-col gap-2 text-sm">
            {byAngle && (
              <label className="flex flex-col gap-1">
                Type
                <select
                  value={type}
                  onChange={(e) => {
                    setType(e.target.value as typeof type)
                    setLampText(null)
                  }}
                  className="h-11 rounded-lg border bg-background px-3 text-base sm:w-48"
                >
                  {(['baseline', 'tilted', 'dimmed'] as const).map((k) => (
                    <option key={k} value={k}>
                      {getMeasurementKindInfo(k).title}
                    </option>
                  ))}
                </select>
                <span className="text-muted-foreground">
                      {getMeasurementKindInfo(type).description}
                      {type === 'tilted' && ' Keep 90 in the list as the reference.'}
                    </span>
              </label>
            )}
            {byAngle && type !== 'baseline' && (
              <div className="flex flex-col gap-2">
                <span>Panel B angles (degrees)</span>
                <ul className="flex flex-wrap gap-2">
                  {angleList.map((a) => (
                    <li key={a}>
                      <Button
                        variant="outline"
                        size="sm"
                        aria-label={`Remove ${positions?.some((p) => p.angle === a) ? positionLabel(a, positions) : `${a} degrees`}`}
                        onClick={() => setAngleList(angleList.filter((x) => x !== a))}
                      >
                        {positionLabel(a, positions)} <X />
                      </Button>
                    </li>
                  ))}
                </ul>
                {angleList.length < ANGLES_MAX && (
                  <div className="flex flex-wrap items-center gap-2">
                    <AnglePicker
                      label="Add panel B angle"
                      value={angleDraft}
                      onChange={(value, picked) =>
                        picked ? addAngle(Number(value)) : setAngleDraft(value)
                      }
                      className="h-11"
                    />
                    {angleDraft !== '' && (
                      <Button
                        variant="secondary"
                        disabled={draft === null || angleList.includes(draft)}
                        onClick={() => draft !== null && addAngle(draft)}
                      >
                        Add
                      </Button>
                    )}
                  </div>
                )}
                {angleList.length === 0 && (
                  <span className="text-destructive">Add 1 to {ANGLES_MAX} angles</span>
                )}
              </div>
            )}
            <div className="flex flex-col gap-3 sm:flex-row">
              {!byAngle && <label className="flex flex-1 flex-col gap-1">
                Panel B angles (degrees)
                <input
                  type="text"
                  value={anglesText}
                  onChange={(e) => setAnglesText(e.target.value)}
                  aria-invalid={angles === null}
                  className="h-11 rounded-lg border bg-background px-3 text-base"
                />
                {angles === null && (
                  <span className="text-destructive">
                    Enter {defaultAngles.length} different whole numbers from 0 to 90, separated by
                    commas
                  </span>
                )}
              </label>}
              {!!selected.passes && (
                <label className="flex flex-col gap-1">
                  Passes
                  <input
                    type="number"
                    inputMode="numeric"
                    min={1}
                    max={PASSES_MAX}
                    value={passesText}
                    onChange={(e) => setPassesText(e.target.value)}
                    aria-invalid={passes === null}
                    className="h-11 w-full rounded-lg border bg-background px-3 text-base sm:w-32"
                  />
                  {passes === null && (
                    <span className="text-destructive">Passes: 1 to {PASSES_MAX}</span>
                  )}
                </label>
              )}
            </div>
            {shownEstimate && (
              <p className="text-muted-foreground">
                With these values: {shownEstimate.run_count} measurements and{' '}
                {shownEstimate.sweep_count} reference curves, {formatEstimate(shownEstimate.estimated_s)}
              </p>
            )}
          </div>
        )}

        {selected && !selected.needs_lamp && (
          <label className="flex items-center gap-2 text-sm">
            <input
              type="checkbox"
              checked={useLamp}
              onChange={(e) => setUseLamp(e.target.checked)}
              className="size-5"
            />
            Use the lamp around each measurement
          </label>
        )}

        <ErrorLine text={error} />
        <div>
          <Button size="lg" className="min-h-11" disabled={!selected || busy || lampBad || planBad || distance === null} onClick={create}>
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
  const items = plainSetupItems(session.setup_items, needsLamp)
  const all = ticked.size === items.length
  // The Pi keeps the voltage range between sessions, so it can be left from
  // another panel setup. Only warn: the operator changes it.
  const needRange = session.setup_items.find((i) => i.id === 'adc-range')?.expected ?? null
  const [pico, setPico] = useState<PicoConfig | null>(null)
  const wrongRange =
    needRange !== null &&
    pico !== null &&
    [pico.vin_range, pico.vout_range].some(
      (r) => String(r).toLowerCase() !== needRange.toLowerCase(),
    )
  // The dimmer answers without mains too, so "link ok" alone would show it as ready.
  const noMains = lamp !== null && lamp.available && lamp.link_ok && lamp.mains === false
  const lampReady = lamp !== null && lamp.available && lamp.link_ok && !lamp.tripped && !noMains
  const blocker = !connected
    ? 'The board is not connected. Power it and plug in the probe.'
    : needsLamp && noMains
      ? 'The lamp dimmer has no mains power. Plug it in.'
      : needsLamp && !lampReady
      ? (lamp?.error ?? 'Waiting for the lamp dimmer.')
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

  useEffect(() => {
    if (needRange === null) return
    let current = true
    Promise.resolve()
      .then(() => fetchPicoConfig())
      // Without an answer there is no warning: the checklist item still asks.
      .then((r) => current && setPico(r.config))
      .catch(() => {})
    return () => {
      current = false
    }
  }, [needRange])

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
        <CardDescription>Do each item, then tick it.</CardDescription>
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
        {wrongRange && pico && (
          <p role="alert" className="rounded-lg border border-amber-500/50 bg-amber-500/10 p-3 text-sm">
            Wrong voltage range. The Pi has {upperFirst(String(pico.vin_range))} (input) and{' '}
            {upperFirst(String(pico.vout_range))} (output). This measurement needs {needRange}. Change it in Tools,
            Pico Config, then open Measure again.
          </p>
        )}
        <ErrorLine text={error} />
        <div className="flex flex-wrap items-center gap-2">
          <Button size="lg" className="min-h-11" disabled={blocker !== null || starting} onClick={onStart}>
            {starting && <Loader2 className="animate-spin" />}
            Start measuring
          </Button>
          {blocker && <span className="text-sm text-muted-foreground">{blocker}</span>}
          <Button
            size="lg" className="min-h-11"
            variant="ghost"
            onClick={() => setTicked(new Set(all ? [] : items.map((i) => i.id)))}
          >
            {all ? 'Clear all' : 'Tick all'}
          </Button>
          <Button size="lg" className="min-h-11" variant="ghost" onClick={onCancel}>
            Back
          </Button>
        </div>
      </CardContent>
    </Card>
  )
}

/** Fetches the PDF and hands it to the browser. */
function useReportDownload(sessionId: string, kind: 'pdf' | 'bundle' = 'pdf') {
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)

  async function download() {
    setBusy(true)
    setError(null)
    try {
      const blob = await (kind === 'bundle' ? fetchSessionBundle : fetchSessionReport)(sessionId)
      const url = URL.createObjectURL(blob)
      try {
        const a = document.createElement('a')
        a.href = url
        a.download = kind === 'bundle' ? `${sessionId}_bundle.zip` : `${sessionId}_report.pdf`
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
  return { busy, error, download }
}

function Hint({ children }: { children: string }) {
  return <p className="text-xs text-muted-foreground">{children}</p>
}

/** Ids of the measurement runs in the plan, without reference curves and angle changes. */
function runIdsOf(record: unknown): string[] {
  const items = (record as { plan?: { items?: { id: string; kind?: string }[] } }).plan?.items
  return items?.filter((i) => i.kind === 'run').map((i) => i.id) ?? []
}

/** Finished and total count. Measurements when the plan is known, else plan steps. */
function progressCount(status: AutoStatus, runIds: string[]) {
  const results = status.results
  if (results && runIds.length > 0) {
    const finished = runIds.filter((id) => results[id] === 'done' || results[id] === 'skipped').length
    return { finished, total: runIds.length, unit: 'measurements' }
  }
  const finished = (status.counts?.done ?? 0) + (status.counts?.skipped ?? 0)
  return { finished, total: status.item_count ?? 0, unit: 'steps done' }
}

function MeasureView({
  status,
  runIds,
  sessionId,
  busy,
  offline,
  error,
  onAction,
  onNew,
}: {
  status: AutoStatus
  runIds: string[]
  sessionId: string
  busy: boolean
  offline: boolean
  error: string | null
  onAction: (action: AutoAction) => void
  onNew: () => void
}) {
  const [confirmAbort, setConfirmAbort] = useState(false)
  const headRef = useRef<HTMLDivElement>(null)
  const report = useReportDownload(sessionId)
  const { finished, total, unit } = progressCount(status, runIds)
  // The bar follows the same count as the number under it.
  const frac = total > 0 ? Math.min(1, finished / total) : 0
  const state = status.state
  const active = state === 'running'
  const known = KNOWN_STATES.includes(state)
  const canStop =
    state === 'running' || state === 'cooling' || state === 'paused' || state === 'waiting_operator' || !known
  const eta = formatEta(status.eta_s)
  const off = busy || offline
  const waiting = state === 'waiting_operator'
  // The server counts plan steps here, which differs from the measurement count below.
  const line = currentLine(status).replace(/\s*\(step \d+ of \d+\)/, '')

  // The operator must notice a card that waits for them.
  useEffect(() => {
    if (state === 'waiting_operator' || state === 'paused') headRef.current?.focus()
  }, [state])

  return (
    <Card aria-live="polite">
      <CardHeader>
        <div ref={headRef} tabIndex={-1} className="outline-none">
          <CardTitle>{stateTitle(state)}</CardTitle>
        </div>
        {/* What the operator must do is the biggest text of the screen. */}
        <CardDescription className={cn(waiting && 'text-2xl font-semibold text-foreground')}>
          {line}
        </CardDescription>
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
          <p className="text-muted-foreground">
            <span className={cn('font-semibold text-foreground', waiting ? 'text-base' : 'text-3xl')}>
              {finished}
            </span>{' '}
            of {total} {unit}
            {(active || state === 'cooling' || waiting || state === 'paused') && eta && `, ${eta.charAt(0).toLowerCase()}${eta.slice(1)}`}
          </p>
        </div>

        {active && status.current?.lamp_phase === 'warming' && (
          <p className="text-sm text-muted-foreground">The lamp is warming up.</p>
        )}

        {state === 'cooling' && (
          <p className="rounded-lg border bg-muted/50 p-3 text-sm">
            The lamp is off. Wait. It starts again by itself.
          </p>
        )}

        {state === 'paused' && (
          <p className="rounded-lg border border-destructive/40 bg-destructive/10 p-3 text-sm">
            {usableText(status.last_error)
              ? `${upperFirst(usableText(status.last_error) as string)}. `
              : 'This measurement did not work. '}
            Try it again, skip it, or stop the whole session.
          </p>
        )}

        {(state === 'failed' || state === 'aborted') && (
          <p className="text-sm text-muted-foreground">
            {state === 'failed' && usableText(status.last_error) ? `${upperFirst(usableText(status.last_error) as string)}. ` : ''}
            What was measured is saved. Resume goes on after the last finished measurement.
          </p>
        )}

        {!known && (
          <p className="rounded-lg border bg-muted/50 p-3 text-sm">
            The workbench reports a state this page does not know. You can stop the session.
          </p>
        )}

        <ErrorLine text={error} />
        <ErrorLine text={report.error} />

        <div className="flex flex-wrap gap-2">
          {state === 'waiting_operator' && (
            <Button size="lg" className="min-h-11" disabled={off} onClick={() => onAction('continue')}>
              Continue
            </Button>
          )}
          {state === 'paused' && (
            <>
              <Button size="lg" className="min-h-11" disabled={off} onClick={() => onAction('retry')}>
                Try again
              </Button>
              <Button size="lg" className="min-h-11" variant="outline" disabled={off} onClick={() => onAction('skip')}>
                Skip it
              </Button>
            </>
          )}
          {(state === 'aborted' || state === 'failed') && (
            <>
              <Button size="lg" className="min-h-11" disabled={off} onClick={() => onAction('start')}>
                Resume
              </Button>
              <Button size="lg" className="min-h-11" variant="outline" disabled={report.busy} onClick={report.download}>
                <Download /> Get the report
              </Button>
              <Button size="lg" className="min-h-11" variant="outline" onClick={onNew}>
                New session
              </Button>
            </>
          )}
          {canStop &&
            (confirmAbort ? (
              <>
                <Button size="lg" className="min-h-11" variant="destructive" disabled={busy}
                  onClick={() => {
                    // Disarm, or Resume would show an armed stop button.
                    setConfirmAbort(false)
                    onAction('abort')
                  }}
                >
                  Yes, stop now
                </Button>
                <Button size="lg" className="min-h-11" variant="ghost" onClick={() => setConfirmAbort(false)}>
                  Keep going
                </Button>
              </>
            ) : (
              <Button size="lg" className="min-h-11" variant="outline" onClick={() => setConfirmAbort(true)}>
                Stop
              </Button>
            ))}
        </div>
        {canStop && confirmAbort && (
          <Hint>Stop turns off the lamp and ends the run now. Saved results are kept. You can press Resume later.</Hint>
        )}
        {state === 'paused' && (
          <div className="flex flex-col gap-1">
            <Hint>Try again: repeats this measurement.</Hint>
            <Hint>Skip it: this measurement is left out of the report.</Hint>
            <Hint>Stop: ends the session. Saved results are kept.</Hint>
          </div>
        )}
      </CardContent>
    </Card>
  )
}

function ReportView({
  sessionId,
  runIds,
  status,
  onNew,
}: {
  sessionId: string
  runIds: string[]
  status: AutoStatus
  onNew: () => void
}) {
  const report = useReportDownload(sessionId)
  const bundle = useReportDownload(sessionId, 'bundle')
  const skipped = status.counts?.skipped ?? 0
  const { finished, total, unit } = progressCount(status, runIds)

  return (
    <Card aria-live="polite">
      <CardHeader>
        <CardTitle>All measurements are done</CardTitle>
        <CardDescription>
          <span className="text-3xl font-semibold text-foreground">{finished}</span> of {total} {unit}
          {skipped > 0 ? `, ${skipped} skipped` : ''}
        </CardDescription>
      </CardHeader>
      <CardContent className="flex flex-col gap-4">
        <ErrorLine text={report.error} />
        <ErrorLine text={bundle.error} />
        <ResultsSummary sessionId={sessionId} />
        <div className="flex flex-wrap gap-2">
          <Button size="lg" className="min-h-11" disabled={report.busy} onClick={report.download}>
            {report.busy ? <Loader2 className="animate-spin" /> : <Download />}
            {report.busy ? 'Building the report...' : 'Download the report (PDF)'}
          </Button>
          <Button size="lg" className="min-h-11" variant="outline" disabled={bundle.busy} onClick={bundle.download}>
            {bundle.busy ? <Loader2 className="animate-spin" /> : <Download />}
            {bundle.busy ? 'Preparing the data...' : 'Download the data (scrubbed)'}
          </Button>
          <Button size="lg" className="min-h-11" variant="ghost" onClick={onNew}>
            New session
          </Button>
        </div>
        <Hint>Private data is removed, but a program can miss some. Read every file before you commit.</Hint>
      </CardContent>
    </Card>
  )
}

/**
 * The stored id lives in one browser only. This finds started sessions on the
 * server, so another browser or computer can resume them.
 */
function Unfinished({ onOpen }: { onOpen: (id: string) => void }) {
  const [list, setList] = useState<SessionSummary[]>([])

  useEffect(() => {
    let current = true
    Promise.resolve()
      .then(() => fetchSessions())
      .then((all) => {
        // The server lists the newest first.
        const open = (all ?? []).filter((s) => s.auto && !s.auto.complete)
        if (current) setList(open.slice(0, 3))
      })
      // The start cards still work without this list.
      .catch(() => {})
    return () => {
      current = false
    }
  }, [])

  if (list.length === 0) return null
  return (
    <Card>
      <CardHeader>
        <CardTitle>Not finished</CardTitle>
        <CardDescription>Open a session to resume it.</CardDescription>
      </CardHeader>
      <CardContent className="flex flex-col gap-2">
        {list.map((s) => (
          <div key={s.id} className="flex flex-wrap items-center justify-between gap-2">
            <span className="text-sm">
              {s.title}, {formatCapturedAt(s.created_at)}, {s.auto?.done} of {s.auto?.total} steps done
            </span>
            <Button size="lg" className="min-h-11" variant="outline" onClick={() => onOpen(s.id)}>
              Open
            </Button>
          </div>
        ))}
      </CardContent>
    </Card>
  )
}

/** Another session holds the runner: offer to open it or to stop it. */
function RunningElsewhere({
  busy,
  error,
  onOpen,
  onStop,
}: {
  busy: boolean
  error: string | null
  onOpen: () => void
  onStop: () => void
}) {
  const [confirm, setConfirm] = useState(false)
  return (
    <Card aria-live="polite">
      <CardHeader>
        <CardTitle>A session is running</CardTitle>
        <CardDescription>
          The bench is busy with another measurement session. Open it to follow it, or stop it to
          start a new one.
        </CardDescription>
      </CardHeader>
      <CardContent className="flex flex-col gap-4">
        <ErrorLine text={error} />
        <div className="flex flex-wrap gap-2">
          <Button size="lg" className="min-h-11" disabled={busy} onClick={onOpen}>
            Open it
          </Button>
          {confirm ? (
            <>
              <Button size="lg" className="min-h-11" variant="destructive" disabled={busy} onClick={onStop}>
                Yes, stop now
              </Button>
              <Button size="lg" className="min-h-11" variant="ghost" onClick={() => setConfirm(false)}>
                Keep going
              </Button>
            </>
          ) : (
            <Button size="lg" className="min-h-11" variant="outline" onClick={() => setConfirm(true)}>
              Stop
            </Button>
          )}
        </div>
      </CardContent>
    </Card>
  )
}

const SETTLED = ['idle', 'done', 'aborted', 'failed']
const LINK_LOST = 'Lost the link to the workbench. Retrying.'
const TERMINAL_RESULTS = ['done', 'skipped', 'failed']

/**
 * An idle snapshot of a session that ran before. The runner forgets its
 * state, so the results are the only memory: all measured means Report,
 * some measured means Resume.
 */
function statusFromResults(auto: AutoStatus, planIds: string[] | null): AutoStatus {
  if (auto.state !== 'idle') return auto
  const values = Object.values(auto.results ?? {})
  if (!values.some((v) => TERMINAL_RESULTS.includes(v))) return auto
  const total = planIds?.length ?? values.length
  const done = values.filter((v) => v === 'done').length
  const skipped = values.filter((v) => v === 'skipped').length
  const failed = values.filter((v) => v === 'failed').length
  const pending = Math.max(0, total - done - skipped - failed)
  return {
    ...auto,
    state: pending === 0 && failed === 0 ? 'done' : 'aborted',
    message: 'This session stopped before it finished.',
    item_count: total,
    counts: { done, skipped, failed, pending },
  }
}

function planIdsOf(record: unknown): string[] | null {
  const items = (record as { plan?: { items?: { id: string }[] } }).plan?.items
  return Array.isArray(items) ? items.map((i) => i.id) : null
}

function isNotFound(e: unknown): boolean {
  return e instanceof ApiError && e.status === 404
}

export function MeasurementPage({ connected }: { connected: boolean }) {
  const [needsLamp, setNeedsLamp] = useState(false)
  const [session, setSession] = useState<ProtocolSession | null>(null)
  const [status, setStatus] = useState<AutoStatus | null>(null)
  const [running, setRunning] = useState<RunningSession | null>(null)
  const [loading, setLoading] = useState(readStored() !== null)
  const [attempt, setAttempt] = useState(0)
  const [busy, setBusy] = useState(false)
  const [actionError, setActionError] = useState<string | null>(null)
  const [pollError, setPollError] = useState<string | null>(null)
  const [visible, setVisible] = useState(document.visibilityState !== 'hidden')
  const inFlight = useRef(false)
  const planIds = useRef<string[] | null>(null)

  const sessionId = session?.id ?? null

  useEffect(() => {
    const onChange = () => setVisible(document.visibilityState !== 'hidden')
    document.addEventListener('visibilitychange', onChange)
    return () => document.removeEventListener('visibilitychange', onChange)
  }, [])

  // Find the stored session and any session the runner is busy with. The
  // stored id goes away only when the server says it does not exist.
  useEffect(() => {
    const stored = readStored()
    let current = true
    let timer: ReturnType<typeof setTimeout> | undefined

    async function load() {
      const other = await Promise.resolve().then(() => fetchAutoCurrent()).catch(() => null)
      if (!current) return
      const otherRunning = other?.session_id ? other : null
      if (!stored) {
        setRunning(otherRunning)
        setLoading(false)
        return
      }
      try {
        const [auto, record] = await Promise.all([fetchAutoStatus(stored), fetchSession(stored)])
        const shown = statusFromResults(auto, planIdsOf(record))
        const idle = shown.state === 'idle'
        const [setup_items, protocols] = await Promise.all([
          idle ? fetchSetupItems(stored) : Promise.resolve([]),
          fetchProtocols().catch(() => [] as ProtocolSummary[]),
        ])
        if (!current) return
        const { protocol_id: protocolId, plan } = record as {
          protocol_id?: string
          plan?: { items?: { lamp?: unknown; lamp_profile?: unknown }[] } | null
        }
        const items = plan?.items
        setNeedsLamp(
          Boolean(protocols?.find((p) => p.id === protocolId)?.needs_lamp) ||
            Boolean(items?.some((i) => i.lamp || i.lamp_profile)),
        )
        setSession({ ...record, setup_items: setup_items ?? [] })
        planIds.current = planIdsOf(record)
        setStatus(shown)
        setRunning(otherRunning && otherRunning.session_id !== stored ? otherRunning : null)
        setPollError(null)
        setLoading(false)
      } catch (e) {
        if (!current) return
        if (isNotFound(e)) {
          writeStored(null)
          setRunning(otherRunning)
          setLoading(false)
          return
        }
        setPollError(LINK_LOST)
        timer = setTimeout(() => setAttempt((n) => n + 1), RETRY_MS)
      }
    }
    void load()
    return () => {
      current = false
      clearTimeout(timer)
    }
  }, [attempt])

  const polling =
    visible && sessionId !== null && status !== null && !SETTLED.includes(status.state)
  usePolling(
    useCallback(() => fetchAutoStatus(sessionId ?? ''), [sessionId]),
    (s) => {
      // An old action error is stale once the runner moved on.
      if (s.state !== status?.state) setActionError(null)
      setStatus(statusFromResults(s, planIds.current))
      setPollError(null)
    },
    () => setPollError(LINK_LOST),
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
    setRunning(null)
    setAttempt((n) => n + 1)
  }

  function openSession(id: string) {
    unlockAlerts() // a fresh tab has no sound until a click turns it on
    writeStored(id)
    setSession(null)
    setStatus(null)
    setRunning(null)
    setLoading(true)
    setAttempt((n) => n + 1)
  }

  async function act(action: AutoAction, id = sessionId) {
    unlockAlerts() // first, while the click still counts as a user action
    if (!id || inFlight.current) return
    inFlight.current = true
    setBusy(true)
    setActionError(null)
    try {
      const next = await sendAutoAction(id, action)
      if (id === sessionId) setStatus(next)
      else setRunning(null)
    } catch (e) {
      setActionError(errorText(e))
    } finally {
      inFlight.current = false
      setBusy(false)
    }
  }

  const state = status?.state ?? null
  const step = stepFor(state)

  let body
  if (loading) {
    body = <p className="text-sm text-muted-foreground">Loading...</p>
  } else if (running?.session_id && running.session_id !== sessionId) {
    body = (
      <RunningElsewhere
        busy={busy}
        error={actionError}
        onOpen={() => openSession(running.session_id as string)}
        onStop={() => void act('abort', running.session_id as string)}
      />
    )
  } else if (session === null || status === null) {
    body = (
      <>
        <Unfinished onOpen={openSession} />
        <SetupForm onCreated={created} />
      </>
    )
  } else if (state === 'idle') {
    body = (
      <Checklist
        session={session}
        needsLamp={needsLamp}
        connected={connected}
        starting={busy}
        error={actionError}
        onStart={() => void act('start')}
        onCancel={reset}
      />
    )
  } else if (state === 'done') {
    body = <ReportView sessionId={session.id} runIds={runIdsOf(session)} status={status} onNew={reset} />
  } else {
    body = (
      <MeasureView
        status={status}
        runIds={runIdsOf(session)}
        sessionId={session.id}
        busy={busy}
        offline={pollError !== null}
        error={actionError}
        onAction={(a) => void act(a)}
        onNew={reset}
      />
    )
  }

  return (
    <div className="flex flex-col gap-4">
      <Stepper step={step} />
      <ErrorLine text={pollError} />
      {body}
    </div>
  )
}
