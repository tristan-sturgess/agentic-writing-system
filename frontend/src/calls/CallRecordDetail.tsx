import {
  Accordion,
  Anchor,
  Divider,
  Group,
  Stack,
  Text,
  Title,
} from '@mantine/core'
import { Link } from 'react-router'

import type { CallRecordView, LoggedToolCallView, ModelCallView, ToolCallView } from '../api/client'
import {
  callStatusLabel,
  filtersToSearchParams,
  formatDurationMs,
  formatLocalTime,
  formatMessageContent,
  formatTokensLine,
  isPresentList,
  isPresentString,
  recordJsonValue,
} from './calls'
import { PlainRecordText, RecordJsonBlock } from './PlainRecordText'

export function CallRecordDetail({
  record,
  currentFilters,
}: {
  record: CallRecordView
  currentFilters: Record<string, string | undefined>
}) {
  if (record.kind === 'tool_call') {
    return <ToolCallRecord record={record} currentFilters={currentFilters} />
  }
  return <ModelCallRecord record={record} currentFilters={currentFilters} />
}

function ModelCallRecord({
  record,
  currentFilters,
}: {
  record: ModelCallView
  currentFilters: Record<string, string | undefined>
}) {
  const toolCallsLink = filtersToSearchParams(
    { ...currentFilters, parent_call_id: record.call_id },
  ).toString()
  const openIds = record.prompt_messages
    .map((message, index) => (message.role === 'system' ? null : `msg-${index}`))
    .filter((id): id is string => id != null)

  return (
    <Stack gap="md">
      <Title order={4}>Model call</Title>
      <RecordMeta
        status={callStatusLabel(record.status, record.interrupted)}
        startedAt={record.started_at}
        finishedAt={record.finished_at}
        durationMs={record.duration_ms}
      />
      <AttributionFields record={record} />
      <Field label="Config model" value={record.config_model} />
      <Field label="Model" value={record.model} />
      <Field label="Temperature" value={formatOptionalNumber(record.temperature)} />
      <Field label="Max tokens" value={formatOptionalNumber(record.max_tokens)} />
      <Field label="Reasoning effort" value={record.reasoning_effort} />
      {record.model_settings != null && (
        <LabeledBlock label="Model settings" text={recordJsonValue(record.model_settings)} />
      )}
      {isPresentList(record.tools) && (
        <Stack gap={4}>
          <Text size="sm" fw={600}>
            Tools offered
          </Text>
          <PlainRecordText>{record.tools.join(', ')}</PlainRecordText>
        </Stack>
      )}
      <Field label="Response schema" value={record.response_schema} />
      <Field label="Tokens" value={formatTokensLine(record.tokens)} />
      <Divider />
      <Text size="sm" fw={600}>
        Prompt
      </Text>
      <Accordion multiple defaultValue={openIds} variant="contained">
        {record.prompt_messages.map((message, index) => (
          <Accordion.Item key={`msg-${index}`} value={`msg-${index}`}>
            <Accordion.Control>
              <Text size="sm" fw={500}>
                {message.role}
                {isPresentString(message.name) ? ` (${message.name})` : ''}
              </Text>
            </Accordion.Control>
            <Accordion.Panel>
              <Stack gap="xs">
                {isPresentString(message.tool_call_id) && (
                  <Field label="Tool call id" value={message.tool_call_id} mono />
                )}
                <LabeledBlock label="Content" text={formatMessageContent(message.content)} />
                {isPresentList(message.tool_calls) &&
                  message.tool_calls.map((toolCall, toolIndex) => (
                    <ToolCallBlock key={toolIndex} toolCall={toolCall} />
                  ))}
              </Stack>
            </Accordion.Panel>
          </Accordion.Item>
        ))}
      </Accordion>
      {isPresentString(record.response_text) && (
        <Stack gap={4}>
          <Text size="sm" fw={600}>
            Response text
          </Text>
          <PlainRecordText>{record.response_text}</PlainRecordText>
        </Stack>
      )}
      {isPresentList(record.response_tool_calls) && (
        <Stack gap="xs">
          <Text size="sm" fw={600}>
            Response tool calls
          </Text>
          {record.response_tool_calls.map((toolCall, index) => (
            <ToolCallBlock key={index} toolCall={toolCall} />
          ))}
        </Stack>
      )}
      {record.structured_response != null && (
        <LabeledBlock label="Structured response" text={recordJsonValue(record.structured_response)} />
      )}
      {record.usage != null && (
        <LabeledBlock label="Usage" text={recordJsonValue(record.usage)} />
      )}
      {record.response_metadata != null && (
        <LabeledBlock label="Response metadata" text={recordJsonValue(record.response_metadata)} />
      )}
      {isPresentString(record.error) && (
        <Stack gap={4}>
          <Text size="sm" fw={600}>
            Error
          </Text>
          <PlainRecordText>{record.error}</PlainRecordText>
        </Stack>
      )}
      <Anchor component={Link} to={`/calls?${toolCallsLink}`} size="sm">
        Tool calls of this call
      </Anchor>
    </Stack>
  )
}

