// Turn together the commits that share a run_id and thread_id.
// The history stays flat from the API; this prepares what the view lists.

import type { CommitView } from '../api/client'
import { revertedBy } from './changes'

export type GroupKind = 'agent' | 'client' | 'scene'

export type HistoryCommit = { kind: 'commit'; commit: CommitView }

export type HistoryGroup = {
  kind: 'group'
  groupKind: GroupKind
  thread_id: string
  run_id: string
  commits: CommitView[]
  newestAt: string
  revertTurnOffered: boolean
}

export type HistoryItem = HistoryCommit | HistoryGroup

/** Null, undefined, and empty string are no thread. */
export function normalizeThreadId(threadId: string | null | undefined): string {
  return threadId ?? ''
}

/** Non-empty run_id plus thread_id identifies a group; otherwise the commit stands alone. */
export function groupKey(commit: Pick<CommitView, 'thread_id' | 'run_id'>): string | null {
  const runId = commit.run_id
  if (runId == null || runId === '') return null
  return `${normalizeThreadId(commit.thread_id)}\0${runId}`
}

function groupKindOf(threadId: string, commits: readonly CommitView[]): GroupKind {
  if (commits.length > 0 && commits.every((commit) => commit.source === 'workflow')) {
    return 'scene'
  }
  return threadId === '' ? 'client' : 'agent'
}

function collectGroups(commits: readonly CommitView[]): Map<string, CommitView[]> {
  const groups = new Map<string, CommitView[]>()
  for (const commit of commits) {
    const key = groupKey(commit)
    if (key == null) continue
    const list = groups.get(key)
    if (list) list.push(commit)
    else groups.set(key, [commit])
  }
  return groups
}

/**
 * Newest first. A group is listed once, at its newest commit; commits in the
 * group are newest first. Revert turn is offered unless every commit in the
 * group is undone, using the whole history for {@link revertedBy}.
 */
export function groupHistory(commits: readonly CommitView[]): HistoryItem[] {
  const byGroup = collectGroups(commits)
  const undone = revertedBy(commits)
  const emitted = new Set<string>()
  const items: HistoryItem[] = []

  for (const commit of commits) {
    const key = groupKey(commit)
    if (key == null) {
      items.push({ kind: 'commit', commit })
      continue
    }
    if (emitted.has(key)) continue
    emitted.add(key)
    const groupCommits = byGroup.get(key) ?? [commit]
    const threadId = normalizeThreadId(commit.thread_id)
    items.push({
      kind: 'group',
      groupKind: groupKindOf(threadId, groupCommits),
      thread_id: threadId,
      run_id: commit.run_id!,
      commits: groupCommits,
      newestAt: groupCommits[0]!.committed_at,
      revertTurnOffered: revertTurnOffered(groupCommits, undone),
    })
  }

  return items
}

/**
 * Offered while some commit of the group is not undone. A revert that only
 * undid commits of the same group does not count: when it is all that is
 * left, the turn already undid itself, or a client's revert of the group
 * carries the group's run_id, and the service would refuse with nothing to
 * revert. A revert in the group that undid a commit outside it does count.
 */
function revertTurnOffered(
  groupCommits: readonly CommitView[],
  undone: ReadonlyMap<string, string>,
): boolean {
  const inGroup = new Set(groupCommits.map((c) => c.commit_id))
  return groupCommits.some(
    (c) =>
      !undone.has(c.commit_id) &&
      !(c.reverts.length > 0 && c.reverts.every((id) => inGroup.has(id))),
  )
}
