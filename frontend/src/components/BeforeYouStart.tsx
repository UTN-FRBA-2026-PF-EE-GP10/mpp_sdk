import { useEffect, useState } from 'react'
import { AlertTriangle, Check, CircleHelp, Loader2 } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { fetchLamp, fetchPanelModels, patchSession, type LampStatus } from '@/lib/api'
import {
  fetchLightCheck,
  fetchSetupChecks,
  type AutoCheck,
  type LightCheck,
  type ProtocolSession,
  type SetupChecks,
} from '@/lib/autoApi'
import { operatorSetupItems } from '@/lib/measurement'
import { cn } from '@/lib/utils'

const POLL_MS = 3000

/** Text facts of the session record, in the order of the form. */
const FACTS = [
  { key: 'panel', label: 'Panel' },
  { key: 'panel_a', label: 'Panel A' },
  { key: 'panel_b', label: 'Panel B' },
  { key: 'lamp_position', label: 'Lamp position (optional)' },
]

function AutoLine({ check }: { check: AutoCheck }) {
  const Icon = check.status === 'ok' ? Check : check.status === 'warn' ? AlertTriangle : CircleHelp
  return (
    <li
      className={cn(
        'flex items-start gap-2 text-sm',
        check.status === 'ok' && 'text-emerald-700 dark:text-emerald-400',
        check.status === 'warn' && 'text-amber-800 dark:text-amber-300',
        check.status === 'unknown' && 'text-muted-foreground',
      )}
    >
      <Icon className="mt-0.5 size-4 shrink-0" aria-hidden="true" />
      <span>
        <span className="font-medium">{check.title}:</span> {check.value}{' '}
        <span className="text-xs text-muted-foreground">({check.source})</span>
        {check.note && <span className="block">{check.note}</span>}
      </span>
    </li>
  )
}

/** The step between the plan and the first measurement. The server reads what it can. The
 * operator confirms the safety line and may correct a few facts. */
