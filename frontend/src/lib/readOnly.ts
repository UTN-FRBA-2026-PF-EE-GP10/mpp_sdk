import { useSandbox } from '@/lib/sandbox'

export interface ReadOnlyValue {
  enabled: boolean
  reason: 'demo' | null
}

/** The one place "is this control allowed to write" is decided: demo
 * (sandbox) mode turns delete and similar buttons off. */
export function useReadOnly(): ReadOnlyValue {
  const sandbox = useSandbox()
  return sandbox.enabled ? { enabled: true, reason: 'demo' } : { enabled: false, reason: null }
}

/** The tooltip text for a control that `useReadOnly` turned off. */
export function readOnlyReasonText(_reason: 'demo', action: string): string {
  return `${action} is unavailable in demo mode`
}
