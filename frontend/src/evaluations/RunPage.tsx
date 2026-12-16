import {
  Alert,
  Button,
  Group,
  MultiSelect,
  Select,
  Stack,
  Text,
  TextInput,
} from '@mantine/core'
import { useCallback, useEffect, useMemo, useState } from 'react'

import {
  describeFailure,
  downloadRunExport,
  getBaseCommit,
  getComparison,
  getRunningBatch,
  launchBatch,
  launchRun,
  listConfigs,
  listFixtures,
  listNodes,
  listRuns,
  listSets,
  stopRun,
  type Comparison,
  type NodeView,
} from '../api/client'
import { useLoad, useReloadableLoad } from '../useLoad'
import { failureMessage, fixtureLabel, latestFixtures } from './fixtureList'
import {
  batchLaunchWorkflow,
  emptyUsesDefault,
  isMultiNode,
  launchConfigBody,
  nodeIdsForWorkflow,
} from './launchConfigs'
import { RunBlock } from './RunBlock'

export function RunPage() {
  const fixturesLoad = useLoad(listFixtures)
  const configsLoad = useLoad(listConfigs)
  const nodesLoad = useLoad(listNodes)
  const setsLoad = useLoad(listSets)
  const choices = useMemo(
    () => (fixturesLoad.status === 'loaded' ? latestFixtures(fixturesLoad.data) : []),
    [fixturesLoad],
  )
  const [fixtureId, setFixtureId] = useState<string | null>(null)
  const selected = choices.find((choice) => choice.id === fixtureId) ?? choices[0] ?? null
  const sets = setsLoad.status === 'loaded' ? setsLoad.data : []
  const [setId, setSetId] = useState<string | null>(null)
  const selectedSet = sets.find((set) => set.set_id === setId) ?? sets[0] ?? null

  const [singles, setSingles] = useState<Record<string, string | null>>({})
  const [judgeConfigIds, setJudgeConfigIds] = useState<string[]>([])
  const [probeConfigIds, setProbeConfigIds] = useState<string[]>([])
  const [comment, setComment] = useState('')
  const [baseCommit, setBaseCommit] = useState('')
  const [actionError, setActionError] = useState<string | null>(null)
  const [pending, setPending] = useState(false)

  const nodes = nodesLoad.status === 'loaded' ? nodesLoad.data : []
  const nodeIds = selected == null ? [] : nodeIdsForWorkflow(selected.workflow)
  const configOptions =
    configsLoad.status === 'loaded'
      ? configsLoad.data.map((config) => ({
          value: config.id,
          label: config.is_role ? `${config.name} (role)` : config.name,
        }))
      : []

  const formChoices = {
    singles,
    judgeConfigIds,
    probeConfigIds,
    comment,
    baseCommit,
  }
  const launchOptions = launchConfigBody(selected?.workflow ?? 'chat', formChoices)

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

  useEffect(() => {
    if (!comparisonRunning && !batchRunning) return
    const timer = window.setInterval(() => {
      if (comparisonRunning || batchRunning) void reloadComparison()
      if (batchRunning) void reloadBatch()
    }, 2000)
    return () => window.clearInterval(timer)
  }, [comparisonRunning, batchRunning, reloadComparison, reloadBatch])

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

  async function runSet() {
    if (selectedSet == null) return
    setPending(true)
    setActionError(null)
    try {
      const memberWorkflows = (selectedSet.members ?? []).map(
        (member) => choices.find((choice) => choice.id === member.fixture_id)?.workflow ?? 'chat',
      )
      await launchBatch({
        set_id: selectedSet.set_id,
        ...launchConfigBody(batchLaunchWorkflow(memberWorkflows), formChoices),
      })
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
      await launchBatch({
        set_id: null,
        ...launchConfigBody(
          batchLaunchWorkflow(choices.map((choice) => choice.workflow)),
          formChoices,
        ),
      })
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
    const results = await Promise.allSettled([reloadComparison(), reloadBatch()])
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

  return (
    <Stack gap="sm">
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
      {configsLoad.status === 'failed' && (
        <Alert color="red" title="The configs could not be loaded">
          {describeFailure(configsLoad.error)}
        </Alert>
      )}
      {nodesLoad.status === 'failed' && (
        <Alert color="red" title="The nodes could not be loaded">
          {describeFailure(nodesLoad.error)}
        </Alert>
      )}
      {setsLoad.status === 'failed' && (
        <Alert color="red" title="The sets could not be loaded">
          {describeFailure(setsLoad.error)}
        </Alert>
      )}
      {fixturesLoad.status === 'loaded' && choices.length === 0 && (
        <Text>No fixtures are loaded.</Text>
      )}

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
      {nodeIds.map((nodeId) => (
        <NodeConfigField
          key={nodeId}
          nodeId={nodeId}
          nodes={nodes}
          options={configOptions}
          singleValue={singles[nodeId] ?? null}
          judgeConfigIds={judgeConfigIds}
          probeConfigIds={probeConfigIds}
          onSingle={(value) => {
            setSingles((current) => ({ ...current, [nodeId]: value }))
          }}
          onJudge={setJudgeConfigIds}
          onProbe={setProbeConfigIds}
        />
      ))}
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
          searchable
        />
      )}
      {sets.length > 0 && selectedSet != null && (
        <Select
          label="Set"
          data={sets.map((set) => ({ value: set.set_id, label: set.title }))}
          value={selectedSet.set_id}
          onChange={(value) => {
            if (typeof value === 'string') setSetId(value)
          }}
          allowDeselect={false}
          searchable
        />
      )}
      {setsLoad.status === 'loaded' && sets.length === 0 && <Text>There are no sets.</Text>}
      <Group>
        {selected != null && (
          <Button onClick={() => void runFixture()} loading={pending}>
            Run
          </Button>
        )}
        {selectedSet != null && (
          <Button variant="default" onClick={() => void runSet()} loading={pending}>
            Run set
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
  )
}

function NodeConfigField({
  nodeId,
  nodes,
  options,
  singleValue,
  judgeConfigIds,
  probeConfigIds,
  onSingle,
  onJudge,
  onProbe,
}: {
  nodeId: string
  nodes: NodeView[]
  options: { value: string; label: string }[]
  singleValue: string | null
  judgeConfigIds: string[]
  probeConfigIds: string[]
  onSingle: (value: string | null) => void
  onJudge: (value: string[]) => void
  onProbe: (value: string[]) => void
}) {
  const node = nodes.find((item) => item.node_id === nodeId)
  const label = node?.label ?? nodeId
  const description = emptyUsesDefault(node?.default_config_id)
  if (isMultiNode(nodeId)) {
    const judge = nodeId === 'judge'
    return (
      <MultiSelect
        label={label}
        description={description}
        data={options}
        value={judge ? judgeConfigIds : probeConfigIds}
        onChange={judge ? onJudge : onProbe}
        clearable
        searchable
      />
    )
  }
  return (
    <Select
      label={label}
      description={description}
      data={options}
      value={singleValue}
      onChange={(value) => {
        onSingle(typeof value === 'string' ? value : null)
      }}
      clearable
      searchable
    />
  )
}
