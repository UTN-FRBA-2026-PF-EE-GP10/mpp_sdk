// Panel B angles typed by the operator, for the two-panel protocols.

export const ANGLES_MAX = 6
export const PASSES_MAX = 20

/** The different default angles of a protocol, in block order. */
export function distinctAngles(blocks: number[]): number[] {
  return [...new Set(blocks)]
}

/** "90, 60, 45" as numbers. Null when a value is not an integer 0 to 90, when
 * two values are equal, or when the count is not allowed. `count` is the exact
 * count of a fixed protocol; without it 1 to 6 values are allowed. */
export function parseAngles(text: string, count?: number): number[] | null {
  const parts = text.split(/[\s,;]+/).filter(Boolean)
  if (!parts.every((p) => /^\d{1,2}$/.test(p) && Number(p) <= 90)) return null
  const angles = parts.map(Number)
  if (new Set(angles).size !== angles.length) return null
  if (count !== undefined) return angles.length === count ? angles : null
  return angles.length >= 1 && angles.length <= ANGLES_MAX ? angles : null
}

/** One angle for each block: each default angle is replaced by the typed one. */
export function blockAngles(blocks: number[], typed: number[]): number[] {
  const defaults = distinctAngles(blocks)
  return blocks.map((a) => typed[defaults.indexOf(a)])
}

export function parsePasses(text: string): number | null {
  const n = Number(text)
  return /^\d+$/.test(text.trim()) && n >= 1 && n <= PASSES_MAX ? n : null
}
