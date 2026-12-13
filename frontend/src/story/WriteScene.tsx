// Write scene on a leaf: the button, the confirm when prose is already there,
// the step while the run goes, and what the run left behind.

import { Alert, Anchor, Button, Group, Modal, Stack, Text } from '@mantine/core'
import { useState } from 'react'
import { Link } from 'react-router'

import type { NarrativeUnit } from '../api/client'
import { sceneOutcomeLines, stepLabel } from './sceneProgress'
import type { SceneRunView } from './useSceneRun'

export function WriteScene({
  unit,
  scene,
  onStart,
  onStop,
}: {
  unit: NarrativeUnit
  scene: SceneRunView
  onStart: (unitId: string, replace: boolean) => Promise<void>
  onStop: () => Promise<void>
}) {
  const [confirming, setConfirming] = useState(false)
  const mine = scene.unitId === unit.id
  const anyGoing = scene.phase === 'running' || scene.phase === 'stopping'
  const going = mine && anyGoing
  const leaf = unit.child_ids.length === 0
  const showOutcome = mine && !going && sceneOutcomeLines(scene.follow).length > 0
  if (!leaf && !going && !showOutcome) return null

  function askOrStart() {
    if (unit.prose) {
      setConfirming(true)
      return
    }
    void onStart(unit.id, false)
  }

  return (
    <Stack gap="xs">
      {leaf && !going && (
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
          <Text size="sm">{scene.phase === 'stopping' ? 'Stopping' : stepText(scene)}</Text>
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
        title="Replace this prose?"
      >
        <Stack gap="md">
          <Text size="sm">This run replaces the prose already on this unit.</Text>
          <Group gap="xs" wrap="wrap">
            <Button
              type="button"
              onClick={() => {
                setConfirming(false)
                void onStart(unit.id, true)
              }}
            >
              Replace it
            </Button>
            <Button type="button" variant="default" onClick={() => setConfirming(false)}>
              Keep it
            </Button>
          </Group>
        </Stack>
      </Modal>
    </Stack>
  )
}

function stepText(scene: SceneRunView): string {
  return scene.follow.step ? stepLabel(scene.follow.step) : 'Starting'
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
