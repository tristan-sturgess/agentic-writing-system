/** Chart rows for finished evaluation runs. A missing value stays null. */

export type HistoryDimensionInput = {
  target: string
  subject: string
  dimension: string
  rubric_version: string
  median: number
}

export type HistoryPointInput = {
  eval_id: string
  finished_at: string
  fixture_id: string
  checks_passed: number
  checks_total: number
  duration_ms: number | null
  cost_usd: number | null
  dimensions: HistoryDimensionInput[]
}

export type HistoryChartKind = 'median' | 'pass_rate' | 'duration_ms' | 'cost_usd'

export type HistorySeriesPoint = {
  finished_at: string
  /** Null is a gap: a missing score, an unpriced cost, or a run with no checks. */
  value: number | null
}

export type HistoryChartSeries = {
  /** Fixture id. This is the data key. */
  name: string
  label: string
  points: HistorySeriesPoint[]
}

export type HistoryChart = {
  id: string
  title: string
  kind: HistoryChartKind
  series: HistoryChartSeries[]
}

export type HistoryChartRow = {
  finished_at: number
} & Record<string, number | null>

/** Pass rate as a fraction. No checks is a gap, not a zero. */
export function passRate(checksPassed: number, checksTotal: number): number | null {
  if (checksTotal === 0) return null
  return checksPassed / checksTotal
}

export function buildHistoryCharts(
  points: HistoryPointInput[],
  titles: ReadonlyMap<string, string>,
): HistoryChart[] {
  if (points.length === 0) return []
  const ordered = [...points].sort(byFinish)
  const fixtureIds = [...new Set(ordered.map((point) => point.fixture_id))].sort((left, right) =>
    fixtureLabel(left, titles).localeCompare(fixtureLabel(right, titles)) ||
    left.localeCompare(right),
  )
  const labels = labelsFor(fixtureIds, titles)

  const charts: HistoryChart[] = []
  for (const dimension of dimensionsIn(ordered)) {
    const id = dimensionId(dimension)
    charts.push({
      id: `dimension:${id}`,
      title: dimensionTitle(dimension),
      kind: 'median',
      series: seriesFor(ordered, fixtureIds, labels, (point) => {
        const found = point.dimensions.find((item) => dimensionId(item) === id)
        return found == null ? null : found.median
      }),
    })
  }
  charts.push({
    id: 'pass_rate',
    title: 'Check pass rate',
    kind: 'pass_rate',
    series: seriesFor(ordered, fixtureIds, labels, (point) =>
      passRate(point.checks_passed, point.checks_total),
    ),
  })
  charts.push({
    id: 'duration_ms',
    title: 'Duration',
    kind: 'duration_ms',
    series: seriesFor(ordered, fixtureIds, labels, (point) => point.duration_ms),
  })
  charts.push({
    id: 'cost_usd',
    title: 'Estimated cost',
    kind: 'cost_usd',
    series: seriesFor(ordered, fixtureIds, labels, (point) => point.cost_usd),
  })
  return charts
}

/**
 * One row per run of this series, oldest first.
 * Another fixture's run is not a row here, so it does not become a gap.
 * A null value is a gap on this fixture's own run.
 */
export function seriesLineData(series: HistoryChartSeries): HistoryChartRow[] {
  return [...series.points]
    .sort((left, right) => left.finished_at.localeCompare(right.finished_at))
    .map((point) => ({
      finished_at: Date.parse(point.finished_at),
      [series.name]: point.value,
    }))
}

/** Every run on the shared time axis, oldest first. */
export function chartAxisRows(chart: HistoryChart): HistoryChartRow[] {
  return chart.series
    .flatMap((series) => seriesLineData(series))
    .sort((left, right) => left.finished_at - right.finished_at)
}

export function formatChartValue(kind: HistoryChartKind, value: number): string {
  if (kind === 'pass_rate') return `${(value * 100).toFixed(0)}%`
  if (kind === 'duration_ms') return `${Math.round(value)} ms`
  if (kind === 'cost_usd') return `$${value.toFixed(4)}`
  return Number.isInteger(value) ? String(value) : value.toFixed(2)
}

export function formatFinishedAt(ms: number): string {
  if (!Number.isFinite(ms)) return ''
  return new Date(ms).toLocaleString(undefined, {
    month: 'short',
    day: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
  })
}

function byFinish(left: HistoryPointInput, right: HistoryPointInput): number {
  const time = left.finished_at.localeCompare(right.finished_at)
  if (time !== 0) return time
  return left.eval_id.localeCompare(right.eval_id)
}

function seriesFor(
  points: HistoryPointInput[],
  fixtureIds: string[],
  labels: ReadonlyMap<string, string>,
  valueOf: (point: HistoryPointInput) => number | null,
): HistoryChartSeries[] {
  return fixtureIds.map((fixtureId) => ({
    name: fixtureId,
    label: labels.get(fixtureId) ?? fixtureId,
    points: points
      .filter((point) => point.fixture_id === fixtureId)
      .map((point) => ({ finished_at: point.finished_at, value: valueOf(point) })),
  }))
}

function fixtureLabel(fixtureId: string, titles: ReadonlyMap<string, string>): string {
  return titles.get(fixtureId) ?? fixtureId
}

/** Two fixtures with the same title stay distinct on the legend. */
function labelsFor(
  fixtureIds: string[],
  titles: ReadonlyMap<string, string>,
): Map<string, string> {
  const raw = fixtureIds.map((id) => fixtureLabel(id, titles))
  const counts = new Map<string, number>()
  for (const label of raw) counts.set(label, (counts.get(label) ?? 0) + 1)
  const labels = new Map<string, string>()
  fixtureIds.forEach((id, index) => {
    const label = raw[index] ?? id
    labels.set(id, (counts.get(label) ?? 0) > 1 ? `${label} (${id})` : label)
  })
  return labels
}

function dimensionsIn(points: HistoryPointInput[]): HistoryDimensionInput[] {
  const byId = new Map<string, HistoryDimensionInput>()
  for (const point of points) {
    for (const dimension of point.dimensions) {
      const id = dimensionId(dimension)
      if (!byId.has(id)) byId.set(id, dimension)
    }
  }
  return [...byId.values()].sort((left, right) =>
    dimensionTitle(left).localeCompare(dimensionTitle(right)),
  )
}

function dimensionId(dimension: HistoryDimensionInput): string {
  return [
    dimension.target,
    dimension.subject,
    dimension.dimension,
    dimension.rubric_version,
  ].join('\u0000')
}

function dimensionTitle(dimension: HistoryDimensionInput): string {
  const subject = dimension.subject === '' ? '' : `${dimension.subject} · `
  return `${dimension.target} · ${subject}${dimension.dimension} · rubric ${dimension.rubric_version}`
}
