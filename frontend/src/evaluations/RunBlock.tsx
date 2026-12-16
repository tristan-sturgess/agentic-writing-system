import { Button, Group, Stack, Text } from '@mantine/core'

import type { ComparedRun } from '../api/client'

export function RunBlock({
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
