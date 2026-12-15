import {
  Alert,
  Button,
  Group,
  MultiSelect,
  Select,
  Stack,
  Text,
  TextInput,
  Title,
} from '@mantine/core'
import { useCallback, useEffect, useMemo, useState } from 'react'

import {
  addSetMember,
  createSet,
  deleteSet,
  describeFailure,
  downloadRunExport,
  getBaseCommit,
  getComparison,
  getRunHistory,
  getRunningBatch,
  launchBatch,
  launchRun,
  listConfigs,
  listFixtures,
  listRuns,
  listSets,
  removeSetMember,
  renameSet,
  stopRun,
  type ComparedRun,
  type Comparison,
  type Fixture,
  type FixtureSet,
} from '../api/client'
import { useLoad, useReloadableLoad } from '../useLoad'
import { HistoryCharts } from './HistoryChartPanel'
import { buildHistoryCharts } from './historyCharts'

type FixtureChoice = { id: string; title: string; version: number; workflow: string }

export function EvaluationsPage() {
  const fixturesLoad = useLoad(listFixtures)
  const configsLoad = useLoad(listConfigs)
  const [setsLoad, reloadSets] = useReloadableLoad(listSets)
  const choices = useMemo(
    () => (fixturesLoad.status === 'loaded' ? latestFixtures(fixturesLoad.data) : []),
    [fixturesLoad],
  )
  const titles = useMemo(() => new Map(choices.map((choice) => [choice.id, choice.title])), [choices])
  const [fixtureId, setFixtureId] = useState<string | null>(null)
  const selected = choices.find((choice) => choice.id === fixtureId) ?? choices[0] ?? null

  const [writerConfigId, setWriterConfigId] = useState<string | null>(null)
  const [judgeConfigIds, setJudgeConfigIds] = useState<string[]>([])
  const [probeConfigIds, setProbeConfigIds] = useState<string[]>([])
  const [comment, setComment] = useState('')
  const [baseCommit, setBaseCommit] = useState('')
  const [actionError, setActionError] = useState<string | null>(null)
  const [pending, setPending] = useState(false)
  const [historyFixtureId, setHistoryFixtureId] = useState<string | null>(null)

  const loadComparison = useCallback(async (): Promise<Comparison> => {
    if (selected == null) {
      return { fixture_id: '', fixture_version: 0, runs: [] }
    }
    return getComparison(selected.id, selected.version)
  }, [selected])
  const [comparisonLoad, reloadComparison] = useReloadableLoad(loadComparison)
  const comparison = comparisonLoad.status === 'loaded' ? comparisonLoad.data : null
  const comparisonRunning = comparison?.runs?.some((run) => run.status === 'running') ?? false

  const [batchLoad, reloadBatch] = useReloadableLoad(getRunningBatch)
  const batch = batchLoad.status === 'loaded' ? batchLoad.data : null
  const batchRunning = batch?.status === 'running'

  const loadHistory = useCallback(
    () => getRunHistory(historyFixtureId),
    [historyFixtureId],
  )
  const [historyLoad, reloadHistory] = useReloadableLoad(loadHistory)

  useEffect(() => {
    if (!comparisonRunning && !batchRunning) return
    const timer = window.setInterval(() => {
      if (comparisonRunning || batchRunning) void reloadComparison()
      if (batchRunning) void reloadBatch()
    }, 2000)
    return () => window.clearInterval(timer)
  }, [comparisonRunning, batchRunning, reloadComparison, reloadBatch])

  const charts = useMemo(() => {
    if (historyLoad.status !== 'loaded') return []
    return buildHistoryCharts(historyLoad.data.points, titles)
  }, [historyLoad, titles])

  const configOptions =
    configsLoad.status === 'loaded'
      ? configsLoad.data.map((config) => ({
          value: config.id,
          label: config.is_role ? `${config.name} (role)` : config.name,
        }))
      : []

  const launchOptions = {
    config_id: writerConfigId,
    judge_config_ids: judgeConfigIds,
    probe_config_ids: probeConfigIds,
    comment,
    base_commit: baseCommit,
  }

  async function runFixture() {
    if (selected == null) return
    setPending(true)
    setActionError(null)
    try {
      await launchRun({
        fixture_id: selected.id,
        fixture_version: selected.version,
        workflow: selected.workflow,
        ...launchOptions,
      })
      await reloadComparison()
    } catch (err) {
      setActionError(failureMessage(err))
    } finally {
      setPending(false)
    }
  }

  async function runSet(setId: string) {
    setPending(true)
    setActionError(null)
    try {
      await launchBatch({ set_id: setId, ...launchOptions })
      await reloadBatch()
      await reloadComparison()
    } catch (err) {
      setActionError(failureMessage(err))
    } finally {
      setPending(false)
    }
  }

  async function runAll() {
    setPending(true)
    setActionError(null)
    try {
      await launchBatch({ set_id: null, ...launchOptions })
      await reloadBatch()
      await reloadComparison()
    } catch (err) {
      setActionError(failureMessage(err))
    } finally {
      setPending(false)
    }
  }

  async function fillBaseCommit() {
    setPending(true)
    setActionError(null)
    try {
      const result = await getBaseCommit()
      setBaseCommit(result.base_commit)
    } catch (err) {
      setActionError(failureMessage(err))
    } finally {
      setPending(false)
    }
  }

  async function refresh() {
    setActionError(null)
    const results = await Promise.allSettled([
      reloadComparison(),
      reloadBatch(),
      reloadHistory(),
    ])
    const rejected = results.find((result) => result.status === 'rejected')
    if (rejected?.status === 'rejected') setActionError(failureMessage(rejected.reason))
  }

  async function stop(evalId: string) {
    setPending(true)
    setActionError(null)
    try {
      await stopRun(evalId)
      await reloadComparison()
      await reloadBatch()
    } catch (err) {
      setActionError(failureMessage(err))
    } finally {
      setPending(false)
    }
  }

  async function stopBatch() {
    const runningId = batch?.running_fixture_id
    if (runningId == null) return
    setPending(true)
    setActionError(null)
    try {
      const runs = await listRuns(runningId)
      const running = runs.find((run) => run.status === 'running')
      if (running == null) {
        setActionError('The fixture in progress has no running run.')
        return
      }
      await stopRun(running.eval_id)
      await reloadBatch()
      await reloadComparison()
    } catch (err) {
      setActionError(failureMessage(err))
    } finally {
      setPending(false)
    }
  }

  async function exportRun(evalId: string) {
    setPending(true)
    setActionError(null)
    try {
      await downloadRunExport(evalId)
    } catch (err) {
      setActionError(failureMessage(err))
    } finally {
      setPending(false)
    }
  }

  async function withSets(action: () => Promise<void>): Promise<boolean> {
    setPending(true)
    setActionError(null)
    try {
      await action()
      await reloadSets()
      return true
    } catch (err) {
      setActionError(failureMessage(err))
      return false
    } finally {
      setPending(false)
    }
  }

  return (
    <Stack gap="lg">
      <Title order={2}>Evaluations</Title>
      {actionError && (
        <Alert color="red" title="The request failed">
          {actionError}
        </Alert>
      )}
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

      <Stack gap="sm">
        <TextInput
          label="Comment"
          description="Optional. Stored on the run. A summary of uncommitted changes can go here."
          value={comment}
          onChange={(event) => setComment(event.currentTarget.value)}
        />
        <Group align="flex-end" wrap="wrap">
          <TextInput
            label="Base commit"
            description="Optional. Stored on the run as this string."
            value={baseCommit}
            onChange={(event) => setBaseCommit(event.currentTarget.value)}
            style={{ flex: 1, minWidth: 220 }}
          />
          <Button variant="default" onClick={() => void fillBaseCommit()} loading={pending}>
            Use current commit
          </Button>
        </Group>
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
        {selected != null && (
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
        )}
        <Group>
          {selected != null && (
            <Button onClick={() => void runFixture()} loading={pending}>
              Run
            </Button>
          )}
          <Button variant="default" onClick={() => void runAll()} loading={pending}>
            Run all
          </Button>
          <Button
            variant="default"
            onClick={() => void refresh()}
            loading={comparisonLoad.status === 'loading'}
          >
            Refresh
          </Button>
        </Group>
        {batchRunning && batch != null && (
          <Stack gap={4}>
            <Text size="sm">Running {fixtureLabel(batch.running_fixture_id, choices)}</Text>
            <Text size="sm">
              Waiting:{' '}
              {batch.waiting_fixture_ids.length === 0
                ? 'none'
                : batch.waiting_fixture_ids.map((id) => fixtureLabel(id, choices)).join(', ')}
            </Text>
            <Group>
              <Button variant="default" size="xs" onClick={() => void stopBatch()} loading={pending}>
                Stop
              </Button>
            </Group>
          </Stack>
        )}
        {selected != null && comparisonLoad.status === 'failed' && (
          <Alert color="red" title="The comparison could not be loaded">
            {describeFailure(comparisonLoad.error)}
          </Alert>
        )}
        {selected != null && comparison != null && (comparison.runs ?? []).length === 0 && (
          <Text>This version has no runs yet.</Text>
        )}
        {selected != null &&
          (comparison?.runs ?? []).map((run) => (
            <RunBlock
              key={run.eval_id}
              run={run}
              pending={pending}
              onStop={() => void stop(run.eval_id)}
              onExport={() => void exportRun(run.eval_id)}
            />
          ))}
      </Stack>

      <Stack gap="sm">
        <Title order={3}>Sets</Title>
        {setsLoad.status === 'failed' && (
          <Alert color="red" title="The sets could not be loaded">
            {describeFailure(setsLoad.error)}
          </Alert>
        )}
        {setsLoad.status === 'loaded' && setsLoad.data.length === 0 && (
          <Text>There are no sets.</Text>
        )}
        <CreateSetForm
          pending={pending}
          onCreate={(title, note) =>
            withSets(async () => {
              await createSet({ title, note })
            })
          }
        />
        {setsLoad.status === 'loaded' &&
          setsLoad.data.map((set) => (
            <SetCard
              key={`${set.set_id}:${set.title}:${set.note}`}
              set={set}
              choices={choices}
              pending={pending}
              onRename={(title, note) =>
                void withSets(async () => {
                  await renameSet(set.set_id, { title, note })
                })
              }
              onDelete={() =>
                void withSets(async () => {
                  await deleteSet(set.set_id)
                })
              }
              onAdd={(memberId) =>
                void withSets(async () => {
                  await addSetMember(set.set_id, memberId)
                })
              }
              onRemove={(memberId) =>
                void withSets(async () => {
                  await removeSetMember(set.set_id, memberId)
                })
              }
              onRun={() => void runSet(set.set_id)}
            />
          ))}
      </Stack>

      <Stack gap="sm">
        <Title order={3}>History</Title>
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
    </Stack>
  )
}

