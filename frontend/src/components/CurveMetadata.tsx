import { positionLabel, usePositions, type Position } from '@/lib/positions'
import { formatCapturedAt } from '@/lib/format'
import { useUnits } from '@/lib/units'
import type { CurveRecord } from '@/types'

function panelTilt(record: CurveRecord, id: string, positions: Position[] | null = null): string {
  const panel = record.panels.find((p) => p.id === id)
  return panel ? positionLabel(panel.tilt_deg, positions) : '-'
}

function Field({ label, value, wide }: { label: string; value: string; wide?: boolean }) {
  return (
    <div className={wide ? 'col-span-full' : undefined}>
      <dt className="text-muted-foreground">{label}</dt>
      <dd className="font-medium text-foreground">{value}</dd>
    </div>
  )
}

/**
 * The fields a curve pane and its expanded view both show below the plot
 * (label is shown separately, as the pane/dialog title). One definition
 * so a units fix or an added field never needs to be kept in sync between
 * a compact and an expanded copy.
 */
export function CurveMetadata({ record, className }: { record: CurveRecord; className?: string }) {
  const { formatCurrent, formatPower } = useUnits()
  const positions = usePositions()

  return (
    <dl className={className}>
      <Field label="Peak power" value={formatPower(record.p_mpp)} />
      <Field label="Open-circuit voltage (Voc)" value={`${record.voc.toFixed(2)} V`} />
      <Field label="Short-circuit current (Isc)" value={formatCurrent(record.isc)} />
      <Field label="Captured" value={formatCapturedAt(record.captured_at)} />
      <Field
        label="Panels"
        value={
          record.panels.length === 0
            ? 'not recorded'
            : `${record.panels.length} panel${record.panels.length === 1 ? '' : 's'}`
        }
      />
      <Field label="Panel A" value={panelTilt(record, 'A')} />
      <Field label="Panel B" value={panelTilt(record, 'B', positions)} />
      <Field label="Points" value={String(record.n_points)} />
      {record.notes && <Field label="Notes" value={record.notes} wide />}
    </dl>
  )
}
