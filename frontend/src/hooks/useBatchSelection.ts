import { useMemo, useState } from 'react'

export interface BatchResult {
  failed: { id: string; error: string }[]
}

/**
 * Select mode for a list with batch delete. `selectableIds` is the full set
 * the user may pick from; the selection is derived against it, so an id that
 * disappears after a reload can never be counted by "Delete N selected".
 */
export function useBatchSelection({
  selectableIds,
  deleteBatch,
  onChanged,
}: {
  selectableIds: string[]
  deleteBatch: (ids: string[]) => Promise<BatchResult>
  onChanged?: () => void
}) {
  const [selectMode, setSelectMode] = useState(false)
  const [rawSelectedIds, setSelectedIds] = useState<Set<string>>(new Set())
  const [batchDeleting, setBatchDeleting] = useState(false)
  const [batchFailed, setBatchFailed] = useState<{ id: string; error: string }[] | null>(null)

  const selectedIds = useMemo(() => {
    const known = new Set(selectableIds)
    return new Set([...rawSelectedIds].filter((id) => known.has(id)))
  }, [rawSelectedIds, selectableIds])

  function exitSelectMode() {
    setSelectMode(false)
    setSelectedIds(new Set())
    setBatchFailed(null)
  }

  function toggleSelected(id: string) {
    setSelectedIds((prev) => {
      const next = new Set(prev)
      if (next.has(id)) next.delete(id)
      else next.add(id)
      return next
    })
  }

  function toggleSelectAll() {
    setSelectedIds(selectedIds.size === selectableIds.length ? new Set() : new Set(selectableIds))
  }

  /** `confirmText` gets the count; callers phrase the noun themselves. */
  async function deleteSelected(confirmText: (count: number) => string) {
    if (selectedIds.size === 0 || batchDeleting) return
    const ids = Array.from(selectedIds)
    if (!window.confirm(confirmText(ids.length))) return
    setBatchDeleting(true)
    setBatchFailed(null)
    try {
      const result = await deleteBatch(ids)
      // Only the ones that failed stay selected - a retry then only
      // targets what's actually still there.
      setSelectedIds(new Set(result.failed.map((f) => f.id)))
      if (result.failed.length > 0) {
        setBatchFailed(result.failed)
      } else {
        exitSelectMode()
      }
      onChanged?.()
    } catch (e) {
      // The request itself failed, so nothing is known to have been
      // deleted - every id stays selected rather than guessing.
      setBatchFailed(ids.map((id) => ({ id, error: e instanceof Error ? e.message : String(e) })))
    } finally {
      setBatchDeleting(false)
    }
  }

  return {
    selectMode,
    setSelectMode,
    selectedIds,
    batchDeleting,
    batchFailed,
    allSelected: selectableIds.length > 0 && selectedIds.size === selectableIds.length,
    exitSelectMode,
    toggleSelected,
    toggleSelectAll,
    deleteSelected,
  }
}
