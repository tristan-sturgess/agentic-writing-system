import type { components } from '../api/schema'

type TranscriptItem = components['schemas']['TranscriptItem']
type EndedBy = components['schemas']['EndedBy']

export type ToolCallState = 'running' | 'success' | 'error' | 'pending'

export type TranscriptLine =
  | { kind: 'user'; text: string }
  | { kind: 'assistant'; text: string }
  | {
      kind: 'tool'
      toolCallId: string
      name: string
      arguments: Record<string, unknown>
      state: ToolCallState
      result: string | null
      error: string | null
      recordIds: string[]
    }

export type TurnEnd =
  | { kind: 'success' }
  | { kind: 'cancelled'; endedBy: EndedBy }
  | { kind: 'error'; message: string }

export type StreamEventType =
  | 'started'
  | 'assistant_delta'
  | 'tool_call'
  | 'tool_result'
  | 'commit'
  | 'done'
  | 'cancelled'
  | 'error'

const TERMINAL: ReadonlySet<StreamEventType> = new Set(['done', 'cancelled', 'error'])

/**
 * Whether the service sent this event. EventSource also gives a dropped connection to the
 * listeners for `error`, as a plain Event with no data, and that is not the turn failing.
 */
export function sentByService(event: Event): event is MessageEvent<string> {
  return typeof (event as MessageEvent<unknown>).data === 'string'
}

/** Whether a stream event with this sequence should change the transcript. */
export function shouldApplyStreamEvent(sequence: number, highest: number, type: StreamEventType): boolean {
  if (TERMINAL.has(type)) return true
  return sequence > highest
}

function mergeRecordIds(existing: readonly string[], more: readonly string[]): string[] {
  return [...new Set([...existing, ...more])]
}

export function applyCommitRecordIds(
  tool: Extract<TranscriptLine, { kind: 'tool' }>,
  recordIds: readonly string[],
): Extract<TranscriptLine, { kind: 'tool' }> {
  return { ...tool, recordIds: mergeRecordIds(tool.recordIds, recordIds) }
}

/** The transcript display model from stored thread items. */
export function buildTranscript(
  items: readonly TranscriptItem[],
  options?: { forLiveTurn?: boolean },
): TranscriptLine[] {
  const lines: TranscriptLine[] = []
  const tools = new Map<string, Extract<TranscriptLine, { kind: 'tool' }>>()
  const live = options?.forLiveTurn === true

  for (const item of items) {
    if (item.type === 'user') {
      lines.push({ kind: 'user', text: item.text })
    } else if (item.type === 'assistant') {
      lines.push({ kind: 'assistant', text: item.text })
    } else if (item.type === 'tool_call') {
      const line: Extract<TranscriptLine, { kind: 'tool' }> = {
        kind: 'tool',
        toolCallId: item.tool_call_id,
        name: item.name,
        arguments: item.arguments,
        state: live ? 'running' : 'pending',
        result: null,
        error: null,
        recordIds: [],
      }
      tools.set(item.tool_call_id, line)
      lines.push(line)
    } else if (item.type === 'tool_result') {
      const line = tools.get(item.tool_call_id)
      if (line) {
        line.state = item.status === 'success' ? 'success' : 'error'
        line.result = item.result
        line.error = item.error
      }
    } else if (item.type === 'commit') {
      const line = tools.get(item.tool_call_id)
      if (line) {
        const next = applyCommitRecordIds(line, item.record_ids)
        line.recordIds = next.recordIds
      }
    }
  }
  return cloneLines(lines)
}

/** When joining a running turn, keep through the last writer message. */
export function cutTranscriptAfterLastUser(lines: readonly TranscriptLine[]): TranscriptLine[] {
  let lastUser = -1
  for (let i = 0; i < lines.length; i++) {
    if (lines[i].kind === 'user') lastUser = i
  }
  if (lastUser < 0) return []
  return cloneLines(lines.slice(0, lastUser + 1))
}

function cloneLines(lines: readonly TranscriptLine[]): TranscriptLine[] {
  return lines.map((line) => (line.kind === 'tool' ? { ...line, recordIds: [...line.recordIds] } : { ...line }))
}

function cloneTool(line: Extract<TranscriptLine, { kind: 'tool' }>): Extract<TranscriptLine, { kind: 'tool' }> {
  return { ...line, recordIds: [...line.recordIds] }
}

