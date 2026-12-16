import { Alert, Button, Group, Select, Stack, Text, TextInput } from '@mantine/core'
import { useMemo, useState } from 'react'

import {
  addSetMember,
  createSet,
  deleteSet,
  describeFailure,
  listFixtures,
  listSets,
  removeSetMember,
  renameSet,
  type FixtureSet,
} from '../api/client'
import { useLoad, useReloadableLoad } from '../useLoad'
import { failureMessage, fixtureLabel, latestFixtures, type FixtureChoice } from './fixtureList'

export function SetsPage() {
  const fixturesLoad = useLoad(listFixtures)
  const [setsLoad, reloadSets] = useReloadableLoad(listSets)
  const choices = useMemo(
    () => (fixturesLoad.status === 'loaded' ? latestFixtures(fixturesLoad.data) : []),
    [fixturesLoad],
  )
  const [actionError, setActionError] = useState<string | null>(null)
  const [pending, setPending] = useState(false)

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
      {setsLoad.status === 'failed' && (
        <Alert color="red" title="The sets could not be loaded">
          {describeFailure(setsLoad.error)}
        </Alert>
      )}
      {setsLoad.status === 'loaded' && setsLoad.data.length === 0 && <Text>There are no sets.</Text>}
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
          />
        ))}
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
}: {
  set: FixtureSet
  choices: FixtureChoice[]
  pending: boolean
  onRename: (title: string, note: string) => void
  onDelete: () => void
  onAdd: (fixtureId: string) => void
  onRemove: (fixtureId: string) => void
}) {
  const [title, setTitle] = useState(set.title)
  const [note, setNote] = useState(set.note)
  const [addId, setAddId] = useState<string | null>(null)
  const addValue = choices.some((choice) => choice.id === addId) ? addId : (choices[0]?.id ?? null)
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
      </Group>
    </Stack>
  )
}
