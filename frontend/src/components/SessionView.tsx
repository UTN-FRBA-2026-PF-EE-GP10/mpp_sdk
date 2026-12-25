import { useState } from 'react'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
import { ResultsSummary } from '@/components/ResultsSummary'
import { useDebouncedPatch } from '@/hooks/useDebouncedPatch'
import { formatCapturedAt } from '@/lib/format'
import { isPanelModelSnapshotField } from '@/lib/panels'
import {
  groupStepsBySection,
  humanizeKey,
  progressLabel,
  STEP_STATUSES,
  type SessionPatch,
  type SessionRecord,
  type SessionStep,
  type StepStatus,
} from '@/lib/sessions'

export interface SessionViewProps {
  session: SessionRecord
  readOnly: boolean
  onPatch?: (patch: SessionPatch) => Promise<SessionRecord>
  onDeleteSession?: () => Promise<void>
}

/**
 * The checklist of one bench session: header, fields, steps with a status,
 * a value and notes, and open questions. The Measurement page fills curve
 * and run steps by itself, so those steps only show how many records they
 * hold. Edits go out through `onPatch` (debounced) - the container
 * (SessionPane) owns the network.
 */
export function SessionView({ session, readOnly, onPatch, onDeleteSession }: SessionViewProps) {
  const { schedule, sendNow, state, error } = useDebouncedPatch(readOnly ? undefined : onPatch)
  const [deleting, setDeleting] = useState(false)
  const [deleteError, setDeleteError] = useState<string | null>(null)
  // An automatic session never ticks the template checklist. Shown, it reads as lost data.
  const sections = session.plan?.items?.length ? [] : groupStepsBySection(session.steps)

  async function handleDelete() {
    if (!onDeleteSession) return
    if (!window.confirm(`Delete session "${session.title}"? This cannot be undone.`)) return
    setDeleting(true)
    setDeleteError(null)
    try {
      await onDeleteSession()
    } catch (e) {
      setDeleteError(e instanceof Error ? e.message : String(e))
      setDeleting(false)
    }
  }

  return (
    <div className="flex flex-col gap-4">
      <Card>
        <CardHeader>
          <div className="flex flex-wrap items-start justify-between gap-2">
            <div>
              <CardTitle className="text-xl">{session.title}</CardTitle>
              <p className="text-sm text-muted-foreground">
                {session.setup === 'full' ? 'Two panels' : 'One panel'}
              </p>
            </div>
            <div className="flex items-center gap-2">
              {readOnly && <Badge variant="secondary">Read-only</Badge>}
              {!readOnly && <SaveIndicator state={state} error={error} />}
            </div>
          </div>
          <p className="text-xs text-muted-foreground">
            Created {formatCapturedAt(session.created_at)} - updated{' '}
            {formatCapturedAt(session.updated_at)}
          </p>
          <ProgressBar session={session} />
        </CardHeader>
        <CardContent className="flex flex-col gap-3">
          <details>
            <summary className="cursor-pointer text-sm font-medium">Setup details</summary>
            <div className="pt-3">
              <FieldsTable
                key={session.id}
                fields={session.fields}
                readOnly={readOnly}
                onChange={(key, value) => schedule({ fields: { [key]: value } })}
              />
            </div>
          </details>
        </CardContent>
      </Card>

      {!readOnly && <ResultsSummary sessionId={session.id} quiet />}

      {sections.map((group) => (
        <Card key={group.section}>
          <CardHeader>
            <CardTitle>{group.section}</CardTitle>
          </CardHeader>
          <CardContent className="flex flex-col gap-4">
            {group.steps.map((step) => (
              <StepCard
                key={step.id}
                step={step}
                readOnly={readOnly}
                onStatusChange={(status) => sendNow({ steps: [{ id: step.id, status }] })}
                onValueChange={(value) => schedule({ steps: [{ id: step.id, value }] })}
                onNotesChange={(notes) => schedule({ steps: [{ id: step.id, notes }] })}
              />
            ))}

      {onDeleteSession && (
        <div>
          <Button variant="destructive" size="sm" onClick={handleDelete} disabled={deleting}>
            {deleting ? 'Deleting...' : 'Delete session'}
          </Button>
        </div>
      )}
      {deleteError && <p className="text-sm text-destructive">Failed to delete: {deleteError}</p>}
          </CardContent>
        </Card>
      ))}

      {session.open_questions.length > 0 && (
        <Card>
          <CardHeader>
            <CardTitle>Open questions</CardTitle>
          </CardHeader>
          <CardContent className="flex flex-col gap-4">
            {session.open_questions.map((q) => (
              <OpenQuestionRow
                key={q.id}
                id={q.id}
                text={q.text}
                initialAnswer={q.answer}
                readOnly={readOnly}
                onChange={(answer) => schedule({ open_questions: [{ id: q.id, answer }] })}
              />
            ))}
          </CardContent>
        </Card>
      )}
    </div>
  )
}

