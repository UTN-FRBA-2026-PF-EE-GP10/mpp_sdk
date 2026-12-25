import { useMemo } from 'react'
import { Line } from 'react-chartjs-2'
import { mppThColor, powerTimeOptions, TRAIL_COLOR } from '@/lib/chartConfig'
import type { RunSample } from '@/lib/runs'
import { useTheme } from '@/lib/theme'
import { useUnits } from '@/lib/units'

/** Power against time for one run, with the reference Pmax and 95 % of it. */
export function PowerStrip({ samples, pMax }: { samples: RunSample[]; pMax: number | null }) {
  const { factor, powerLabel, formatPower } = useUnits()
  const { resolvedDark } = useTheme()

  const data = useMemo(() => {
    const end = samples.at(-1)?.t ?? 0
    const level = (label: string, watts: number, dash: number[]) => ({
      label,
      data: [
        { x: 0, y: watts * factor },
        { x: end, y: watts * factor },
      ],
      borderColor: mppThColor(resolvedDark),
      backgroundColor: mppThColor(resolvedDark),
      borderDash: dash,
      borderWidth: 1.5,
      pointRadius: 0,
    })
    return {
      datasets: [
        {
          label: 'Power',
          data: samples.map((s) => ({ x: s.t, y: s.v * s.i * factor })),
          borderColor: TRAIL_COLOR,
          backgroundColor: TRAIL_COLOR,
          borderWidth: 2,
          pointRadius: 0,
        },
        ...(pMax ? [level('Pmax', pMax, []), level('95 % of Pmax', 0.95 * pMax, [5, 4])] : []),
      ],
    }
  }, [samples, pMax, factor, resolvedDark])

  const options = useMemo(() => {
    const base = powerTimeOptions(powerLabel, resolvedDark)
    return {
      ...base,
      plugins: {
        ...base.plugins,
        tooltip: {
          callbacks: {
            ...base.plugins?.tooltip?.callbacks,
            label: (item: { dataset: { label?: string }; parsed: { y: number | null } }) =>
              `${item.dataset.label}: ${formatPower((item.parsed.y ?? 0) / factor)}`,
          },
        },
      },
    }
  }, [powerLabel, resolvedDark, formatPower, factor])

  return (
    <div className="h-40 w-full">
      <Line data={data} options={options} />
    </div>
  )
}
