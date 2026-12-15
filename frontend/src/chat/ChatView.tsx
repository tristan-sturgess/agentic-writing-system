import {
  Alert,
  Anchor,
  Button,
  Code,
  Group,
  Loader,
  Modal,
  SegmentedControl,
  Stack,
  Text,
  Textarea,
  UnstyledButton,
} from '@mantine/core'
import { useDisclosure } from '@mantine/hooks'
import { useEffect, useRef, useState } from 'react'
import { Link } from 'react-router'

import { describeFailure } from '../api/client'
import { useStory } from '../pages/storyContext'
import { indexRecords, labelOf, type RecordIndex } from '../story/records'
import { Empty, Prose, RecordLink } from '../story/parts'
import {
  formatToolJson,
  formatToolText,
  toolStateLabel,
  turnEndMessage,
  type TranscriptLine,
} from './transcript'

export function ChatView() {
  const outlet = useStory()
  const chat = outlet?.chat
  const story = outlet?.story
  const recordIndex = story ? indexRecords(story) : null
  const [message, setMessage] = useState('')
  const [sendAlert, setSendAlert] = useState<{ reason: string; needsSettings?: boolean } | null>(null)
  const [confirmNew, setConfirmNew] = useState(false)
  const scrollRef = useRef<HTMLDivElement>(null)
  const stickToEnd = useRef(true)

  const load = chat?.load
  const lines = load?.status === 'ready' ? load.lines : []
  const turnRunning = load?.status === 'ready' && load.turnRunning
  const stopping = load?.status === 'ready' && load.stopping
  const scrollCue =
    load?.status === 'ready'
      ? `${load.lines.length}:${load.lines.reduce((sum, line) => sum + (line.kind === 'assistant' ? line.text.length : 0), 0)}`
      : '0'

  useEffect(() => {
    if (!stickToEnd.current || !scrollRef.current) return
    const node = scrollRef.current
    node.scrollTop = node.scrollHeight
  }, [scrollCue, turnRunning])

  if (!outlet || !chat) return null

  const ready = load?.status === 'ready'
  const agentLabel =
    chat.workflow === 'narrative' ? 'narrative-planning agent' : 'arc-planning agent'

  async function handleSend() {
    if (!chat || !ready || !outlet) return
    const result = await chat.actions.send(message, outlet.selectedId)
    if (result.status === 'refused') {
      setSendAlert({ reason: result.reason, needsSettings: result.needsSettings })
      return
    }
    setSendAlert(null)
    setMessage('')
    stickToEnd.current = true
  }

  const banner = chat.alert

  return (
    <Stack gap="md">
      <Group justify="space-between" align="center">
        <SegmentedControl
          aria-label="Agent"
          data={[
            { label: 'Arc planning', value: 'chat' },
            { label: 'Narrative planning', value: 'narrative' },
          ]}
          value={chat.workflow}
          onChange={(value) => {
            if (value === 'chat' || value === 'narrative') {
              setSendAlert(null)
              chat.setWorkflow(value)
            }
          }}
        />
        <Button
          type="button"
          variant="default"
          size="compact-sm"
          disabled={!ready || turnRunning}
          onClick={() => setConfirmNew(true)}
        >
          New conversation
        </Button>
      </Group>

      {load?.status === 'loading' && (
        <Stack gap="sm">
          <Loader size="sm" />
          <Text size="sm">The conversation is loading.</Text>
        </Stack>
      )}

      {load?.status === 'failed' && (
        <Alert color="red" title="The conversation could not be loaded">
          {describeFailure(load.error)}
        </Alert>
      )}

      {ready && banner && (
        <ChatAlert
          title={banner.title}
          reason={banner.reason}
          needsSettings={banner.needsSettings}
          onDismiss={chat.clearAlert}
        />
      )}

      {ready && (
      <Stack
        ref={scrollRef}
        gap="md"
        mah="min(60vh, 520px)"
        style={{ overflowY: 'auto' }}
        onScroll={() => {
          const node = scrollRef.current
          if (!node) return
          const nearEnd = node.scrollHeight - node.scrollTop - node.clientHeight < 48
          stickToEnd.current = nearEnd
        }}
      >
        {lines.length === 0 ? <Empty>No messages yet.</Empty> : null}
        {recordIndex
          ? lines.map((line, index) => (
              <TranscriptBlock
                key={lineKey(line, index)}
                line={line}
                recordIndex={recordIndex}
                onSelect={outlet.selectRecord}
              />
            ))
          : null}
        {load?.status === 'ready' && load.turnEnd && (
          <Text size="sm" c="dimmed">
            {turnEndMessage(load.turnEnd)}
          </Text>
        )}
        {stopping && (
          <Text size="sm" c="dimmed">
            Stopping…
          </Text>
        )}
      </Stack>
      )}

      {ready && sendAlert && (
        <ChatAlert
          title="The message was not sent"
          reason={sendAlert.reason}
          needsSettings={sendAlert.needsSettings}
          onDismiss={() => setSendAlert(null)}
        />
      )}

      {ready && (
      <Stack gap="xs">
        <Textarea
          value={message}
          onChange={(event) => setMessage(event.currentTarget.value)}
          minRows={3}
          disabled={turnRunning}
          placeholder={`Message the ${agentLabel}`}
        />
        {/* Stop is not where Send was, so a second click on Send cannot stop the turn it started. */}
        <Group justify="space-between">
          {turnRunning ? (
            <Button
              type="button"
              color="red"
              variant="light"
              disabled={stopping}
              onClick={() => void chat.actions.stop()}
            >
              Stop
            </Button>
          ) : (
            <span />
          )}
          <Button
            type="button"
            onClick={() => void handleSend()}
            disabled={turnRunning || message.trim() === ''}
          >
            Send
          </Button>
        </Group>
      </Stack>
      )}

      <Modal opened={confirmNew} onClose={() => setConfirmNew(false)} title="Start a new conversation?">
        <Stack gap="md">
          <Text size="sm">
            The agent will no longer see the earlier messages in this chat. Everything already written to the
            story stays.
          </Text>
          <Group justify="flex-end" gap="xs">
            <Button type="button" variant="default" onClick={() => setConfirmNew(false)}>
              Cancel
            </Button>
            <Button
              type="button"
              onClick={() => {
                setConfirmNew(false)
                void chat.actions.startNewConversation()
                setMessage('')
                setSendAlert(null)
              }}
            >
              Start new conversation
            </Button>
          </Group>
        </Stack>
      </Modal>
    </Stack>
  )
}

