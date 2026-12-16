import { Alert, Group, Select, Stack, Text, TextInput } from '@mantine/core'
import { useCallback, useMemo, useState } from 'react'

import { describeFailure, getRunHistory, listFixtures } from '../api/client'
import { useLoad, useReloadableLoad } from '../useLoad'
import { latestFixtures } from './fixtureList'
import { HistoryCharts } from './HistoryChartPanel'
import { buildHistoryCharts, filterHistoryPoints } from './historyCharts'

export function HistoryPage() {
  const fixturesLoad = useLoad(listFixtures)
  const choices = useMemo(
    () => (fixturesLoad.status === 'loaded' ? latestFixtures(fixturesLoad.data) : []),
    [fixturesLoad],
  )
  const titles = useMemo(() => new Map(choices.map((choice) => [choice.id, choice.title])), [choices])
  const [historyFixtureId, setHistoryFixtureId] = useState<string | null>(null)
  const [fromDate, setFromDate] = useState('')
  const [toDate, setToDate] = useState('')

  const loadHistory = useCallback(() => getRunHistory(historyFixtureId), [historyFixtureId])
  const [historyLoad] = useReloadableLoad(loadHistory)

  const charts = useMemo(() => {
    if (historyLoad.status !== 'loaded') return []
    const points = filterHistoryPoints(historyLoad.data.points, fromDate, toDate)
    return buildHistoryCharts(points, titles)
  }, [historyLoad, titles, fromDate, toDate])

  return (
    <Stack gap="sm">
      {fixturesLoad.status === 'failed' && (
        <Alert color="red" title="The fixtures could not be loaded">
          {describeFailure(fixturesLoad.error)}
        </Alert>
      )}
      <Group align="flex-start" wrap="wrap" gap="sm">
        {choices.length > 0 && (
          <Select
            label="Fixture"
            description="Empty includes every finished run."
            data={choices.map((choice) => ({ value: choice.id, label: choice.title }))}
            value={historyFixtureId}
            onChange={(value) => {
              setHistoryFixtureId(typeof value === 'string' ? value : null)
            }}
            clearable
            searchable
            w={280}
          />
        )}
        <TextInput
          type="date"
          label="From"
          description="On or after this date. Empty has no start."
          value={fromDate}
          onChange={(event) => setFromDate(event.currentTarget.value)}
          w={220}
        />
        <TextInput
          type="date"
          label="To"
          description="On or before this date. Empty has no end."
          value={toDate}
          onChange={(event) => setToDate(event.currentTarget.value)}
          w={220}
        />
      </Group>
      {historyLoad.status === 'failed' && (
        <Alert color="red" title="The history could not be loaded">
          {describeFailure(historyLoad.error)}
        </Alert>
      )}
      {historyLoad.status === 'loaded' && historyLoad.data.points.length === 0 && (
        <Text>There is no history.</Text>
      )}
      {historyLoad.status === 'loaded' &&
        historyLoad.data.points.length > 0 &&
        charts.length === 0 && <Text>No runs finished in this range.</Text>}
      {historyLoad.status === 'loaded' && charts.length > 0 && <HistoryCharts charts={charts} />}
    </Stack>
  )
}
