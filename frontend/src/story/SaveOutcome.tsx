// What a failed save shows: the refusal, the rows a conflict lists, or a busy error.

import { Alert, Button, Group, Stack, Text } from '@mantine/core'

import type { ConflictResponse, ConflictRowView, Refusal } from '../api/client'
import { fieldLabel } from './fieldLabels'
import { formatFieldValue } from './formatFieldValue'
import { labelOf, type RecordIndex } from './records'
import { RecordLink, type SelectRecord } from './parts'
import { conflictRowIsGone, conflictRowLabel, otherRecordProblems, problemMessage } from './writes'

export type SaveFailure =
  | { status: 'refused'; refusal: Refusal }
  | { status: 'conflict'; conflict: ConflictResponse }
  | { status: 'busy'; message: string }
  | { status: 'error'; message: string }

/**
 * The refusal, conflict, or busy error from a save.
 * The buttons are the actions that outcome has. A refusal has none of them:
 * the form keeps Save and Cancel, and the problems sit on the fields.
 */
export function SaveOutcome({
  failure,
  index,
  onSelect,
  editedRecordId,
  onOverwrite,
  overwriteLabel,
  onDiscard,
  discardLabel,
  onRetry,
}: {
  failure: SaveFailure
  index: RecordIndex
  onSelect: SelectRecord
  /**
   * The record the form is editing. A refusal problem that names a different
   * record is shown with a link to it. Omit this for a delete or a revert.
   */
  editedRecordId?: string | null
  onOverwrite?: () => void
  overwriteLabel?: string
  onDiscard?: () => void
  discardLabel?: string
  onRetry?: () => void
}) {
  return (
    <Stack gap="xs">
      {failure.status === 'refused' && (
        <RefusalAlert
          refusal={failure.refusal}
          index={index}
          onSelect={onSelect}
          editedRecordId={editedRecordId}
        />
      )}
      {failure.status === 'conflict' && <ConflictAlert rows={failure.conflict.rows} index={index} />}
      {failure.status === 'busy' && (
        <Alert color="yellow" title="The story is busy">
          {failure.message}
        </Alert>
      )}
      {failure.status === 'error' && (
        <Alert color="red" title="The story could not be saved">
          {failure.message}
        </Alert>
      )}
      {(onOverwrite || onDiscard || onRetry) && (
        <Group gap="xs" wrap="wrap">
          {onOverwrite && overwriteLabel && (
            <Button type="button" onClick={onOverwrite}>
              {overwriteLabel}
            </Button>
          )}
          {onRetry && failure.status === 'busy' && (
            <Button type="button" onClick={onRetry}>
              Retry
            </Button>
          )}
          {onDiscard && discardLabel && (
            <Button type="button" variant="default" onClick={onDiscard}>
              {discardLabel}
            </Button>
          )}
        </Group>
      )}
    </Stack>
  )
}

function RefusalAlert({
  refusal,
  index,
  onSelect,
  editedRecordId,
}: {
  refusal: Refusal
  index: RecordIndex
  onSelect: SelectRecord
  editedRecordId?: string | null
}) {
  const elsewhere =
    typeof editedRecordId === 'string'
      ? otherRecordProblems(refusal.problems, editedRecordId)
      : []
  const elsewhereMessages = new Set(elsewhere.map(problemMessage))
  const extra = [
    ...new Set(
      refusal.problems
        .map(problemMessage)
        .filter((message) => message !== refusal.message && !elsewhereMessages.has(message)),
    ),
  ]
  const referring = [
    ...new Set(refusal.problems.flatMap((problem) => problem.referring)),
  ]
  return (
    <Alert color="red" title="The story refused this save">
      <Text size="sm">{refusal.message}</Text>
      {extra.map((message) => (
        <Text key={message} size="sm" mt={4}>
          {message}
        </Text>
      ))}
      {elsewhere.length > 0 && (
        <Stack gap="xs" mt="xs">
          {elsewhere.map((problem, position) => {
            const id = problem.record_id
            if (!id) return null
            const message = problemMessage(problem)
            return (
              <Stack key={`${id}-${position}`} gap={2}>
                {message !== refusal.message && <Text size="sm">{message}</Text>}
                <RecordLink id={id} onSelect={onSelect}>
                  {labelOf(index, id)}
                </RecordLink>
              </Stack>
            )
          })}
        </Stack>
      )}
      {referring.length > 0 && (
        <Stack gap={4} mt="xs">
          <Text size="xs" c="dimmed">
            Referring records
          </Text>
          {referring.map((id) =>
            id === 'story' ? (
              <Text key={id} size="sm">
                This story
              </Text>
            ) : (
              <RecordLink key={id} id={id} onSelect={onSelect}>
                {labelOf(index, id)}
              </RecordLink>
            ),
          )}
        </Stack>
      )}
    </Alert>
  )
}

function ConflictAlert({ rows, index }: { rows: ConflictRowView[]; index: RecordIndex }) {
  return (
    <Alert color="yellow" title="This story changed before the save">
      <Stack gap="sm">
        {rows.map((row, position) => {
          const gone = conflictRowIsGone(row)
          const title =
            conflictRowLabel(row) ?? (row.id ? labelOf(index, row.id) : 'This story')
          return (
            <div key={`${row.id ?? 'story'}-${position}`}>
              <Text size="sm" fw={600}>
                {title}
                {gone ? ' — gone' : ''}
              </Text>
              {!gone && row.fields && <FieldList fields={row.fields} index={index} />}
            </div>
          )
        })}
      </Stack>
    </Alert>
  )
}

function FieldList({
  fields,
  index,
}: {
  fields: { [key: string]: unknown }
  index: RecordIndex
}) {
  return (
    <Stack gap={2}>
      {Object.entries(fields).map(([key, value]) => (
        <Text key={key} size="sm">
          {fieldLabel(key)}: {formatFieldValue(value, index)}
        </Text>
      ))}
    </Stack>
  )
}
