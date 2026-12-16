import { expect, test } from 'vitest'

import {
  buildHistoryCharts,
  chartAxisRows,
  formatChartValue,
  passRate,
  seriesLineData,
  type HistoryPointInput,
} from './historyCharts'

function point(patch: Partial<HistoryPointInput> & Pick<HistoryPointInput, 'eval_id' | 'fixture_id'>): HistoryPointInput {
  return {
    finished_at: '2026-12-01T00:00:00Z',
    checks_passed: 1,
    checks_total: 1,
    duration_ms: 1000,
    cost_usd: 0.1,
    dimensions: [],
    ...patch,
  }
}

test('pass rate is a fraction, and no checks is a gap', () => {
  expect(passRate(0, 0)).toBeNull()
  expect(passRate(0, 2)).toBe(0)
  expect(passRate(1, 2)).toBe(0.5)
})

test('a missing dimension, an unpriced cost, and a null duration are gaps', () => {
  const charts = buildHistoryCharts(
    [
      point({
        eval_id: 'early',
        fixture_id: 'cast',
        finished_at: '2026-12-01T00:00:00Z',
        checks_passed: 0,
        checks_total: 0,
        duration_ms: null,
        cost_usd: null,
        dimensions: [
          { target: 'bible', subject: '', dimension: 'coherence', rubric_version: '1', median: 4 },
        ],
      }),
      point({
        eval_id: 'later',
        fixture_id: 'cast',
        finished_at: '2026-12-02T00:00:00Z',
        checks_passed: 1,
        checks_total: 2,
        duration_ms: 2500,
        cost_usd: 0,
        dimensions: [
          { target: 'bible', subject: '', dimension: 'coherence', rubric_version: '1', median: 2 },
          { target: 'bible', subject: 'Mara', dimension: 'specificity', rubric_version: '1', median: 5 },
        ],
      }),
    ],
    new Map([['cast', 'Named cast']]),
  )

  const coherence = charts.find((chart) => chart.id.startsWith('dimension:') && chart.title.includes('coherence'))
  const specificity = charts.find((chart) => chart.title.includes('specificity'))
  expect(coherence?.series[0]?.label).toBe('Named cast')
  expect(coherence?.series[0]?.points.map((item) => item.value)).toEqual([4, 2])
  expect(specificity?.series[0]?.points.map((item) => item.value)).toEqual([null, 5])
  expect(charts.find((chart) => chart.id === 'pass_rate')?.series[0]?.points.map((item) => item.value)).toEqual([
    null,
    0.5,
  ])
  expect(charts.find((chart) => chart.id === 'duration_ms')?.series[0]?.points.map((item) => item.value)).toEqual([
    null,
    2500,
  ])
  expect(charts.find((chart) => chart.id === 'cost_usd')?.series[0]?.points.map((item) => item.value)).toEqual([
    null,
    0,
  ])
  expect(charts.map((chart) => chart.id)).toEqual([
    coherence?.id,
    specificity?.id,
    'pass_rate',
    'duration_ms',
    'cost_usd',
  ])
})

test('each fixture is its own series, and another fixture is not a gap on that line', () => {
  const charts = buildHistoryCharts(
    [
      point({
        eval_id: 'a1',
        fixture_id: 'alpha',
        finished_at: '2026-12-01T00:00:00Z',
        cost_usd: 1,
      }),
      point({
        eval_id: 'b1',
        fixture_id: 'beta',
        finished_at: '2026-12-01T12:00:00Z',
        cost_usd: null,
      }),
      point({
        eval_id: 'a2',
        fixture_id: 'alpha',
        finished_at: '2026-12-02T00:00:00Z',
        cost_usd: 2,
      }),
    ],
    new Map([
      ['alpha', 'Alpha'],
      ['beta', 'Beta'],
    ]),
  )
  const cost = charts.find((chart) => chart.id === 'cost_usd')
  expect(cost?.series.map((series) => series.name)).toEqual(['alpha', 'beta'])
  const alpha = cost?.series.find((series) => series.name === 'alpha')
  const beta = cost?.series.find((series) => series.name === 'beta')
  expect(alpha?.points).toEqual([
    { finished_at: '2026-12-01T00:00:00Z', value: 1 },
    { finished_at: '2026-12-02T00:00:00Z', value: 2 },
  ])
  expect(beta?.points).toEqual([{ finished_at: '2026-12-01T12:00:00Z', value: null }])
  expect(seriesLineData(alpha!).map((row) => row.alpha)).toEqual([1, 2])
  expect(seriesLineData(alpha!).every((row) => !('beta' in row))).toBe(true)
  expect(seriesLineData(beta!).map((row) => row.beta)).toEqual([null])
  const axis = chartAxisRows(cost!)
  expect(axis.map((row) => row.finished_at)).toEqual([
    Date.parse('2026-12-01T00:00:00Z'),
    Date.parse('2026-12-01T12:00:00Z'),
    Date.parse('2026-12-02T00:00:00Z'),
  ])
})

test('a fixture with no title uses its id, and a shared title keeps the id', () => {
  const charts = buildHistoryCharts(
    [
      point({ eval_id: 'a', fixture_id: 'alpha' }),
      point({ eval_id: 'b', fixture_id: 'beta' }),
      point({ eval_id: 'c', fixture_id: 'gamma' }),
    ],
    new Map([
      ['alpha', 'Same'],
      ['beta', 'Same'],
    ]),
  )
  const labels = charts[0]?.series.map((series) => series.label) ?? []
  expect(labels.slice().sort()).toEqual(['Same (alpha)', 'Same (beta)', 'gamma'].sort())
})

test('two rubric versions of one dimension share a chart', () => {
  const charts = buildHistoryCharts(
    [
      point({
        eval_id: 'old',
        fixture_id: 'cast',
        finished_at: '2026-12-01T00:00:00Z',
        dimensions: [
          { target: 'prose', subject: '', dimension: 'coherence', rubric_version: '1', median: 4 },
        ],
      }),
      point({
        eval_id: 'new',
        fixture_id: 'cast',
        finished_at: '2026-12-02T00:00:00Z',
        dimensions: [
          { target: 'prose', subject: '', dimension: 'coherence', rubric_version: '2', median: 2 },
        ],
      }),
    ],
    new Map([['cast', 'Named cast']]),
  )
  const coherence = charts.filter((chart) => chart.kind === 'median' && chart.title.includes('coherence'))
  expect(coherence).toHaveLength(1)
  expect(coherence[0]?.title).toBe('prose · coherence')
  expect(coherence[0]?.series[0]?.points.map((item) => item.value)).toEqual([4, 2])
})

test('no finished runs produce no charts', () => {
  expect(buildHistoryCharts([], new Map())).toEqual([])
})

test('formatChartValue labels a rate, a duration, and a cost', () => {
  expect(formatChartValue('pass_rate', 0.5)).toBe('50%')
  expect(formatChartValue('pass_rate', 0)).toBe('0%')
  expect(formatChartValue('duration_ms', 1500.4)).toBe('1500 ms')
  expect(formatChartValue('cost_usd', 0.01234)).toBe('$0.0123')
  expect(formatChartValue('median', 4)).toBe('4')
  expect(formatChartValue('median', 4.5)).toBe('4.50')
})