function CreateSetForm({
  pending,
  onCreate,
}: {
  pending: boolean
  onCreate: (title: string, note: string) => Promise<boolean>
}) {
  const [title, setTitle] = useState('')
  const [note, setNote] = useState('')
  return (
    <Group align="flex-end" wrap="wrap">
      <TextInput
        label="New set"
        description="Title is required."
        value={title}
        onChange={(event) => setTitle(event.currentTarget.value)}
        style={{ flex: 1, minWidth: 180 }}
      />
      <TextInput
        label="Note"
        value={note}
        onChange={(event) => setNote(event.currentTarget.value)}
        style={{ flex: 1, minWidth: 180 }}
      />
      <Button
        disabled={title.trim() === ''}
        loading={pending}
        onClick={() => {
          const nextTitle = title.trim()
          const nextNote = note
          void onCreate(nextTitle, nextNote).then((created) => {
            if (!created) return
            setTitle('')
            setNote('')
          })
        }}
      >
        Create set
      </Button>
    </Group>
  )
}

function SetCard({
  set,
  choices,
  pending,
  onRename,
  onDelete,
  onAdd,
  onRemove,
  onRun,
}: {
  set: FixtureSet
  choices: FixtureChoice[]
  pending: boolean
  onRename: (title: string, note: string) => void
  onDelete: () => void
  onAdd: (fixtureId: string) => void
  onRemove: (fixtureId: string) => void
  onRun: () => void
}) {
  const [title, setTitle] = useState(set.title)
  const [note, setNote] = useState(set.note)
  const [addId, setAddId] = useState<string | null>(null)
  const addValue = choices.some((choice) => choice.id === addId)
    ? addId
    : (choices[0]?.id ?? null)

  const members = [...(set.members ?? [])].sort((left, right) => left.position - right.position)

  return (
    <Stack gap="xs">
      <Text fw={600}>{set.title}</Text>
      {set.note !== '' && (
        <Text size="sm" c="dimmed">
          {set.note}
        </Text>
      )}
      {members.length === 0 ? (
        <Text size="sm">This set has no fixtures.</Text>
      ) : (
        members.map((member, index) => (
          <Group key={member.fixture_id} gap="xs">
            <Text size="sm">
              {index + 1}. {fixtureLabel(member.fixture_id, choices)}
            </Text>
            <Button
              variant="default"
              size="xs"
              loading={pending}
              onClick={() => onRemove(member.fixture_id)}
            >
              Remove
            </Button>
          </Group>
        ))
      )}
      {choices.length > 0 && (
        <Group align="flex-end" wrap="wrap">
          <Select
            label="Add fixture"
            data={choices.map((choice) => ({ value: choice.id, label: choice.title }))}
            value={addValue}
            onChange={(value) => {
              setAddId(typeof value === 'string' ? value : null)
            }}
            allowDeselect={false}
            searchable
            style={{ flex: 1, minWidth: 180 }}
          />
          <Button
            variant="default"
            disabled={addValue == null}
            loading={pending}
            onClick={() => {
              if (addValue != null) onAdd(addValue)
            }}
          >
            Add
          </Button>
        </Group>
      )}
      <Group align="flex-end" wrap="wrap">
        <TextInput
          label="Title"
          value={title}
          onChange={(event) => setTitle(event.currentTarget.value)}
          style={{ flex: 1, minWidth: 160 }}
        />
        <TextInput
          label="Note"
          description="Empty clears the note."
          value={note}
          onChange={(event) => setNote(event.currentTarget.value)}
          style={{ flex: 1, minWidth: 160 }}
        />
        <Button
          variant="default"
          disabled={title.trim() === ''}
          loading={pending}
          onClick={() => onRename(title.trim(), note)}
        >
          Rename
        </Button>
        <Button variant="default" loading={pending} onClick={onDelete}>
          Delete
        </Button>
        <Button loading={pending} onClick={onRun}>
          Run set
        </Button>
      </Group>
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

function fixtureLabel(id: string | null, choices: FixtureChoice[]): string {
  if (id == null || id === '') return 'none'
  return choices.find((choice) => choice.id === id)?.title ?? id
}

function failureMessage(err: unknown): string {
  const error = err instanceof Error ? err : new Error(String(err))
  return describeFailure(error)
}

function RunBlock({
  run,
  pending,
  onStop,
  onExport,
}: {
  run: ComparedRun
  pending: boolean
  onStop: () => void
  onExport: () => void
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
        <Group gap="xs">
          <Button variant="default" size="xs" onClick={onExport} loading={pending}>
            Export
          </Button>
          {run.status === 'running' && (
            <Button variant="default" size="xs" onClick={onStop} loading={pending}>
              Stop
            </Button>
          )}
        </Group>
      </Group>
      <Text size="sm" c="dimmed">
        {run.config_id} · workflow {run.workflow_version}
      </Text>
      <Text size="sm">Comment: {run.comment === '' ? 'none' : run.comment}</Text>
      <Text size="sm">
        Base commit:{' '}
        {run.base_commit === '' ? (
          'none'
        ) : (
          <Text span ff="monospace">
            {run.base_commit}
          </Text>
        )}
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
