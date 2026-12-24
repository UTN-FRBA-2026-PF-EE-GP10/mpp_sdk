import { useState } from 'react'
import { cn } from '@/lib/utils'
import { DEFAULT_POSITIONS, positionLabel, usePositions } from '@/lib/positions'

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
  const positions = usePositions() ?? DEFAULT_POSITIONS
  const [chosenOther, setOther] = useState(false)
  // A value that is not a position needs the number field, also after the list loads.
  const other = chosenOther || (value !== '' && !positions.some((p) => String(p.angle) === value))
  const field = cn('rounded-md border bg-background px-2 py-1.5 text-sm text-foreground', className)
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
        {positions.map((p) => (
          <option key={p.angle} value={p.angle}>
            {positionLabel(p.angle, positions)}
          </option>
        ))}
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
