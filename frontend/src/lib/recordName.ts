/** The name a list shows for a curve or run: the readable `title` that an
 * automatic session writes, else the `label`, else the given fallback.
 * Records made before the title existed, or by hand, still show their label. */
export function recordName(
  r: { title?: string | null; label?: string | null },
  fallback = '',
): string {
  return r.title?.trim() || r.label?.trim() || fallback
}
