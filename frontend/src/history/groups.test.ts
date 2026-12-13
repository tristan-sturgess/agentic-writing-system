import { expect, test } from 'vitest'

import type { CommitView } from '../api/client'
import { groupHistory, groupKey, normalizeThreadId } from './groups'

function commit(
  id: string,
  patch: Partial<CommitView> & { reverts?: string[] } = {},
): CommitView {
  return {
    commit_id: id,
    committed_at: patch.committed_at ?? '2026-01-01T00:00:00Z',
    source: patch.reverts?.length ? 'revert' : (patch.source ?? 'user'),
    thread_id: patch.thread_id ?? null,
    run_id: patch.run_id ?? null,
    tool_call_id: null,
    reverts: patch.reverts ?? [],
    changes: patch.changes ?? [],
    ...patch,
  }
}

test('normalizeThreadId treats null and empty as no thread', () => {
  expect(normalizeThreadId(null)).toBe('')
  expect(normalizeThreadId(undefined)).toBe('')
  expect(normalizeThreadId('')).toBe('')
  expect(normalizeThreadId('thread-1')).toBe('thread-1')
})

test('groupKey is null without a run_id', () => {
  expect(groupKey({ thread_id: 't', run_id: null })).toBeNull()
  expect(groupKey({ thread_id: 't', run_id: '' })).toBeNull()
})

test('interleaved turns and a hand edit keep order at each newest commit', () => {
  const turnA1 = commit('a1', {
    run_id: 'run-a',
    thread_id: 'thread-a',
    committed_at: '2026-01-01T10:00:00Z',
  })
  const turnA2 = commit('a2', {
    run_id: 'run-a',
    thread_id: 'thread-a',
    committed_at: '2026-01-01T12:00:00Z',
  })
  const hand = commit('hand', { committed_at: '2026-01-01T11:00:00Z' })
  const turnB1 = commit('b1', {
    run_id: 'run-b',
    thread_id: 'thread-b',
    committed_at: '2026-01-01T09:00:00Z',
  })
  const history = [turnA2, hand, turnB1, turnA1]
  const items = groupHistory(history)
  expect(items.map((item) =>
    item.kind === 'group'
      ? `group:${item.run_id}:${item.commits.map((c) => c.commit_id).join(',')}`
      : `commit:${item.commit.commit_id}`,
  )).toEqual(['group:run-a:a2,a1', 'commit:hand', 'group:run-b:b1'])
})

test('same run_id with and without a thread are two groups', () => {
  const client = commit('c1', { run_id: 'shared', thread_id: null })
  const agent = commit('a1', { run_id: 'shared', thread_id: 'thread-1' })
  const items = groupHistory([client, agent])
  expect(items).toHaveLength(2)
  expect(items[0]).toMatchObject({ kind: 'group', groupKind: 'client', commits: [client] })
  expect(items[1]).toMatchObject({ kind: 'group', groupKind: 'agent', commits: [agent] })
})

test('a thread without run_id stays a lone commit', () => {
  const lone = commit('lone', { thread_id: 'thread-1', run_id: null })
  const items = groupHistory([lone])
  expect(items).toEqual([{ kind: 'commit', commit: lone }])
})

test('workflow commits are a scene write', () => {
  const newer = commit('w2', {
    source: 'workflow',
    run_id: 'run-s',
    thread_id: 'turn-1',
    committed_at: '2026-01-01T12:00:00Z',
  })
  const older = commit('w1', {
    source: 'workflow',
    run_id: 'run-s',
    thread_id: 'turn-1',
    committed_at: '2026-01-01T10:00:00Z',
  })
  const items = groupHistory([newer, older])
  expect(items).toHaveLength(1)
  expect(items[0]).toMatchObject({
    kind: 'group',
    groupKind: 'scene',
    run_id: 'run-s',
    thread_id: 'turn-1',
    commits: [newer, older],
  })
})

test('one commit with a run_id is still a group', () => {
  const only = commit('only', { run_id: 'run-1', thread_id: 'thread-1' })
  const items = groupHistory([only])
  expect(items).toHaveLength(1)
  expect(items[0]).toMatchObject({
    kind: 'group',
    commits: [only],
    revertTurnOffered: true,
  })
})

test('revert turn is hidden when every commit in the group is undone', () => {
  const edit1 = commit('e1', {
    run_id: 'run-1',
    thread_id: 'thread-1',
    committed_at: '2026-01-02T00:00:00Z',
  })
  const edit2 = commit('e2', {
    run_id: 'run-1',
    thread_id: 'thread-1',
    committed_at: '2026-01-01T00:00:00Z',
  })
  const undoGroup = commit('undo-turn', {
    source: 'revert',
    reverts: ['e1', 'e2'],
    run_id: 'run-1',
    thread_id: 'thread-1',
    committed_at: '2026-01-03T00:00:00Z',
  })
  const history = [undoGroup, edit1, edit2]
  const items = groupHistory(history)
  const group = items.find((item) => item.kind === 'group')
  expect(group?.kind).toBe('group')
  if (group?.kind !== 'group') return
  expect(group.revertTurnOffered).toBe(false)
})

test('revert turn is offered again after the group revert is itself reverted', () => {
  const edit = commit('e1', { run_id: 'run-1', thread_id: 'thread-1' })
  const undoTurn = commit('undo-turn', {
    source: 'revert',
    reverts: ['e1'],
    run_id: 'run-1',
    thread_id: 'thread-1',
  })
  const undoRevert = commit('undo-revert', { source: 'revert', reverts: ['undo-turn'] })
  const items = groupHistory([undoRevert, undoTurn, edit])
  const group = items.find((item) => item.kind === 'group')
  expect(group?.kind).toBe('group')
  if (group?.kind !== 'group') return
  expect(group.revertTurnOffered).toBe(true)
})

test('revert turn stays offered when only one commit in the group is undone', () => {
  const first = commit('e1', {
    run_id: 'run-1',
    thread_id: 'thread-1',
    committed_at: '2026-01-02T00:00:00Z',
  })
  const second = commit('e2', {
    run_id: 'run-1',
    thread_id: 'thread-1',
    committed_at: '2026-01-01T00:00:00Z',
  })
  const undoOne = commit('undo-one', { source: 'revert', reverts: ['e1'] })
  const items = groupHistory([undoOne, first, second])
  const group = items.find((item) => item.kind === 'group')
  expect(group?.kind).toBe('group')
  if (group?.kind !== 'group') return
  expect(group.revertTurnOffered).toBe(true)
})

test('revert turn is hidden when the turn undid its own commit', () => {
  const made = commit('made', { run_id: 'run-1', thread_id: 'thread-1' })
  const tookBack = commit('took-back', {
    source: 'revert',
    run_id: 'run-1',
    thread_id: 'thread-1',
    reverts: ['made'],
  })
  const [group] = groupHistory([tookBack, made])
  expect(group).toMatchObject({ kind: 'group', revertTurnOffered: false })
})

test("revert turn is offered for a turn's revert of a commit outside it", () => {
  const hand = commit('hand')
  const made = commit('made', { run_id: 'run-1', thread_id: 'thread-1' })
  const tookBackHand = commit('took-back-hand', {
    source: 'revert',
    run_id: 'run-1',
    thread_id: 'thread-1',
    reverts: ['hand'],
  })
  const undoMade = commit('undo-made', { source: 'revert', reverts: ['made'] })
  const items = groupHistory([undoMade, tookBackHand, made, hand])
  const group = items.find((item) => item.kind === 'group')
  expect(group).toMatchObject({ revertTurnOffered: true })
})