function SaveIndicator({ state, error }: { state: string; error: string | null }) {
  if (state === 'idle') return null
  if (state === 'saving') return <span className="text-xs text-muted-foreground">Saving...</span>
  if (state === 'error') {
    return <span className="text-xs text-destructive">Failed to save{error ? `: ${error}` : ''}</span>
  }
  return <span className="text-xs text-muted-foreground">Saved</span>
}

function ProgressBar({ session }: { session: SessionRecord }) {
  const counts = {
    n_steps: session.steps.length,
    n_done: session.steps.filter((s) => s.status === 'done').length,
  }
  const items = session.plan?.items ?? []
  const state = (id: string) => session.results?.[id]?.status
  const finished = (s?: string) => s === 'done' || s === 'skipped'
  const runs = items.filter((i) => i.kind === 'run')
  const auto = items.length > 0
    ? {
        done: items.filter((i) => state(i.id) === 'done').length,
        total: items.length,
        complete: items.every((i) => finished(state(i.id))),
        runs_done: runs.filter((i) => finished(state(i.id))).length,
        runs_total: runs.length,
      }
    : undefined
  const failed = auto
    ? runs.filter((i) => state(i.id) === 'failed').length
    : session.steps.filter((s) => s.status === 'failed').length
  const done = auto?.runs_total ? auto.runs_done : counts.n_done
  const total = auto?.runs_total || counts.n_steps
  const pct = total === 0 ? 0 : (done / total) * 100
  return (
    <div className="flex flex-wrap items-center gap-2">
      <div className="h-2 min-w-24 flex-1 overflow-hidden rounded-full bg-muted">
        <div className="h-full bg-primary" style={{ width: `${pct}%` }} />
      </div>
      <span className="text-xs text-muted-foreground tabular-nums">
        {progressLabel({ ...counts, auto })}
        {failed > 0 ? ` (${failed} failed)` : ''}
      </span>
    </div>
  )
}

function FieldsTable({
  fields,
  readOnly,
  onChange,
}: {
  fields: Record<string, string>
  readOnly: boolean
  onChange: (key: string, value: string) => void
}) {
  // An empty panel-model number cannot be typed in, so it only adds noise.
  const keys = Object.keys(fields).filter((k) => !isPanelModelSnapshotField(k) || fields[k] !== '')
  if (keys.length === 0) return null
  return (
    <dl className="grid grid-cols-1 gap-x-4 gap-y-2 text-sm sm:grid-cols-2">
      {keys.map((key) => (
        <FieldRow
          key={key}
          fieldKey={key}
          initialValue={fields[key]}
          readOnly={readOnly}
          onChange={(v) => onChange(key, v)}
        />
      ))}
    </dl>
  )
}

// Local state seeded once at mount, not resynced from the `fields` prop on
// every render - see SessionView's own doc comment on why typed inputs work
// this way (the same "prefill read once at mount" pattern MeasurePane
// already uses). SessionView is remounted (key={session.id}) whenever a
// different session is opened, which is the only time this should reset.
function FieldRow({
  fieldKey,
  initialValue,
  readOnly,
  onChange,
}: {
  fieldKey: string
  initialValue: string
  readOnly: boolean
  onChange: (value: string) => void
}) {
  const [value, setValue] = useState(initialValue)
  // A snapshotted panel-model number (e.g. "panel_model_voc") is
  // read-only regardless of the session's own edit/view mode - it was
  // copied from a panel model at creation, and hand-editing it here
  // would silently disagree with what that panel model says (see
  // lib/panels.ts's isPanelModelSnapshotField).
  const fieldReadOnly = readOnly || isPanelModelSnapshotField(fieldKey)
  return (
    <div className="flex flex-col gap-1">
      <dt className="text-xs text-muted-foreground">{humanizeKey(fieldKey)}</dt>
      <dd>
        <input
          type="text"
          value={value}
          readOnly={fieldReadOnly}
          onChange={(e) => {
            setValue(e.target.value)
            onChange(e.target.value)
          }}
          className="w-full rounded-md border bg-transparent px-2 py-1 text-sm text-foreground read-only:cursor-default read-only:opacity-70"
        />
      </dd>
    </div>
  )
}

function StatusControl({
  status,
  readOnly,
  onChange,
}: {
  status: string
  readOnly: boolean
  onChange: (status: StepStatus) => void
}) {
  return (
    <select
      value={STEP_STATUSES.includes(status as StepStatus) ? status : 'todo'}
      disabled={readOnly}
      onChange={(e) => onChange(e.target.value as StepStatus)}
      aria-label="Step status"
      className="rounded-md border bg-transparent px-2 py-1 text-xs capitalize text-foreground print:hidden"
    >
      {STEP_STATUSES.map((s) => (
        <option key={s} value={s}>
          {s}
        </option>
      ))}
    </select>
  )
}

