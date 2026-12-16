import { LineChart } from '@mantine/charts'
import { Stack, Text } from '@mantine/core'

import {
  chartAxisRows,
  formatChartValue,
  formatFinishedAt,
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
  return (
    <Stack gap={4}>
      <Text fw={600} size="sm">
        {chart.title}
      </Text>
      <LineChart
        h={240}
        data={chartAxisRows(chart)}
        dataKey="finished_at"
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
          domain: ['dataMin', 'dataMax'],
          tickFormatter: (value) => formatFinishedAt(Number(value)),
        }}
        yAxisProps={
          chart.kind === 'median'
            ? { domain: [0, 5], ticks: [0, 1, 2, 3, 4, 5], allowDecimals: false }
            : undefined
        }
        tooltipProps={{
          labelFormatter: (value) => formatFinishedAt(Number(value)),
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
