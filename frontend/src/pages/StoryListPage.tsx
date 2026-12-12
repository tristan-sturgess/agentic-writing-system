import { Alert, Anchor, Button, Code, Group, Loader, Stack, Table, Text, Title } from '@mantine/core'
import { useState } from 'react'
import { Link, useNavigate } from 'react-router'

import {
  ApiError,
  createStory,
  deleteStory,
  describeFailure,
  listStories,
  type StorySummary,
} from '../api/client'
import { RecordId } from '../story/parts'
import { useReloadableLoad } from '../useLoad'

function storyName(title: string): string {
  const trimmed = title.trim()
  return trimmed === '' ? 'Untitled story' : trimmed
}

export function StoryListPage() {
  const navigate = useNavigate()
  const [stories, reload] = useReloadableLoad(listStories)
  const [creating, setCreating] = useState(false)
  const [createError, setCreateError] = useState<string | null>(null)
  const [removingId, setRemovingId] = useState<string | null>(null)
  const [removePending, setRemovePending] = useState(false)
  const [removeError, setRemoveError] = useState<string | null>(null)
  const [listError, setListError] = useState<string | null>(null)

  async function addStory() {
    setCreating(true)
    setCreateError(null)
    try {
      const created = await createStory()
      navigate(`/stories/${created.id}/records`)
    } catch (error) {
      const reason = error instanceof Error ? error : new Error(String(error))
      setCreateError(describeFailure(reason))
    } finally {
      setCreating(false)
    }
  }

  async function refreshList() {
    try {
      await reload()
      setListError(null)
    } catch (error) {
      const reason = error instanceof Error ? error : new Error(String(error))
      setListError(describeFailure(reason))
    }
  }

  async function confirmRemove(story: StorySummary) {
    setRemovePending(true)
    setRemoveError(null)
    try {
      await deleteStory(story.id)
      setRemovingId(null)
      await refreshList()
    } catch (error) {
      if (error instanceof ApiError && error.status === 404) {
        setRemovingId(null)
        await refreshList()
        return
      }
      const reason = error instanceof Error ? error : new Error(String(error))
      setRemoveError(describeFailure(reason))
    } finally {
      setRemovePending(false)
    }
  }

  const removing =
    stories.status === 'loaded' && removingId != null
      ? stories.data.find((story) => story.id === removingId)
      : undefined

  return (
    <Stack gap="md">
      <Group justify="space-between" align="center">
        <Title order={2}>Stories</Title>
        <Button type="button" loading={creating} onClick={() => void addStory()}>
          New story
        </Button>
      </Group>
      {createError && (
        <Alert color="red" title="The story could not be created">
          {createError}
        </Alert>
      )}
      {listError && (
        <Alert color="red" title="The stories could not be loaded again">
          {listError}
        </Alert>
      )}
      {removing && (
        <Stack gap="xs">
          <Text size="sm">
            Remove {storyName(removing.title)}? Its records, its history, and its conversations are
            removed with it. Call records that name it stay.
          </Text>
          {removeError && (
            <Alert color="red" title="The story could not be removed">
              {removeError}
            </Alert>
          )}
          <Group gap="xs">
            <Button
              type="button"
              color="red"
              loading={removePending}
              onClick={() => void confirmRemove(removing)}
            >
              Remove
            </Button>
            <Button
              type="button"
              variant="default"
              disabled={removePending}
              onClick={() => {
                setRemovingId(null)
                setRemoveError(null)
              }}
            >
              Cancel
            </Button>
          </Group>
        </Stack>
      )}
      {stories.status === 'loading' && <Loader />}
      {stories.status === 'failed' && (
        <Alert color="red" title="The stories could not be loaded">
          {describeFailure(stories.error)}
        </Alert>
      )}
      {stories.status === 'loaded' && (
        <StoryTable
          stories={stories.data}
          removePending={removePending}
          onRemove={(story) => {
            setRemovingId(story.id)
            setRemoveError(null)
          }}
        />
      )}
    </Stack>
  )
}

function StoryTable({
  stories,
  removePending,
  onRemove,
}: {
  stories: StorySummary[]
  removePending: boolean
  onRemove: (story: StorySummary) => void
}) {
  if (stories.length === 0) {
    return (
      <Text>
        There are no stories yet. To import the sample, run{' '}
        <Code>poetry run python scripts/story_api.py import samples/sample_story.json</Code>
      </Text>
    )
  }
  return (
    <Table verticalSpacing="sm">
      <Table.Thead>
        <Table.Tr>
          <Table.Th>Title</Table.Th>
          <Table.Th>Last changed</Table.Th>
          <Table.Th />
        </Table.Tr>
      </Table.Thead>
      <Table.Tbody>
        {stories.map((story) => (
          <Table.Tr key={story.id}>
            <Table.Td>
              <Anchor component={Link} to={`/stories/${story.id}`} fw={600}>
                {storyName(story.title)}
              </Anchor>
              <br />
              <RecordId id={story.id} />
            </Table.Td>
            <Table.Td>{new Date(story.updated_at).toLocaleString()}</Table.Td>
            <Table.Td>
              <Button
                type="button"
                variant="light"
                color="red"
                size="compact-sm"
                disabled={removePending}
                onClick={() => onRemove(story)}
              >
                Remove
              </Button>
            </Table.Td>
          </Table.Tr>
        ))}
      </Table.Tbody>
    </Table>
  )
}
