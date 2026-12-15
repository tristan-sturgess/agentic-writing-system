import {
  Alert,
  Button,
  Group,
  MultiSelect,
  Select,
  Stack,
  Text,
  Title,
} from '@mantine/core'
import { useCallback, useEffect, useMemo, useState } from 'react'

import {
  describeFailure,
  getComparison,
  launchRun,
  listConfigs,
  listFixtures,
  stopRun,
  type ComparedRun,
  type Comparison,
  type Fixture,
} from '../api/client'
import { useLoad, useReloadableLoad } from '../useLoad'

type FixtureChoice = { id: string; title: string; version: number; workflow: string }

export function EvaluationsPage() {
  const fixturesLoad = useLoad(listFixtures)
  const configsLoad = useLoad(listConfigs)
  const choices = useMemo(
    () => (fixturesLoad.status === 'loaded' ? latestFixtures(fixturesLoad.data) : []),
    [fixturesLoad],
  )
  const [fixtureId, setFixtureId] = useState<string | null>(null)
  const selected = choices.find((choice) => choice.id === fixtureId) ?? choices[0] ?? null

  const [writerConfigId, setWriterConfigId] = useState<string | null>(null)
  const [judgeConfigIds, setJudgeConfigIds] = useState<string[]>([])
  const [probeConfigIds, setProbeConfigIds] = useState<string[]>([])
  const [actionError, setActionError] = useState<string | null>(null)
  const [pending, setPending] = useState(false)

  const loadComparison = useCallback(async (): Promise<Comparison> => {
    if (selected == null) {
      return { fixture_id: '', fixture_version: 0, runs: [] }
    }
    return getComparison(selected.id, selected.version)
  }, [selected])
  const [comparisonLoad, reloadComparison] = useReloadableLoad(loadComparison)
  const comparison = comparisonLoad.status === 'loaded' ? comparisonLoad.data : null
  const running = comparison?.runs?.some((run) => run.status === 'running') ?? false

  useEffect(() => {
    if (!running) return
    const timer = window.setInterval(() => {
      void reloadComparison()
    }, 2000)
    return () => window.clearInterval(timer)
  }, [running, reloadComparison])

  const configOptions =
    configsLoad.status === 'loaded'
      ? configsLoad.data.map((config) => ({
          value: config.id,
          label: config.is_role ? `${config.name} (role)` : config.name,
        }))
      : []

  async function runFixture() {
    if (selected == null) return
    setPending(true)
    setActionError(null)
    try {
      await launchRun({
        fixture_id: selected.id,
        fixture_version: selected.version,
        workflow: selected.workflow,
        config_id: writerConfigId,
        judge_config_ids: judgeConfigIds,
        probe_config_ids: probeConfigIds,
      })
      await reloadComparison()
    } catch (err) {
      setActionError(describeFailure(err instanceof Error ? err : new Error(String(err))))
    } finally {
      setPending(false)
    }
  }

  async function stop(evalId: string) {
    if (selected == null) return
    setPending(true)
    setActionError(null)
    try {
      await stopRun(evalId)
      await reloadComparison()
    } catch (err) {
      setActionError(describeFailure(err instanceof Error ? err : new Error(String(err))))
    } finally {
      setPending(false)
    }
  }

  return (
    <Stack gap="lg">
      <Title order={2}>Evaluations</Title>
      {fixturesLoad.status === 'failed' && (
        <Alert color="red" title="The fixtures could not be loaded">
          {describeFailure(fixturesLoad.error)}
        </Alert>
      )}
      {fixturesLoad.status === 'loaded' && choices.length === 0 && (
        <Text>
          No fixtures are loaded. Load them with{' '}
          <Text span ff="monospace">
            python -m agentic_writing_system eval load
          </Text>
          .
        </Text>
      )}
      {selected != null && (
        <Stack gap="sm">
          <Select
            label="Fixture"
            data={choices.map((choice) => ({
              value: choice.id,
              label: `${choice.title} (${choice.workflow}, version ${choice.version})`,
            }))}
            value={selected.id}
            onChange={(value) => {
              if (typeof value === 'string') setFixtureId(value)
            }}
            allowDeselect={false}
          />
          <Select
            label="Writer config"
            description="Empty uses the saved selection for this fixture's writer node."
            data={configOptions}
            value={writerConfigId}
            onChange={(value) => {
              setWriterConfigId(typeof value === 'string' ? value : null)
            }}
            clearable
            searchable
          />
          <MultiSelect
            label="Judge configs"
            description="Empty uses the saved judge selection. Each named config scores the run."
            data={configOptions}
            value={judgeConfigIds}
            onChange={setJudgeConfigIds}
            clearable
            searchable
          />
          <MultiSelect
            label="Probe configs"
            description="Empty uses the saved probe selection."
            data={configOptions}
            value={probeConfigIds}
            onChange={setProbeConfigIds}
            clearable
            searchable
          />
          <Group>
            <Button onClick={() => void runFixture()} loading={pending}>
              Run
            </Button>
            <Button
              variant="default"
              onClick={() => void reloadComparison()}
              loading={comparisonLoad.status === 'loading'}
            >
              Refresh
            </Button>
          </Group>
          {actionError && (
            <Alert color="red" title="The request failed">
              {actionError}
            </Alert>
          )}
          {comparisonLoad.status === 'failed' && (
            <Alert color="red" title="The comparison could not be loaded">
              {describeFailure(comparisonLoad.error)}
            </Alert>
          )}
          {comparison != null && (comparison.runs ?? []).length === 0 && (
            <Text>This version has no runs yet.</Text>
          )}
          {(comparison?.runs ?? []).map((run) => (
            <RunBlock key={run.eval_id} run={run} pending={pending} onStop={() => void stop(run.eval_id)} />
          ))}
        </Stack>
      )}
    </Stack>
  )
}

