/** Same limit as MAX_DISTANCE_CM in mpp_sdk/curves/record.py. */
export const MAX_DISTANCE_CM = 1000

/** The typed lamp-to-panel distance: undefined when empty, null when not valid. */
export function parseDistanceCm(text: string): number | undefined | null {
  if (text.trim() === '') return undefined
  const value = Number(text)
  return Number.isFinite(value) && value > 0 && value <= MAX_DISTANCE_CM ? value : null
}