export function BeforeYouStart({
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
  const [safe, setSafe] = useState(false)
  const [lamp, setLamp] = useState<LampStatus | null>(null)
  const [checks, setChecks] = useState<SetupChecks | null>(null)
  const [models, setModels] = useState<string[]>([])
  // Only what the operator typed; the rest comes from the record.
  const [typed, setTyped] = useState<Record<string, string>>({})
  const [cleaned, setCleaned] = useState(session.fields?.panels_cleaned === 'yes')
  const [saving, setSaving] = useState(false)
  const [saveError, setSaveError] = useState<string | null>(null)

  const { safety, reminders } = operatorSetupItems(session.setup_items, needsLamp)
  // A session made by an older version does not have every field.
  const facts = FACTS.filter((f) => f.key in (session.fields ?? {}))
  const valueOf = (key: string) => typed[key] ?? session.fields?.[key] ?? ''

  // The dimmer answers without mains too, so "link ok" alone would show it as ready.
  const noMains = lamp !== null && lamp.available && lamp.link_ok && lamp.mains === false
  const lampReady = lamp !== null && lamp.available && lamp.link_ok && !lamp.tripped && !noMains
  const blocker = !connected
    ? 'The board is not connected. Power it and plug in the probe.'
    : needsLamp && noMains
      ? 'The lamp dimmer has no mains power. Plug it in.'
      : needsLamp && !lampReady
        ? (lamp?.error ?? 'Waiting for the lamp dimmer.')
        : safety.length > 0 && !safe
          ? 'Confirm the safety line above.'
          : null

  useEffect(() => {
    let current = true
    const poll = () => {
      if (needsLamp) {
        fetchLamp()
          .then((l) => current && setLamp(l))
          .catch(() => current && setLamp(null))
      }
      Promise.resolve()
        .then(() => fetchSetupChecks({ session_id: session.id }))
        // Without an answer the page only shows less: the server checks again at Start.
        .then((c) => current && setChecks(c ?? null))
        .catch(() => {})
    }
    poll()
    const timer = setInterval(poll, POLL_MS)
    return () => {
      current = false
      clearInterval(timer)
    }
  }, [needsLamp, session.id])

  useEffect(() => {
    let current = true
    Promise.resolve()
      .then(() => fetchPanelModels())
      .then((list) => current && setModels((list ?? []).map((m) => m.name)))
      .catch(() => {})
    return () => {
      current = false
    }
  }, [])

  async function start() {
    const doubts = checks?.auto.flatMap((c) => (c.confirm ? [c.confirm] : [])) ?? []
    if (doubts.length > 0 && !window.confirm(doubts.join('\n'))) return
    const fields: Record<string, string> = {}
    for (const { key } of facts) fields[key] = valueOf(key).trim()
    if ('panels_cleaned' in (session.fields ?? {})) fields.panels_cleaned = cleaned ? 'yes' : ''
    const changed = Object.entries(fields).filter(([k, v]) => v !== session.fields[k])
    setSaving(true)
    setSaveError(null)
    try {
      if (changed.length > 0) await patchSession(session.id, { fields: Object.fromEntries(changed) })
    } catch (e) {
      setSaveError(`The facts were not saved. ${e instanceof Error ? e.message : String(e)}`)
      return
    } finally {
      setSaving(false)
    }
    onStart()
  }

  const shownError = error ?? saveError
  return (
    <Card>
      <CardHeader>
        <CardTitle>Before you start</CardTitle>
        <CardDescription>The workbench checks the bench by itself.</CardDescription>
      </CardHeader>
      <CardContent className="flex flex-col gap-4">
        {safety.map((item) => (
          <label
            key={item.id}
            className="flex cursor-pointer items-start gap-3 rounded-lg border border-amber-500/50 bg-amber-500/10 p-3 text-sm"
          >
            <input
              type="checkbox"
              checked={safe}
              onChange={(e) => setSafe(e.target.checked)}
              className="mt-1 size-5 shrink-0"
            />
            <span>
              <span className="block font-medium">{item.title}</span>
              {item.how} Unplug the lamp from the mains before you touch it.{' '}
              {item.pass_criteria.replace(
                'You read hardware/dimmer/README.md.',
                'I read the dimmer safety page (hardware/dimmer/README.md).',
              )}
            </span>
          </label>
        ))}

        {checks && checks.auto.length > 0 && (
          <ul className="flex flex-col gap-1.5" aria-label="Checked by the workbench">
            {checks.auto.map((c) => (
              <AutoLine key={c.id} check={c} />
            ))}
          </ul>
        )}

        {reminders.length > 0 && (
          <p className="text-sm text-muted-foreground">
            Not measured by the workbench:{' '}
            {reminders
              .map((i) => (i.expected ? `${i.title} (${i.expected})` : i.title))
              .join(', ')}
            .
          </p>
        )}

        {facts.length > 0 && (
          <div className="grid gap-3 sm:grid-cols-2">
            {facts.map(({ key, label }) => (
              <label key={key} className="flex flex-col gap-1 text-sm">
                {label}
                <input
                  type="text"
                  value={valueOf(key)}
                  maxLength={200}
                  list={key === 'lamp_position' ? undefined : 'panel-model-names'}
                  onChange={(e) => setTyped((prev) => ({ ...prev, [key]: e.target.value }))}
                  className="h-11 rounded-lg border bg-background px-3 text-base"
                />
              </label>
            ))}
            <datalist id="panel-model-names">
              {models.map((name) => (
                <option key={name} value={name} />
              ))}
            </datalist>
            {'panels_cleaned' in session.fields && (
              <label className="flex items-center gap-2 text-sm">
                <input
                  type="checkbox"
                  checked={cleaned}
                  onChange={(e) => setCleaned(e.target.checked)}
                  className="size-5"
                />
                I cleaned the panels today (optional)
              </label>
            )}
          </div>
        )}

        {shownError && (
          <p role="alert" className="text-sm text-destructive">
            {shownError}
          </p>
        )}
        <div className="flex flex-wrap items-center gap-2">
          <Button
            size="lg"
            className="min-h-11"
            disabled={blocker !== null || starting || saving}
            onClick={() => void start()}
          >
            {(starting || saving) && <Loader2 className="animate-spin" />}
            Start measuring
          </Button>
          {blocker && <span className="text-sm text-muted-foreground">{blocker}</span>}
          <Button size="lg" className="min-h-11" variant="ghost" onClick={onCancel}>
            Back
          </Button>
        </div>
      </CardContent>
    </Card>
  )
}

/** Amber note when a reference curve shows uneven light or is not complete. `done` is the
 * number of finished steps: the check runs again when it changes. */
export function LightNote({ sessionId, done }: { sessionId: string; done: number }) {
  const [light, setLight] = useState<LightCheck | null>(null)
  useEffect(() => {
    let current = true
    Promise.resolve()
      .then(() => fetchLightCheck(sessionId))
      .then((l) => current && setLight(l ?? null))
      .catch(() => {})
    return () => {
      current = false
    }
  }, [sessionId, done])

  if (!light || light.levels.length === 0) return null
  const notes = [...new Set(light.levels.flatMap((l) => (l.note ? [l.note] : [])))]
  return (
    <div className="flex flex-col gap-2 text-sm">
      {notes.map((note) => (
        <p key={note} role="alert" className="rounded-lg border border-amber-500/50 bg-amber-500/10 p-3">
          {note}
        </p>
      ))}
      <details>
        <summary className="cursor-pointer text-muted-foreground">
          Light check from the reference curves
        </summary>
        <ul className="pt-1 text-muted-foreground">
          {light.levels.map((l) => (
            <li key={`${l.b_angle}-${l.lamp_power}`}>
              {l.b_angle === null ? '' : `Panel B at ${l.b_angle} degrees, `}
              {l.lamp_power === null ? 'no lamp' : `lamp ${Math.round(l.lamp_power * 100)} %`}:{' '}
              {l.peaks === null
                ? 'no complete curve'
                : `${l.peaks} ${l.peaks === 1 ? 'peak' : 'peaks'}, Voc ${l.voc?.toFixed(1)} V, Isc ${l.isc?.toFixed(2)} A, Pmax ${l.p_max?.toFixed(2)} W`}
            </li>
          ))}
        </ul>
      </details>
    </div>
  )
}
