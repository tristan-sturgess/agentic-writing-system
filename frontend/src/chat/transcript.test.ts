import { describe, expect, it } from 'vitest'

import {
  applyStreamEvent,
  buildTranscript,
  cutTranscriptAfterLastUser,
  shouldApplyStreamEvent,
  turnEndMessage,
  turnEndFromEvent,
} from './transcript'
import type { components } from '../api/schema'

type TranscriptItem = components['schemas']['TranscriptItem']

describe('buildTranscript', () => {
  it('pairs a tool result with its tool call', () => {
    const lines = buildTranscript([
      { type: 'user', text: 'hi' },
      { type: 'tool_call', tool_call_id: 'c1', name: 'create_entity', arguments: { name: 'Mara' } },
      { type: 'tool_result', tool_call_id: 'c1', status: 'success', result: 'ok', error: null },
      { type: 'assistant', text: 'done' },
    ])
    expect(lines).toHaveLength(3)
    const tool = lines[1]
    expect(tool.kind).toBe('tool')
    if (tool.kind === 'tool') {
      expect(tool.state).toBe('success')
      expect(tool.result).toBe('ok')
    }
  })

  it('applies commit items to the tool line', () => {
    const lines = buildTranscript([
      { type: 'tool_call', tool_call_id: 'x', name: 't', arguments: {} },
      { type: 'tool_result', tool_call_id: 'x', status: 'success', result: 'ok', error: null },
      { type: 'commit', tool_call_id: 'x', commit_id: 'cm', record_ids: ['e1'] },
    ])
    const tool = lines[0]
    expect(tool.kind).toBe('tool')
    if (tool.kind === 'tool') expect(tool.recordIds).toEqual(['e1'])
  })

  it('shows no result for an unresolved tool on a stored transcript', () => {
    const lines = buildTranscript([
      { type: 'tool_call', tool_call_id: 'x', name: 't', arguments: {} },
    ])
    const tool = lines[0]
    expect(tool.kind).toBe('tool')
    if (tool.kind === 'tool') expect(tool.state).toBe('pending')
  })
})

describe('stored transcript matches stream replay', () => {
  it('builds the same lines as applying the turn events', () => {
    const events: { type: Parameters<typeof applyStreamEvent>[1]; data: unknown }[] = [
      { type: 'assistant_delta', data: { text: 'Hello' } },
      {
        type: 'tool_call',
        data: { tool_call_id: 'a', name: 'create_entity', arguments: { name: 'Mara' } },
      },
      {
        type: 'tool_result',
        data: { tool_call_id: 'a', status: 'success', result: 'ok', error: null },
      },
      { type: 'commit', data: { tool_call_id: 'a', commit_id: 'c', record_ids: ['e1'] } },
    ]
    let streamed: ReturnType<typeof applyStreamEvent> = []
    for (const event of events) {
      streamed = applyStreamEvent(streamed, event.type, event.data)
    }

    const items: TranscriptItem[] = [
      { type: 'assistant', text: 'Hello' },
      { type: 'tool_call', tool_call_id: 'a', name: 'create_entity', arguments: { name: 'Mara' } },
      { type: 'tool_result', tool_call_id: 'a', status: 'success', result: 'ok', error: null },
      { type: 'commit', tool_call_id: 'a', commit_id: 'c', record_ids: ['e1'] },
    ]
  const stored = buildTranscript(items)
    expect(stored).toEqual(streamed)
  })
})

describe('cutTranscriptAfterLastUser', () => {
  it('keeps through the last user line', () => {
    const base = buildTranscript([
      { type: 'user', text: 'one' },
      { type: 'assistant', text: 'a' },
      { type: 'user', text: 'two' },
      { type: 'assistant', text: 'b' },
    ])
    const cut = cutTranscriptAfterLastUser(base)
    expect(cut).toHaveLength(3)
    expect(cut[2]).toEqual({ kind: 'user', text: 'two' })
  })
})

describe('applyStreamEvent', () => {
  it('extends one assistant message across consecutive deltas', () => {
    let lines = applyStreamEvent([], 'assistant_delta', { text: 'Hello ' })
    lines = applyStreamEvent(lines, 'assistant_delta', { text: 'world' })
    expect(lines).toEqual([{ kind: 'assistant', text: 'Hello world' }])
  })

  it('starts a new assistant message after a tool call', () => {
    let lines = applyStreamEvent([], 'tool_call', {
      tool_call_id: 'x',
      name: 't',
      arguments: {},
    })
    lines = applyStreamEvent(lines, 'assistant_delta', { text: 'After' })
    expect(lines.filter((l) => l.kind === 'assistant')).toEqual([{ kind: 'assistant', text: 'After' }])
  })

  it('attaches commit record ids to the tool line', () => {
    let lines = applyStreamEvent([], 'tool_call', {
      tool_call_id: 'x',
      name: 't',
      arguments: {},
    })
    lines = applyStreamEvent(lines, 'commit', {
      commit_id: 'cm',
      tool_call_id: 'x',
      record_ids: ['e1', 'e2'],
    })
    const tool = lines[0]
    expect(tool.kind).toBe('tool')
    if (tool.kind === 'tool') expect(tool.recordIds).toEqual(['e1', 'e2'])
  })
})

describe('shouldApplyStreamEvent', () => {
  it('ignores replayed non-terminal events', () => {
    expect(shouldApplyStreamEvent(2, 5, 'assistant_delta')).toBe(false)
    expect(shouldApplyStreamEvent(6, 5, 'assistant_delta')).toBe(true)
  })

  it('always applies terminal events', () => {
    expect(shouldApplyStreamEvent(1, 99, 'done')).toBe(true)
  })
})

describe('turnEndMessage', () => {
  it('describes a stop and a failure', () => {
    expect(turnEndMessage(turnEndFromEvent('cancelled', { ended_by: 'stop' }))).toBe('The turn was stopped.')
    expect(turnEndMessage(turnEndFromEvent('error', { message: 'boom' }))).toBe('boom')
  })
})