// The story's commits, newest first. This view loads the history itself.
// A save loads the story again, and `updated_at` moves, so the history loads with it.

import { Alert, Anchor, Badge, Button, Group, Loader, Paper, Stack, Text } from '@mantine/core'
import { useCallback, useMemo, useState } from 'react'
import { Link } from 'react-router'

import { describeFailure, getHistory, type ChangeView, type CommitView } from '../api/client'
import { useStory } from '../pages/storyContext'
import { fieldLabel } from '../story/fieldLabels'
import { formatFieldValue } from '../story/formatFieldValue'
import { Empty, RecordLink } from '../story/parts'
import { indexRecords, type RecordIndex } from '../story/records'
import { useLoad } from '../useLoad'
import { changedFields, changeLabel, revertedBy, sourceLabel } from './changes'
import { groupHistory, type HistoryGroup } from './groups'
import { RevertCommit } from './RevertCommit'

const KIND_LABEL: Record<string, string> = {
  entity: 'Entity',
  property: 'Property',
  assertion: 'Assertion',
  event: 'Event',
  unit: 'Narrative Unit',
  arc: 'Arc',
}

const VERB: Record<ChangeView['op'], string> = {
  create: 'Created',
  update: 'Updated',
  delete: 'Deleted',
}

/** What changed in this story, when, and from where, and what one commit changed. */
export function HistoryView() {
  const outlet = useStory()
  const story = outlet?.story
  const storyId = story?.id ?? ''
  const updatedAt = story?.updated_at ?? ''
  const load = useCallback((): Promise<CommitView[]> => {
    // The layout renders this view before the story has loaded. There is
    // nothing to ask for until a story exists. `updatedAt` is part of the
    // load so an edit, which changes it, fetches the history again.
    if (storyId === '' || updatedAt === '') return Promise.resolve([])
    return getHistory(storyId)
  }, [storyId, updatedAt])
  const history = useLoad(load)
  const index = useMemo(() => (story ? indexRecords(story) : null), [story])
  const [open, setOpen] = useState<ReadonlySet<string>>(new Set())

  if (!outlet || !story || !index) return null
  if (history.status === 'loading') return <Loader />
  if (history.status === 'failed') {
    return (
      <Alert color="red" title="The history could not be loaded">
        {describeFailure(history.error)}
      </Alert>
    )
  }

  const commits = history.data
  if (commits.length === 0) {
    return <Empty>Nothing has changed in this story yet.</Empty>
  }

  const undone = revertedBy(commits)
  const items = groupHistory(commits)
  const toggle = (key: string) => {
    setOpen((current) => {
      const next = new Set(current)
      if (next.has(key)) next.delete(key)
      else next.add(key)
      return next
    })
  }

  return (
    <Stack gap="lg">
      {items.map((item) =>
        item.kind === 'group' ? (
          <HistoryGroupBlock
            key={`group:${item.thread_id}:${item.run_id}`}
            group={item}
            storyId={storyId}
            index={index}
            undone={undone}
            open={open}
            onToggle={toggle}
            onSelect={outlet.selectRecord}
            onReverted={outlet.reload}
          />
        ) : (
          <CommitBlock
            key={item.commit.commit_id}
            commit={item.commit}
            storyId={storyId}
            index={index}
            undone={undone}
            open={open}
            onToggle={toggle}
            onSelect={outlet.selectRecord}
            onReverted={outlet.reload}
          />
        ),
      )}
    </Stack>
  )
}

function HistoryGroupBlock({
  group,
  storyId,
  index,
  undone,
  open,
  onToggle,
  onSelect,
  onReverted,
}: {
  group: HistoryGroup
  storyId: string
  index: RecordIndex
  undone: Map<string, string>
  open: ReadonlySet<string>
  onToggle: (key: string) => void
  onSelect: (id: string) => void
  onReverted: () => Promise<void>
}) {
  const headingText =
    group.groupKind === 'scene'
      ? 'A scene write'
      : group.groupKind === 'agent'
        ? "The agent's turn"
        : `Client ${group.run_id}`
  const heading = (
    <Text size="sm" fw={600}>
      {headingText}
    </Text>
  )
  const meta = (
    <Group gap="xs">
      {heading}
      {(group.groupKind === 'agent' || group.groupKind === 'scene') && (
        <Anchor
          component={Link}
          to={`/calls?run_id=${encodeURIComponent(group.run_id)}`}
          size="sm"
        >
          Calls
        </Anchor>
      )}
      <Text size="sm" c="dimmed">
        {commitTime(group.newestAt)}
      </Text>
      <Text size="sm" c="dimmed">
        {group.commits.length} {group.commits.length === 1 ? 'commit' : 'commits'}
      </Text>
    </Group>
  )

  return (
    <Paper withBorder p="md">
      <Stack gap="md">
        {group.revertTurnOffered ? (
          <RevertCommit
            storyId={storyId}
            target={{
              mode: 'turn',
              turn: { thread_id: group.thread_id, run_id: group.run_id },
              confirm: `Revert this turn? It has ${group.commits.length} ${
                group.commits.length === 1 ? 'commit' : 'commits'
              }.`,
              button: 'Revert turn',
            }}
            index={index}
            onSelect={onSelect}
            onReverted={onReverted}
            header={meta}
          />
        ) : (
          meta
        )}
        <Stack gap="lg">
          {group.commits.map((commit) => (
            <CommitBlock
              key={commit.commit_id}
              commit={commit}
              storyId={storyId}
              index={index}
              undone={undone}
              open={open}
              onToggle={onToggle}
              onSelect={onSelect}
              onReverted={onReverted}
            />
          ))}
        </Stack>
      </Stack>
    </Paper>
  )
}