function replaceTool(
  lines: TranscriptLine[],
  toolCallId: string,
  patch: (tool: Extract<TranscriptLine, { kind: 'tool' }>) => Extract<TranscriptLine, { kind: 'tool' }>,
): TranscriptLine[] {
  return lines.map((line) =>
    line.kind === 'tool' && line.toolCallId === toolCallId ? patch(line) : line,
  )
}

/** Apply one typed stream event and return a new transcript. */
export function applyStreamEvent(
  lines: readonly TranscriptLine[],
  type: StreamEventType,
  data: unknown,
): TranscriptLine[] {
  const next = cloneLines(lines)
  if (type === 'assistant_delta') {
    const chunk = (data as { text?: string }).text ?? ''
    const last = next[next.length - 1]
    if (last?.kind === 'assistant') {
      next[next.length - 1] = { kind: 'assistant', text: last.text + chunk }
    } else {
      next.push({ kind: 'assistant', text: chunk })
    }
    return next
  }
  if (type === 'tool_call') {
    const payload = data as { tool_call_id: string; name: string; arguments: Record<string, unknown> }
    next.push({
      kind: 'tool',
      toolCallId: payload.tool_call_id,
      name: payload.name,
      arguments: payload.arguments,
      state: 'running',
      result: null,
      error: null,
      recordIds: [],
    })
    return next
  }
  if (type === 'tool_result') {
    const payload = data as {
      tool_call_id: string
      status: 'success' | 'error'
      result: string | null
      error: string | null
    }
    return replaceTool(next, payload.tool_call_id, (tool) =>
      cloneTool({
        ...tool,
        state: payload.status === 'success' ? 'success' : 'error',
        result: payload.result,
        error: payload.error,
      }),
    )
  }
  if (type === 'commit') {
    const payload = data as { tool_call_id: string; record_ids: string[] }
    return replaceTool(next, payload.tool_call_id, (tool) =>
      cloneTool(applyCommitRecordIds(tool, payload.record_ids)),
    )
  }
  return next
}

export function turnEndFromEvent(type: 'done' | 'cancelled' | 'error', data: unknown): TurnEnd {
  if (type === 'done') return { kind: 'success' }
  if (type === 'cancelled') {
    const endedBy = (data as { ended_by?: EndedBy }).ended_by ?? 'stop'
    return { kind: 'cancelled', endedBy }
  }
  return { kind: 'error', message: (data as { message?: string }).message ?? 'The turn failed.' }
}

/** A turn the API still counts as running. An interrupted one is stored as running and is not. */
export function turnIsLive(
  status: components['schemas']['TurnStatus'] | null | undefined,
  interrupted: boolean,
): boolean {
  return status === 'running' && !interrupted
}

export const TURN_INTERRUPTED = 'The turn was interrupted.'

export function turnEndFromRow(
  status: components['schemas']['TurnStatus'],
  endedBy: EndedBy | null,
  error: string | null,
  interrupted: boolean,
): TurnEnd | null {
  if (status === 'running' && interrupted) return { kind: 'error', message: TURN_INTERRUPTED }
  if (status === 'success') return { kind: 'success' }
  if (status === 'cancelled') return { kind: 'cancelled', endedBy: endedBy ?? 'stop' }
  if (status === 'error') return { kind: 'error', message: error ?? 'The turn failed.' }
  return null
}

export function turnEndMessage(end: TurnEnd): string | null {
  if (end.kind === 'success') return null
  if (end.kind === 'cancelled') {
    if (end.endedBy === 'recursion_limit') return 'The turn reached the limit on its length.'
    return 'The turn was stopped.'
  }
  return end.message
}

export function toolStateLabel(state: ToolCallState): string {
  if (state === 'running') return 'running'
  if (state === 'success') return 'succeeded'
  if (state === 'error') return 'failed'
  return 'no result'
}

/** Pretty-print JSON text when it parses, otherwise return it unchanged. */
export function formatToolText(text: string): string {
  const trimmed = text.trim()
  if (trimmed === '') return text
  try {
    return JSON.stringify(JSON.parse(trimmed), null, 2)
  } catch {
    return text
  }
}

export function formatToolJson(value: Record<string, unknown>): string {
  return JSON.stringify(value, null, 2)
}