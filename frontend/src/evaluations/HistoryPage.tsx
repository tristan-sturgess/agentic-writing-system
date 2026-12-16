import { Alert, Select, Stack, Text } from '@mantine/core'
import { useCallback, useMemo, useState } from 'react'

import { describeFailure, getRunHistory, listFixtures } from '../api/client'
import { useLoad, useReloadableLoad } from '../useLoad'
import { latestFixtures } from './fixtureList'
import { HistoryCharts } from './HistoryChartPanel'
import { buildHistoryCharts } from './historyCharts'

export function HistoryPage() {
  const fixturesLoad = useLoad(listFixtures)
  const choices = useMemo(
    () => (fixturesLoad.status === 'loaded' ? latestFixtures(fixturesLoad.data) : []),
    [fixturesLoad],
  )
  const titles = useMemo(() => new Map(choices.map((choice) => [choice.id, choice.title])), [choices])
  const [historyFixtureId, setHistoryFixtureId] = useState<string | null>(null)

  const loadHistory = useCallback(() => getRunHistory(historyFixtureId), [historyFixtureId])
  const [historyLoad] = useReloadableLoad(loadHistory)

  const charts = useMemo(() => {
    if (historyLoad.status !== 'loaded') return []
    return buildHistoryCharts(historyLoad.data.points, titles)
  }, [historyLoad, titles])

  return (
    <Stack gap="sm">
      {fixturesLoad.status === 'failed' && (
        <Alert color="red" title="The fixtures could not be loaded">
          {describeFailure(fixturesLoad.error)}
        </Alert>
      )}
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
        />
      )}
      {historyLoad.status === 'failed' && (
        <Alert color="red" title="The history could not be loaded">
          {describeFailure(historyLoad.error)}
        </Alert>
      )}
      {historyLoad.status === 'loaded' && historyLoad.data.points.length === 0 && (
        <Text>There is no history.</Text>
      )}
      {historyLoad.status === 'loaded' && charts.length > 0 && <HistoryCharts charts={charts} />}
    </Stack>
  )
}
