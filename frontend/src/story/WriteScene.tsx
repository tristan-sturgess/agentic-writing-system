// Write scene on a scene or a section: the button, the confirm when prose is
// already there, the step while the run goes, and what the run left behind.

import { Alert, Anchor, Button, Group, Modal, Stack, Text } from '@mantine/core'
import { useState } from 'react'
import { Link } from 'react-router'

import type { NarrativeUnit } from '../api/client'
import { sceneOutcomeLines, stepLabel } from './sceneProgress'
import type { SceneRunView } from './useSceneRun'

export function WriteScene({
  unit,
  units,
  scene,
  onStart,
  onStop,
}: {
  unit: NarrativeUnit
  units: readonly NarrativeUnit[]
  scene: SceneRunView
  onStart: (unitId: string, replace: boolean) => Promise<void>
  onStop: () => Promise<void>
}) {
  const [confirming, setConfirming] = useState(false)
  const mine = scene.unitId === unit.id
  const anyGoing = scene.phase === 'running' || scene.phase === 'stopping'
  const going = mine && anyGoing
  const sectioned = isSectioned(unit, units)
  const writable = unit.child_ids.length === 0 || sectioned
  const showOutcome = mine && !going && sceneOutcomeLines(scene.follow).length > 0
  if (!writable && !going && !showOutcome) return null

  function askOrStart() {
    if (sectioned) {
      const sections = unit.child_ids
        .map((id) => units.find((item) => item.id === id))
        .filter((item) => item != null)
      if (sections.some((item) => item.prose)) {
        setConfirming(true)
        return
      }
      void onStart(unit.id, false)
      return
    }
    if (unit.prose) {
      setConfirming(true)
      return
    }
    void onStart(unit.id, false)
  }

  return (
    <Stack gap="xs">
      {writable && !going && (
        <Group gap="xs">
          <Button type="button" variant="default" disabled={anyGoing} onClick={askOrStart}>
            Write scene
          </Button>
          {anyGoing && (
            <Text size="sm" c="dimmed">
              A scene is already being written.
            </Text>
          )}
        </Group>
      )}
      {going && (
        <Group gap="xs" wrap="wrap">
          <Text size="sm">
            {scene.phase === 'stopping' ? 'Stopping' : stepText(scene, units)}
          </Text>
          <Button
            type="button"
            variant="default"
            disabled={scene.phase === 'stopping'}
            onClick={() => void onStop()}
          >
            Stop
          </Button>
        </Group>
      )}
      {showOutcome && <SceneOutcome scene={scene} />}
      <Modal
        opened={confirming}
        onClose={() => setConfirming(false)}
        title={sectioned ? 'Write this scene?' : 'Replace this prose?'}
      >
        <Stack gap="md">
          <Text size="sm">
            {sectioned
              ? 'This run fills the empty sections and may edit any section so they read as one scene.'
              : 'This run replaces the prose already on this unit.'}
          </Text>
          <Group gap="xs" wrap="wrap">
            <Button
              type="button"
              onClick={() => {
                setConfirming(false)
                void onStart(unit.id, true)
              }}
            >
              {sectioned ? 'Write it' : 'Replace it'}
            </Button>
            <Button type="button" variant="default" onClick={() => setConfirming(false)}>
              {sectioned ? 'Leave it' : 'Keep it'}
            </Button>
          </Group>
        </Stack>
      </Modal>
    </Stack>
  )
}

function isSectioned(unit: NarrativeUnit, units: readonly NarrativeUnit[]): boolean {
  if (unit.type !== 'scene' || unit.child_ids.length === 0) return false
  const byId = new Map(units.map((item) => [item.id, item]))
  return unit.child_ids.every((id) => byId.get(id)?.type === 'section')
}

function stepText(scene: SceneRunView, units: readonly NarrativeUnit[]): string {
  const step = scene.follow.step
  if (!step) return 'Starting'
  const writing = units.find((item) => item.id === scene.follow.stepUnitId)
  if (writing?.type === 'section' && writing.title) return stepLabel(step, writing.title)
  return stepLabel(step)
}

function SceneOutcome({ scene }: { scene: SceneRunView }) {
  const lines = sceneOutcomeLines(scene.follow)
  if (lines.length === 0) return null
  if (scene.phase === 'error') {
    return (
      <Alert color="red" title="The scene run failed">
        {scene.needsSettings ? (
          <Text size="sm">
            {lines[0]}{' '}
            <Anchor component={Link} to="/settings">
              Open Settings
            </Anchor>
          </Text>
        ) : (
          <Text size="sm">{lines[0]}</Text>
        )}
      </Alert>
    )
  }
  return (
    <Stack gap={2}>
      {lines.map((line) => (
        <Text key={line} size="sm">
          {line}
        </Text>
      ))}
    </Stack>
  )
}
