import { useState } from 'react'
import { cn } from '@/lib/utils'
import { NEW_MOUNT_ANGLES_DEG, OLD_MOUNT_ANGLES_DEG } from '@/types'

const OTHER = 'other'

/** A panel B angle: a mount position from the list, or any typed angle. The
 * value is text, so a half-typed number is not turned into 0. */
export function AnglePicker({
  value,
  onChange,
  label,
  invalid = false,
  className,
}: {
  value: string
  /** `picked` is true for a list entry, false while the operator types. */
  onChange: (value: string, picked: boolean) => void
  label: string
  invalid?: boolean
  className?: string
}) {
  const listed = [...OLD_MOUNT_ANGLES_DEG, ...NEW_MOUNT_ANGLES_DEG].map(String)
  const [other, setOther] = useState(value !== '' && !listed.includes(value))
  const field = cn('rounded-md border bg-background px-2 py-1.5 text-sm text-foreground', className)
  const group = (name: string, angles: number[]) =>
    angles.length > 0 && (
      <optgroup label={name}>
        {angles.map((a) => (
          <option key={a} value={a}>
            {a}°
          </option>
        ))}
      </optgroup>
    )
  return (
    <span className="inline-flex flex-wrap items-center gap-2">
      <select
        aria-label={label}
        aria-invalid={invalid}
        value={other ? OTHER : value}
        onChange={(e) => {
          const next = e.target.value
          setOther(next === OTHER)
          onChange(next === OTHER ? '' : next, next !== OTHER)
        }}
        className={field}
      >
        <option value="" disabled>
          Choose angle
        </option>
        {group('New mount', NEW_MOUNT_ANGLES_DEG)}
        {group('Old mount', OLD_MOUNT_ANGLES_DEG)}
        <option value={OTHER}>Other angle...</option>
      </select>
      {other && (
        <input
          type="number"
          min={0}
          max={90}
          aria-label={`${label}, other angle`}
          aria-invalid={invalid}
          value={value}
          onChange={(e) => onChange(e.target.value, false)}
          className={cn(field, 'w-20')}
        />
      )}
    </span>
  )
}
