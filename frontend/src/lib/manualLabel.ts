/** Generated name for a curve captured by hand: `manual-YYYYMMDD-HHMM`.
 * It uses the local time of the browser, which is the bench clock. The
 * characters pass the server id check (letters, digits, `-`). */
export function manualLabel(now: Date = new Date()): string {
  const p = (n: number) => String(n).padStart(2, '0')
  const date = `${now.getFullYear()}${p(now.getMonth() + 1)}${p(now.getDate())}`
  return `manual-${date}-${p(now.getHours())}${p(now.getMinutes())}`
}

/** The typed label, or the generated one when the field is empty. */
export function labelOrDefault(typed: string, now: Date = new Date()): string {
  return typed.trim() || manualLabel(now)
}
