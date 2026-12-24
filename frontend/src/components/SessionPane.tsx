import { useEffect, useState } from 'react'
import { SessionView } from '@/components/SessionView'
import { deleteSession, fetchSession, patchSession } from '@/lib/api'
import { DEMO_SESSION } from '@/lib/demoFixtures'
import type { SessionPatch, SessionRecord } from '@/lib/sessions'

/**
 * Owns the network side of one session checklist: fetches the record
 * (GET /api/sessions/{id}) and turns edits from SessionView back into
 * PATCH requests.
 */
export function SessionPane({
  id,
  sandbox,
  onChanged,
  onDeleted,
}: {
  id: string
  sandbox: boolean
  /** A field, step, or open-question edit was saved - refresh the
   * progress counts in Results. */
  onChanged: () => void
  /** The session itself was deleted - the caller should navigate away. */
  onDeleted: () => void
}) {
  const [fetchedSession, setFetchedSession] = useState<SessionRecord | null>(null)
  const [loadError, setLoadError] = useState<string | null>(null)
  // Demo mode never fetches: the one bundled fixture is read-only.
  const session = sandbox ? DEMO_SESSION : fetchedSession

  // The caller mounts one SessionPane per session id (App.tsx's
  // `key={selection.id}`), so this only ever has to start the fetch.
  useEffect(() => {
    if (sandbox) return
    fetchSession(id)
      .then(setFetchedSession)
      .catch((e) => setLoadError(e instanceof Error ? e.message : String(e)))
  }, [id, sandbox])

  async function handlePatch(patch: SessionPatch): Promise<SessionRecord> {
    const updated = await patchSession(id, patch)
    setFetchedSession(updated)
    onChanged()
    return updated
  }

  async function handleDeleteSession(): Promise<void> {
    await deleteSession(id)
    onDeleted()
  }

  if (loadError) {
    return (
      <p className="rounded-md border border-destructive/40 bg-destructive/10 px-3 py-2 text-sm text-destructive">
        Failed to load session: {loadError}
      </p>
    )
  }

  if (!session) {
    return <p className="text-sm text-muted-foreground">Loading session...</p>
  }

  return (
    <SessionView
      key={session.id}
      session={session}
      readOnly={sandbox}
      onPatch={sandbox ? undefined : handlePatch}
      onDeleteSession={sandbox ? undefined : handleDeleteSession}
    />
  )
}
