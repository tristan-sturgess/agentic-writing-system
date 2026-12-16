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
  /** Position in finish order. The axis uses this, so runs sit an equal distance apart. */
  index: number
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
  /** Position in finish order across the runs on this chart. */
  index: number
  finished_at: number
} & Record<string, number | null>

/** Pass rate as a fraction. No checks is a gap, not a zero. */
export function passRate(checksPassed: number, checksTotal: number): number | null {
  if (checksTotal === 0) return null
  return checksPassed / checksTotal
}

/**
 * Keeps runs whose finish falls on `from`, on `to`, or on a day between them.
 * Either bound can be empty. A date is `YYYY-MM-DD` in the viewer's local calendar.
 */
export function filterHistoryPoints(
  points: HistoryPointInput[],
  from: string | null,
  to: string | null,
): HistoryPointInput[] {
  const fromDay = parseLocalDay(from)
  const toDay = parseLocalDay(to)
  if (fromDay == null && toDay == null) return points
  const start = fromDay == null ? Number.NEGATIVE_INFINITY : fromDay.getTime()
  const end = toDay == null ? Number.POSITIVE_INFINITY : nextLocalDay(toDay).getTime()
  return points.filter((point) => {
    const time = Date.parse(point.finished_at)
    return Number.isFinite(time) && time >= start && time < end
  })
}

export function buildHistoryCharts(
  points: HistoryPointInput[],
  titles: ReadonlyMap<string, string>,
): HistoryChart[] {
  if (points.length === 0) return []
  const ordered = [...points].sort(byFinish).map((point, index) => ({ ...point, index }))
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
 * `index` is the run's place in the shared order, so the line keeps that spacing.
 */
export function seriesLineData(series: HistoryChartSeries): HistoryChartRow[] {
  return [...series.points]
    .sort((left, right) => left.index - right.index)
    .map((point) => ({
      index: point.index,
      finished_at: Date.parse(point.finished_at),
      [series.name]: point.value,
    }))
}

/** Every run on the shared axis, oldest first, one step apart. */
export function chartAxisRows(chart: HistoryChart): HistoryChartRow[] {
  return chart.series
    .flatMap((series) => seriesLineData(series))
    .sort((left, right) => left.index - right.index)
}

/** Pads half a step past the first and last run so a point is not on the frame. */
export function axisDomain(rows: HistoryChartRow[]): [number, number] {
  if (rows.length === 0) return [0, 1]
  const first = rows[0]?.index ?? 0
  const last = rows[rows.length - 1]?.index ?? first
  return [first - 0.5, last + 0.5]
}

export function formatChartValue(kind: HistoryChartKind, value: number): string {
  if (kind === 'pass_rate') return `${(value * 100).toFixed(0)}%`
  if (kind === 'duration_ms') return `${Math.round(value)} ms`
  if (kind === 'cost_usd') return `$${value.toFixed(4)}`
  return Number.isInteger(value) ? String(value) : value.toFixed(2)
}

export function formatFinishedAt(ms: number, withSeconds = false): string {
  if (!Number.isFinite(ms)) return ''
  return new Date(ms).toLocaleString(undefined, {
    month: 'short',
    day: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
    ...(withSeconds ? { second: '2-digit' } : {}),
  })
}

/**
 * The label under one run. Two runs that share a displayed minute get seconds,
 * so the axis can tell them apart.
 */
export function axisLabels(rows: Pick<HistoryChartRow, 'index' | 'finished_at'>[]): Map<number, string> {
  const plain = new Map(rows.map((row) => [row.index, formatFinishedAt(row.finished_at)]))
  const counts = new Map<string, number>()
  for (const label of plain.values()) counts.set(label, (counts.get(label) ?? 0) + 1)
  const labels = new Map<number, string>()
  for (const row of rows) {
    const label = plain.get(row.index) ?? ''
    labels.set(
      row.index,
      (counts.get(label) ?? 0) > 1 ? formatFinishedAt(row.finished_at, true) : label,
    )
  }
  return labels
}

function byFinish(left: HistoryPointInput, right: HistoryPointInput): number {
  const time = left.finished_at.localeCompare(right.finished_at)
  if (time !== 0) return time
  return left.eval_id.localeCompare(right.eval_id)
}

function seriesFor(
  points: Array<HistoryPointInput & { index: number }>,
  fixtureIds: string[],
  labels: ReadonlyMap<string, string>,
  valueOf: (point: HistoryPointInput) => number | null,
): HistoryChartSeries[] {
  return fixtureIds.map((fixtureId) => ({
    name: fixtureId,
    label: labels.get(fixtureId) ?? fixtureId,
    points: points
      .filter((point) => point.fixture_id === fixtureId)
      .map((point) => ({
        index: point.index,
        finished_at: point.finished_at,
        value: valueOf(point),
      })),
  }))
}

/** `YYYY-MM-DD` as the start of that local day. Anything else is no bound. */
function parseLocalDay(value: string | null): Date | null {
  if (value == null || value === '') return null
  const match = /^(\d{4})-(\d{2})-(\d{2})$/.exec(value)
  if (match == null) return null
  const year = Number(match[1])
  const month = Number(match[2])
  const day = Number(match[3])
  const date = new Date(year, month - 1, day)
  if (date.getFullYear() !== year || date.getMonth() !== month - 1 || date.getDate() !== day) {
    return null
  }
  return date
}

function nextLocalDay(date: Date): Date {
  return new Date(date.getFullYear(), date.getMonth(), date.getDate() + 1)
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
  return [dimension.target, dimension.subject, dimension.dimension].join('\u0000')
}

function dimensionTitle(dimension: HistoryDimensionInput): string {
  const subject = dimension.subject === '' ? '' : `${dimension.subject} · `
  return `${dimension.target} · ${subject}${dimension.dimension}`
}