function ToolCallRecord({
  record,
  currentFilters,
}: {
  record: ToolCallView
  currentFilters: Record<string, string | undefined>
}) {
  const parentLink = filtersToSearchParams(currentFilters, { call: record.parent_call_id }).toString()
  return (
    <Stack gap="md">
      <Title order={4}>Tool call</Title>
      <RecordMeta
        status={callStatusLabel(record.status, record.interrupted)}
        startedAt={record.started_at}
        finishedAt={record.finished_at}
        durationMs={record.duration_ms}
      />
      <AttributionFields record={record} />
      <Field label="Tool name" value={record.tool_name} />
      <Field label="Tool call id" value={record.tool_call_id} mono />
      {record.arguments != null && (
        <LabeledBlock label="Arguments" text={recordJsonValue(record.arguments)} />
      )}
      {record.result != null && (
        <LabeledBlock label="Result" text={recordJsonValue(record.result)} />
      )}
      {/* A Story Bible tool's error is the refusal or the conflict as JSON text. */}
      <LabeledBlock label="Error" text={recordJsonValue(record.error)} />

      <Anchor component={Link} to={`/calls?${parentLink}`} size="sm">
        Parent model call
      </Anchor>
    </Stack>
  )
}

function RecordMeta({
  status,
  startedAt,
  finishedAt,
  durationMs,
}: {
  status: string
  startedAt: string
  finishedAt: string
  durationMs: number | null
}) {
  return (
    <Stack gap={4}>
      <Field label="Status" value={status} />
      <Field label="Started" value={formatLocalTime(startedAt)} />
      <Field label="Finished" value={isPresentString(finishedAt) ? formatLocalTime(finishedAt) : '—'} />
      <Field label="Duration" value={formatDurationMs(durationMs) ?? '—'} />
    </Stack>
  )
}

function AttributionFields({
  record,
}: {
  record: {
    run_id: string
    thread_id: string
    workflow_run_id: string
    story_id: string
    workflow: string
    node_id: string
    config_id: string
    instance_id: string
    user_id?: string
  }
}) {
  const fields: [string, string][] = [
    ['Run id', record.run_id],
    ['Thread id', record.thread_id],
    ['Workflow run id', record.workflow_run_id],
    ['Story id', record.story_id],
    ['Workflow', record.workflow],
    ['Node id', record.node_id],
    ['Config id', record.config_id],
    ['Instance id', record.instance_id],
  ]
  if ('user_id' in record && isPresentString(record.user_id)) {
    fields.push(['User id', record.user_id])
  }
  return (
    <Stack gap={4}>
      {fields.map(([label, value]) =>
        isPresentString(value) ? <Field key={label} label={label} value={value} mono /> : null,
      )}
    </Stack>
  )
}

function Field({
  label,
  value,
  mono,
}: {
  label: string
  value: string | null | undefined
  mono?: boolean
}) {
  if (!isPresentString(value) && value !== '—') return null
  const shown = value ?? '—'
  return (
    <Group gap="xs" wrap="nowrap" align="flex-start">
      <Text size="sm" fw={600} miw={120}>
        {label}
      </Text>
      <PlainRecordText size="sm" ff={mono ? 'monospace' : undefined} style={{ flex: 1 }}>
        {shown}
      </PlainRecordText>
    </Group>
  )
}

function LabeledBlock({ label, text }: { label: string; text: string }) {
  if (!isPresentString(text)) return null
  return (
    <Stack gap={4}>
      <Text size="sm" fw={600}>
        {label}
      </Text>
      <RecordJsonBlock text={text} />
    </Stack>
  )
}

function ToolCallBlock({ toolCall }: { toolCall: LoggedToolCallView }) {
  return (
    <Stack gap={4} pl="xs" style={{ borderLeft: '2px solid var(--mantine-color-gray-3)' }}>
      <PlainRecordText size="sm" fw={600}>
        {toolCall.name}
      </PlainRecordText>
      <Text size="xs" c="dimmed">
        id: {toolCall.id}
      </Text>
      <RecordJsonBlock text={JSON.stringify(toolCall.args, null, 2)} />
    </Stack>
  )
}

function formatOptionalNumber(value: number | null): string | null {
  if (value == null) return null
  return String(value)
}