function lineKey(line: TranscriptLine, index: number): string {
  if (line.kind === 'tool') return `${line.toolCallId}:${index}`
  return `${line.kind}:${index}`
}

function TranscriptBlock({
  line,
  recordIndex,
  onSelect,
}: {
  line: TranscriptLine
  recordIndex: RecordIndex
  onSelect: (id: string) => void
}) {
  if (line.kind === 'user') {
    return (
      <Stack gap={4}>
        <Text size="xs" c="dimmed" fw={600}>
          You
        </Text>
        <Prose>{line.text}</Prose>
      </Stack>
    )
  }
  if (line.kind === 'assistant') {
    return (
      <Stack gap={4}>
        <Text size="xs" c="dimmed" fw={600}>
          Assistant
        </Text>
        <Prose>{line.text}</Prose>
      </Stack>
    )
  }

  return <ToolLine line={line} recordIndex={recordIndex} onSelect={onSelect} />
}

function ToolLine({
  line,
  recordIndex,
  onSelect,
}: {
  line: Extract<TranscriptLine, { kind: 'tool' }>
  recordIndex: RecordIndex
  onSelect: (id: string) => void
}) {
  const [open, { toggle }] = useDisclosure(false)

  return (
    <Stack gap={4}>
      <Group gap="sm" wrap="wrap" align="center">
        <UnstyledButton onClick={toggle} aria-expanded={open}>
          <Group gap={6} wrap="wrap">
            <Text size="sm" fw={600}>
              {line.name}
            </Text>
            <Text size="sm" c="dimmed">
              ({toolStateLabel(line.state)})
            </Text>
          </Group>
        </UnstyledButton>
        {line.recordIds.length > 0 && (
          <Group gap={6} wrap="wrap">
            {line.recordIds.map((id) => {
              const label = labelOf(recordIndex, id)
              const known = recordIndex.has(id)
              return known ? (
                <RecordLink key={id} id={id} onSelect={onSelect} fw={500}>
                  {label}
                </RecordLink>
              ) : (
                <Text key={id} span size="sm" ff="monospace">
                  {id}
                </Text>
              )
            })}
          </Group>
        )}
      </Group>
      {open && (
        <Stack gap="sm" pl="xs" style={{ borderLeft: '2px solid var(--mantine-color-gray-3)' }}>
          <Text size="xs" fw={600}>
            Arguments
          </Text>
          <Code block style={{ whiteSpace: 'pre-wrap', overflowWrap: 'anywhere' }}>
            {formatToolJson(line.arguments)}
          </Code>
          {(line.result || line.error) && (
            <>
              <Text size="xs" fw={600}>
                {line.state === 'error' ? 'Error' : 'Result'}
              </Text>
              <Code block style={{ whiteSpace: 'pre-wrap', overflowWrap: 'anywhere' }}>
                {formatToolText(line.state === 'error' ? (line.error ?? '') : (line.result ?? ''))}
              </Code>
            </>
          )}
        </Stack>
      )}
    </Stack>
  )
}

function ChatAlert({
  title,
  reason,
  needsSettings,
  onDismiss,
}: {
  title: string
  reason: string
  needsSettings?: boolean
  onDismiss: () => void
}) {
  return (
    <Alert color="red" title={title} withCloseButton onClose={onDismiss}>
      {needsSettings ? (
        <Text size="sm">
          {reason}{' '}
          <Anchor component={Link} to="/settings">
            Open Settings
          </Anchor>
        </Text>
      ) : (
        <Text size="sm">{reason}</Text>
      )}
    </Alert>
  )
}