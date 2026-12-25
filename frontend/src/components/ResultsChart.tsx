import { useMemo } from 'react'
import { Line } from 'react-chartjs-2'
import type { ResultChartData } from '@/lib/api'
import { algorithmColor, mppThColor, powerTimeOptions } from '@/lib/chartConfig'
import { useTheme } from '@/lib/theme'

/** Power against time of the middle run of each algorithm, with the 95 % line. */
export function ResultsChart({ chart }: { chart: ResultChartData }) {
  const { resolvedDark } = useTheme()
  const data = useMemo(() => {
    const xy = (points: [number, number][]) => points.map(([x, y]) => ({ x, y }))
    const line = { pointRadius: 0, borderWidth: 2 }
    return {
      datasets: [
        ...chart.series.map((s) => {
          const color = algorithmColor(s.algorithm, resolvedDark)
          return { ...line, label: s.algorithm, data: xy(s.points), borderColor: color, backgroundColor: color }
        }),
        {
          ...line,
          label: '95 % line',
          data: xy(chart.target),
          borderColor: mppThColor(resolvedDark),
          backgroundColor: mppThColor(resolvedDark),
          borderDash: [6, 4],
        },
      ],
    }
  }, [chart, resolvedDark])
  return (
    <figure className="flex flex-col gap-1">
      <div className="h-64">
        <Line data={data} options={powerTimeOptions(chart.y_label, resolvedDark)} />
      </div>
      <figcaption className="text-xs text-muted-foreground">
        The middle run of each algorithm, by energy harvested.
      </figcaption>
    </figure>
  )
}
