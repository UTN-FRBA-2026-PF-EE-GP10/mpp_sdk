import { useEffect, useState } from 'react'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import {
  fetchPositions,
  POSITION_NAME_MAX,
  POSITIONS_MAX,
  savePositions,
  type PositionsAnswer,
} from '@/lib/positions'

/** The angle is text, so a half-typed number is not turned into 0. */
type Row = { key: number; name: string; angle: string }

const FIELD = 'h-10 rounded-md border bg-background px-2 text-sm text-foreground'
let nextKey = 0

function rowsOf(a: PositionsAnswer): Row[] {
  return a.positions.map((p) => ({ key: nextKey++, name: p.name, angle: String(p.angle) }))
}

function problem(rows: Row[]): string | null {
  if (rows.length === 0) return 'Add at least one position.'
  const names = rows.map((r) => r.name.trim().toLowerCase())
  if (names.some((n) => n === '')) return 'Each position needs a name.'
  if (rows.some((r) => !/^\d{1,2}$/.test(r.angle) || Number(r.angle) > 90)) {
    return 'Each angle must be a whole number from 0 to 90.'
  }
  if (new Set(names).size < rows.length) return 'Two positions have the same name.'
  if (new Set(rows.map((r) => Number(r.angle))).size < rows.length) {
    return 'Two positions have the same angle.'
  }
  return null
}

export function PositionsEditor() {
  const [rows, setRows] = useState<Row[] | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [saved, setSaved] = useState(false)
  const [busy, setBusy] = useState(false)

  useEffect(() => {
    let current = true
    fetchPositions()
      .then((a) => {
        if (!current) return
        setRows(rowsOf(a))
        setError(a.error)
      })
      .catch((e: Error) => current && setError(e.message))
    return () => {
      current = false
    }
  }, [])

  function change(next: Row[]) {
    setRows(next)
    setSaved(false)
  }
  const edit = (key: number, part: Partial<Row>) =>
    change((rows ?? []).map((r) => (r.key === key ? { ...r, ...part } : r)))

  async function save() {
    if (!rows) return
    setBusy(true)
    setError(null)
    try {
      const a = await savePositions(rows.map((r) => ({ name: r.name.trim(), angle: Number(r.angle) })))
      setRows(rowsOf(a))
      setSaved(true)
    } catch (e) {
      setError((e as Error).message)
    } finally {
      setBusy(false)
    }
  }

  const bad = rows ? problem(rows) : null

  return (
    <Card>
      <CardHeader>
        <CardTitle>Mount positions</CardTitle>
        <CardDescription>
          The positions of panel B on this rig: a name and the approximate angle. A saved session
          keeps the names it started with.
        </CardDescription>
      </CardHeader>
      <CardContent className="flex flex-col gap-3">
        {rows?.map((r, i) => (
          <div key={r.key} className="flex flex-wrap items-center gap-2">
            <input
              aria-label={`Name of position ${i + 1}`}
              maxLength={POSITION_NAME_MAX}
              value={r.name}
              onChange={(e) => edit(r.key, { name: e.target.value })}
              className={`${FIELD} min-w-40 flex-1`}
            />
            <input
              type="number"
              min={0}
              max={90}
              aria-label={`Angle of position ${i + 1}`}
              value={r.angle}
              onChange={(e) => edit(r.key, { angle: e.target.value })}
              className={`${FIELD} w-24`}
            />
            <Button
              variant="outline"
              size="sm"
              aria-label={`Remove position ${i + 1}`}
              onClick={() => change(rows.filter((x) => x.key !== r.key))}
            >
              Remove
            </Button>
          </div>
        ))}
        {rows && (
          <div className="flex flex-wrap gap-2">
            <Button
              variant="secondary"
              disabled={rows.length >= POSITIONS_MAX}
              onClick={() => change([...rows, { key: nextKey++, name: '', angle: '' }])}
            >
              Add position
            </Button>
            <Button disabled={busy || bad !== null} onClick={save}>
              Save positions
            </Button>
          </div>
        )}
        {bad && <p className="text-sm text-destructive">{bad}</p>}
        {error && (
          <p role="alert" className="text-sm text-destructive">
            {error}
          </p>
        )}
        {saved && <p className="text-sm text-muted-foreground">Saved.</p>}
      </CardContent>
    </Card>
  )
}
