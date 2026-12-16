import type { LaunchRun } from '../api/client'

/** Nodes a fixture workflow offers on the run screen, in registry order. */

const CHAT_NODES = ['chat', 'judge', 'probe'] as const
const NARRATIVE_NODES = ['narrative', 'judge', 'probe'] as const
const SCENE_NODES = [
  'scene_outline',
  'scene_draft',
  'scene_critique',
  'scene_rewrite',
  'judge',
  'probe',
] as const

export function nodeIdsForWorkflow(workflow: string): readonly string[] {
  if (workflow === 'narrative') return NARRATIVE_NODES
  if (workflow === 'scene') return SCENE_NODES
  return CHAT_NODES
}

export function isMultiNode(nodeId: string): boolean {
  return nodeId === 'judge' || nodeId === 'probe'
}

/** The writer config is the chat, narrative, or scene-draft node. */
export function writerNodeId(workflow: string): string {
  if (workflow === 'narrative') return 'narrative'
  if (workflow === 'scene') return 'scene_draft'
  return 'chat'
}

export function emptyUsesDefault(defaultConfigId: string | null | undefined): string {
  if (defaultConfigId) return `Empty uses the default, ${defaultConfigId}.`
  return 'Empty uses the default.'
}

export type LaunchChoices = {
  /** Single-config nodes. A missing or blank id is unnamed. */
  singles: Readonly<Record<string, string | null | undefined>>
  judgeConfigIds: readonly string[]
  probeConfigIds: readonly string[]
  comment: string
  baseCommit: string
}

/** Config fields shared by a single launch and a batch. Null leaves a node unnamed. */
export type LaunchConfigBody = Pick<
  LaunchRun,
  | 'config_id'
  | 'judge_config_ids'
  | 'probe_config_ids'
  | 'outline_config_id'
  | 'critique_config_id'
  | 'rewrite_config_id'
  | 'comment'
  | 'base_commit'
>

/**
 * Workflow used to build a batch body. Scene configs are sent only when every
 * fixture in the batch is a scene fixture. A mixed batch is refused if it names one.
 */
export function batchLaunchWorkflow(workflows: readonly string[]): string {
  if (workflows.length > 0 && workflows.every((workflow) => workflow === 'scene')) return 'scene'
  return 'chat'
}

function named(value: string | null | undefined): string | null {
  if (value == null || value === '') return null
  return value
}

/**
 * Configs a launch sends. The outline select is never the writer config.
 * A chat or narrative launch sends the scene configs as null: naming one is refused.
 */
export function launchConfigBody(workflow: string, choices: LaunchChoices): LaunchConfigBody {
  const scene = workflow === 'scene'
  return {
    config_id: named(choices.singles[writerNodeId(workflow)]),
    judge_config_ids: [...choices.judgeConfigIds],
    probe_config_ids: [...choices.probeConfigIds],
    outline_config_id: scene ? named(choices.singles.scene_outline) : null,
    critique_config_id: scene ? named(choices.singles.scene_critique) : null,
    rewrite_config_id: scene ? named(choices.singles.scene_rewrite) : null,
    comment: choices.comment,
    base_commit: choices.baseCommit,
  }
}
