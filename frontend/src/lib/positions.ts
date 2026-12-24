// Mount positions of panel B: a name plus an approximate angle, set per rig.
// The angle stays the data key; the name is only what people see.

import { useEffect, useState } from 'react'

export interface Position {
  name: string
  angle: number
}

export const POSITIONS_MAX = 12
export const POSITION_NAME_MAX = 30

/** Shown in the angle picker when the workbench does not answer. */
export const DEFAULT_POSITIONS: Position[] = [
  { name: 'Perpendicular', angle: 90 },
  { name: 'Medium', angle: 75 },
  { name: 'Full tilt', angle: 57 },
]

export function positionLabel(angle: number, positions: Position[] | null): string {
  const name = positions?.find((p) => p.angle === angle)?.name
  return name ? `${name} (about ${angle}°)` : `${angle}°`
}

export interface PositionsAnswer {
  positions: Position[]
  /** Why the saved file is not used, or null. */
  error: string | null
}

async function answer(r: Response): Promise<PositionsAnswer> {
  const body = await r.json().catch(() => null)
  if (!r.ok) {
    const detail = typeof body?.detail === 'string' ? body.detail : null
    throw new Error(detail ?? `Mount positions: the workbench answered ${r.status}`)
  }
  if (!Array.isArray(body?.positions)) throw new Error('Mount positions: bad answer')
  return body as PositionsAnswer
}

export async function fetchPositions(): Promise<PositionsAnswer> {
  return answer(await fetch('/api/positions'))
}

export async function savePositions(positions: Position[]): Promise<PositionsAnswer> {
  return answer(
    await fetch('/api/positions', {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ positions }),
    }),
  )
}

/** The positions of this rig, or null until (or unless) the workbench answers. */
export function usePositions(): Position[] | null {
  const [positions, setPositions] = useState<Position[] | null>(null)
  useEffect(() => {
    let current = true
    fetchPositions()
      .then((a) => current && setPositions(a.positions))
      // Without them an angle shows as degrees.
      .catch(() => {})
    return () => {
      current = false
    }
  }, [])
  return positions
}