function StepValueInput({
  step,
  readOnly,
  onChange,
}: {
  step: SessionStep
  readOnly: boolean
  onChange: (value: number | string) => void
}) {
  const [text, setText] = useState(step.value === null ? '' : String(step.value))
  const isNumber = step.kind === 'number'

  function commit(raw: string) {
    setText(raw)
    if (!isNumber) {
      onChange(raw)
      return
    }
    const n = Number(raw)
    if (raw.trim() !== '' && Number.isFinite(n)) onChange(n)
  }

  return (
    <label className="flex flex-col gap-1 text-xs text-muted-foreground">
      Value{step.unit ? ` (${step.unit})` : ''}
      {isNumber ? (
        <input
          type="number"
          value={text}
          readOnly={readOnly}
          onChange={(e) => commit(e.target.value)}
          className="w-40 rounded-md border bg-transparent px-2 py-1 text-sm text-foreground read-only:cursor-default read-only:opacity-70"
        />
      ) : (
        <textarea
          value={text}
          readOnly={readOnly}
          onChange={(e) => commit(e.target.value)}
          rows={2}
          className="w-full rounded-md border bg-transparent px-2 py-1 text-sm text-foreground read-only:cursor-default read-only:opacity-70"
        />
      )}
    </label>
  )
}

function NotesField({
  initialNotes,
  readOnly,
  onChange,
}: {
  initialNotes: string
  readOnly: boolean
  onChange: (notes: string) => void
}) {
  const [notes, setNotes] = useState(initialNotes)
  if (readOnly && notes.trim() === '') return null
  return (
    <label className="flex flex-col gap-1 text-xs text-muted-foreground">
      Notes
      <textarea
        value={notes}
        readOnly={readOnly}
        onChange={(e) => {
          setNotes(e.target.value)
          onChange(e.target.value)
        }}
        rows={2}
        placeholder={readOnly ? undefined : 'Notes...'}
        className="w-full rounded-md border bg-transparent px-2 py-1 text-sm text-foreground read-only:cursor-default read-only:opacity-70"
      />
    </label>
  )
}

function OpenQuestionRow({
  id,
  text,
  initialAnswer,
  readOnly,
  onChange,
}: {
  id: string
  text: string
  initialAnswer: string
  readOnly: boolean
  onChange: (answer: string) => void
}) {
  const [answer, setAnswer] = useState(initialAnswer)
  return (
    <div className="flex flex-col gap-1" data-question-id={id}>
      <p className="text-sm text-foreground">{text}</p>
      <textarea
        value={answer}
        readOnly={readOnly}
        onChange={(e) => {
          setAnswer(e.target.value)
          onChange(e.target.value)
        }}
        rows={2}
        placeholder={readOnly ? undefined : 'Answer...'}
        aria-label={`Answer: ${text}`}
        className="w-full rounded-md border bg-transparent px-2 py-1 text-sm text-foreground read-only:cursor-default read-only:opacity-70"
      />
    </div>
  )
}

function StepCard({
  step,
  readOnly,
  onStatusChange,
  onValueChange,
  onNotesChange,
}: {
  step: SessionStep
  readOnly: boolean
  onStatusChange: (status: StepStatus) => void
  onValueChange: (value: number | string) => void
  onNotesChange: (notes: string) => void
}) {
  return (
    <div className="flex flex-col gap-2 rounded-lg border p-3" data-step-id={step.id}>
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div>
          <p className="text-sm font-medium text-foreground">{step.title}</p>
          {step.instructions && (
            <p className="text-xs text-muted-foreground">{step.instructions}</p>
          )}
        </div>
        <div className="flex shrink-0 items-center gap-2">
          <StatusControl status={step.status} readOnly={readOnly} onChange={onStatusChange} />
        </div>
      </div>

      {(step.kind === 'number' || step.kind === 'text') && (
        <StepValueInput step={step} readOnly={readOnly} onChange={onValueChange} />
      )}

      {step.kind === 'curve' && (
        <p className="text-xs text-muted-foreground">
          {step.curve_ids.length} curve{step.curve_ids.length === 1 ? '' : 's'} saved
        </p>
      )}
      {step.kind === 'run' && (
        <p className="text-xs text-muted-foreground">
          {step.run_ids.length} run{step.run_ids.length === 1 ? '' : 's'} saved
        </p>
      )}

      <NotesField initialNotes={step.notes} readOnly={readOnly} onChange={onNotesChange} />
    </div>
  )
}