function CommitBlock({
  commit,
  storyId,
  index,
  undone,
  open,
  onToggle,
  onSelect,
  onReverted,
}: {
  commit: CommitView
  storyId: string
  index: RecordIndex
  undone: Map<string, string>
  open: ReadonlySet<string>
  onToggle: (key: string) => void
  onSelect: (id: string) => void
  onReverted: () => Promise<void>
}) {
  return (
    <Stack gap={4}>
      <RevertCommit
        storyId={storyId}
        target={{
          mode: 'commits',
          commitIds: [commit.commit_id],
          confirm: 'Revert this commit?',
          button: 'Revert',
        }}
        index={index}
        onSelect={onSelect}
        onReverted={onReverted}
        header={
          <Group gap="xs">
            <Text size="sm" fw={600}>
              {commitTime(commit.committed_at)}
            </Text>
            <Text size="sm" c="dimmed">
              {sourceLabel(commit)}
            </Text>
            {undone.has(commit.commit_id) && (
              <Badge variant="light" color="gray">
                Undone
              </Badge>
            )}
          </Group>
        }
      />
      {commit.changes.map((change, position) => {
        const key = `${commit.commit_id}:${position}`
        return (
          <ChangeRow
            key={key}
            change={change}
            index={index}
            onSelect={onSelect}
            open={open.has(key)}
            onToggle={() => onToggle(key)}
          />
        )
      })}
    </Stack>
  )
}

function commitTime(iso: string): string {
  const date = new Date(iso)
  if (Number.isNaN(date.getTime())) return iso
  return new Intl.DateTimeFormat(undefined, {
    dateStyle: 'medium',
    timeStyle: 'short',
  }).format(date)
}

function ChangeRow({
  change,
  index,
  onSelect,
  open,
  onToggle,
}: {
  change: ChangeView
  index: RecordIndex
  onSelect: (id: string) => void
  open: boolean
  onToggle: () => void
}) {
  const fields = changedFields(change.before, change.after).filter(
    (key) =>
      formatFieldValue(change.before?.[key], index) !==
      formatFieldValue(change.after?.[key], index),
  )
  const name = changeLabel(change)
  const exists = change.record_id != null && index.has(change.record_id)
  return (
    <Stack gap={2}>
      <Group gap="xs" align="flex-start" wrap="nowrap">
        <Text size="sm" style={{ flex: '1 1 auto' }}>
          <ChangeSummary change={change} name={name} exists={exists} onSelect={onSelect} />
        </Text>
        {fields.length > 0 && (
          <Button type="button" variant="default" size="xs" onClick={onToggle}>
            {open ? 'Hide fields' : 'Fields'}
          </Button>
        )}
      </Group>
      {open && (
        <Stack gap={2} pl="md">
          {fields.map((key) => (
            <Text key={key} size="sm">
              {fieldLabel(key)}: {formatFieldValue(change.before?.[key], index)} →{' '}
              {formatFieldValue(change.after?.[key], index)}
            </Text>
          ))}
        </Stack>
      )}
    </Stack>
  )
}

function ChangeSummary({
  change,
  name,
  exists,
  onSelect,
}: {
  change: ChangeView
  name: string | null
  exists: boolean
  onSelect: (id: string) => void
}) {
  const verb = VERB[change.op]
  if (change.kind === 'story') {
    return name ? `${verb} the story “${name}”` : `${verb} the story`
  }
  const kind = KIND_LABEL[change.kind] ?? change.kind
  const shown = name ?? change.record_id ?? ''
  return (
    <>
      {verb} {kind}{' '}
      {exists && change.record_id ? (
        <RecordLink id={change.record_id} onSelect={onSelect}>
          {shown}
        </RecordLink>
      ) : (
        shown
      )}
    </>
  )
}
