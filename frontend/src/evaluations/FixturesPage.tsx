import { Alert, Select, Stack, Text } from '@mantine/core'
import { useMemo, useState } from 'react'

import { describeFailure, listFixtures, type Fixture } from '../api/client'
import { useLoad } from '../useLoad'
import { latestFixtures, versionsOf } from './fixtureList'
import { formatExpectation, formatProbe } from './fixtureText'

export function FixturesPage() {
  const fixturesLoad = useLoad(listFixtures)
  const choices = useMemo(
    () => (fixturesLoad.status === 'loaded' ? latestFixtures(fixturesLoad.data) : []),
    [fixturesLoad],
  )
  const [fixtureId, setFixtureId] = useState<string | null>(null)
  const [version, setVersion] = useState<number | null>(null)
  const selectedId = choices.find((choice) => choice.id === fixtureId)?.id ?? choices[0]?.id ?? null
  const versions = useMemo(() => {
    if (fixturesLoad.status !== 'loaded' || selectedId == null) return []
    return versionsOf(fixturesLoad.data, selectedId)
  }, [fixturesLoad, selectedId])
  const chosen =
    versions.find((fixture) => fixture.version === version) ?? versions[0] ?? null

  return (
    <Stack gap="sm">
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
      {selectedId != null && (
        <Select
          label="Fixture"
          data={choices.map((choice) => ({
            value: choice.id,
            label: choice.title,
          }))}
          value={selectedId}
          onChange={(value) => {
            if (typeof value !== 'string') return
            setFixtureId(value)
            setVersion(null)
          }}
          allowDeselect={false}
          searchable
        />
      )}
      {versions.length > 0 && chosen != null && (
        <Select
          label="Version"
          data={versions.map((fixture) => ({
            value: String(fixture.version),
            label: `Version ${fixture.version}`,
          }))}
          value={String(chosen.version)}
          onChange={(value) => {
            if (typeof value === 'string') setVersion(Number(value))
          }}
          allowDeselect={false}
        />
      )}
      {chosen != null && <FixtureVersion fixture={chosen} />}
    </Stack>
  )
}

function FixtureVersion({ fixture }: { fixture: Fixture }) {
  const targets = fixture.judge_targets ?? []
  const messages = fixture.messages ?? []
  const expectations = fixture.expectations ?? []
  const probes = fixture.probes ?? []
  return (
    <Stack gap="xs">
      <Text>Title: {fixture.title}</Text>
      <Text>
        Id:{' '}
        <Text span ff="monospace">
          {fixture.fixture_id}
        </Text>
      </Text>
      <Text>Workflow: {fixture.workflow}</Text>
      <Text>Note: {fixture.note === '' ? 'none' : fixture.note}</Text>
      <Text>Judge targets: {targets.length === 0 ? 'none' : targets.join(', ')}</Text>
      <Text>
        Starting document:{' '}
        {fixture.starting_document != null
          ? 'This version has a starting document.'
          : 'This version starts from an empty story.'}
      </Text>
      <Text fw={600}>Messages</Text>
      {messages.length === 0 ? (
        <Text size="sm">none</Text>
      ) : (
        messages.map((message, index) => (
          <Text key={`${index}:${message}`} size="sm">
            {index + 1}. {message}
          </Text>
        ))
      )}
      <Text fw={600}>Expectations</Text>
      {expectations.length === 0 ? (
        <Text size="sm">none</Text>
      ) : (
        expectations.map((expectation, index) => (
          <Text key={index} size="sm">
            {formatExpectation(expectation) || 'empty'}
          </Text>
        ))
      )}
      <Text fw={600}>Probes</Text>
      {probes.length === 0 ? (
        <Text size="sm">none</Text>
      ) : (
        probes.map((probe, index) => (
          <Text key={`${index}:${probe.name}`} size="sm">
            {formatProbe(probe)}
          </Text>
        ))
      )}
    </Stack>
  )
}