function latestFixtures(fixtures: Fixture[]): FixtureChoice[] {
  const byId = new Map<string, Fixture>()
  for (const fixture of fixtures) {
    const current = byId.get(fixture.fixture_id)
    if (current == null || fixture.version > current.version) {
      byId.set(fixture.fixture_id, fixture)
    }
  }
  return [...byId.values()]
    .sort((left, right) => left.title.localeCompare(right.title))
    .map((fixture) => ({
      id: fixture.fixture_id,
      title: fixture.title,
      version: fixture.version,
      workflow: fixture.workflow,
    }))
}

function RunBlock({
  run,
  pending,
  onStop,
}: {
  run: ComparedRun
  pending: boolean
  onStop: () => void
}) {
  const failedChecks = run.checks.filter((check) => check.status === 'fail')
  const failedProbes = run.probes.filter((probe) => probe.status === 'fail')
  const status = run.interrupted ? 'interrupted' : run.status
  return (
    <Stack gap="xs">
      <Group justify="space-between">
        <Text fw={600}>
          {run.model} · {status}
        </Text>
        {run.status === 'running' && (
          <Button variant="default" size="xs" onClick={onStop} loading={pending}>
            Stop
          </Button>
        )}
      </Group>
      <Text size="sm" c="dimmed">
        {run.config_id} · workflow {run.workflow_version}
      </Text>
      <Text size="sm">
        Checks:{' '}
        {failedChecks.length === 0
          ? 'all passed'
          : failedChecks.map((check) => `${check.name} (${check.detail || 'failed'})`).join('; ')}
      </Text>
      <Text size="sm">
        Presence:{' '}
        {run.probes.length === 0
          ? 'none'
          : failedProbes.length === 0
            ? 'all passed'
            : failedProbes
                .map((probe) => `${probe.name} (${probe.model}): ${probe.detail}`)
                .join('; ')}
      </Text>
      {run.scores.length === 0 ? (
        <Text size="sm">Scores: none{run.judge_error ? ` — ${run.judge_error}` : ''}</Text>
      ) : (
        run.scores.map((score) => (
          <Text key={score.score_id} size="sm">
            {score.dimension}: {score.value ?? 'declined'} ({score.judge_model || score.source})
            {score.note ? ` — ${score.note}` : ''}
          </Text>
        ))
      )}
      {run.spreads.map((spread) => (
        <Text key={spread.dimension} size="sm">
          {spread.dimension}: median {spread.median}, {spread.low}–{spread.high}
          {spread.spread ? ' — read this spread' : ''}
        </Text>
      ))}
      <Text size="sm">{usageLine('Writer', run.usage?.total ?? null)}</Text>
      <Text size="sm">{usageLine('Probe', run.probe_usage ?? null)}</Text>
      <Text size="sm">{usageLine('Judge', run.judge_usage ?? null)}</Text>
    </Stack>
  )
}

function usageLine(label: string, step: ComparedRun['probe_usage']): string {
  if (step == null || step.call_count === 0) return `${label}: no calls`
  const cost = step.cost_usd == null ? 'not priced' : `$${step.cost_usd.toFixed(4)}`
  const input = step.input_tokens ?? '—'
  const output = step.output_tokens ?? '—'
  return `${label}: ${step.call_count} calls, in ${input}, out ${output}, ${cost}`
}
