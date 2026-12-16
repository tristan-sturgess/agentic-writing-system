import { LineChart } from '@mantine/charts'
import { Stack, Text } from '@mantine/core'

import {
  axisDomain,
  axisLabels,
  chartAxisRows,
  formatChartValue,
  seriesLineData,
  type HistoryChart,
} from './historyCharts'

const SERIES_COLORS = [
  'blue.6',
  'teal.6',
  'grape.6',
  'orange.6',
  'cyan.6',
  'pink.6',
  'lime.6',
  'indigo.6',
]

export function HistoryCharts({ charts }: { charts: HistoryChart[] }) {
  return (
    <Stack gap="lg">
      {charts.map((chart) => (
        <HistoryChartPanel key={chart.id} chart={chart} />
      ))}
    </Stack>
  )
}

function HistoryChartPanel({ chart }: { chart: HistoryChart }) {
  const byName = new Map(chart.series.map((series) => [series.name, series]))
  const rows = chartAxisRows(chart)
  const labels = axisLabels(rows)
  const labelFor = (value: unknown) => labels.get(Number(value)) ?? ''
  return (
    <Stack gap={4}>
      <Text fw={600} size="sm">
        {chart.title}
      </Text>
      <LineChart
        h={280}
        data={rows}
        dataKey="index"
        series={chart.series.map((series, index) => ({
          name: series.name,
          label: series.label,
          color: SERIES_COLORS[index % SERIES_COLORS.length],
        }))}
        connectNulls={false}
        curveType="linear"
        withLegend
        withDots
        xAxisProps={{
          type: 'number',
          domain: axisDomain(rows),
          allowDecimals: false,
          minTickGap: 24,
          angle: -40,
          textAnchor: 'end',
          height: 70,
          tickFormatter: (value) => labelFor(value),
        }}
        yAxisProps={
          chart.kind === 'median'
            ? { domain: [0, 5], ticks: [0, 1, 2, 3, 4, 5], allowDecimals: false }
            : undefined
        }
        tooltipProps={{
          labelFormatter: (value) => labelFor(value),
        }}
        valueFormatter={(value) => formatChartValue(chart.kind, value)}
        lineProps={(item) => {
          const series = byName.get(item.name)
          return { data: series == null ? [] : seriesLineData(series) }
        }}
      />
    </Stack>
  )
}
