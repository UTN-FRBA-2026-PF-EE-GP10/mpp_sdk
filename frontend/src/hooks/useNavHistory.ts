import { useEffect, useRef } from 'react'

/** Puts each screen in the browser history, so the Back button of a phone goes
 * one screen back and does not leave the workbench. */
export function useNavHistory<T>(nav: T, restore: (nav: T) => void) {
  const restoreRef = useRef(restore)
  useEffect(() => {
    restoreRef.current = restore
  })
  useEffect(() => {
    window.history.scrollRestoration = 'manual'
    const onPop = (e: PopStateEvent) => {
      if (e.state?.nav) restoreRef.current(e.state.nav as T)
    }
    window.addEventListener('popstate', onPop)
    return () => window.removeEventListener('popstate', onPop)
  }, [])
  const key = JSON.stringify(nav)
  useEffect(() => {
    const state = window.history.state
    const next = { nav: JSON.parse(key) as T }
    if (!state?.nav) window.history.replaceState(next, '')
    else if (JSON.stringify(state.nav) !== key) window.history.pushState(next, '')
  }, [key])
}

/** While a dialog is open, Back closes it. */
export function useBackToClose(open: boolean, close: () => void) {
  const closeRef = useRef(close)
  useEffect(() => {
    closeRef.current = close
  })
  const dropTimer = useRef<number>(undefined)
  useEffect(() => {
    if (!open) return
    window.clearTimeout(dropTimer.current)
    if (!window.history.state?.dialog) {
      window.history.pushState({ ...window.history.state, dialog: true }, '')
    }
    let popped = false
    const onPop = () => {
      popped = true
      closeRef.current()
    }
    window.addEventListener('popstate', onPop)
    return () => {
      window.removeEventListener('popstate', onPop)
      // Closed by its own button: drop the entry that was added for it. This
      // waits one tick, because React can run the effect again at once.
      if (popped) return
      dropTimer.current = window.setTimeout(() => {
        if (window.history.state?.dialog) window.history.back()
      })
    }
  }, [open])
}
