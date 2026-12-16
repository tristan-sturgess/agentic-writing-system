import { expect, test } from 'vitest'

import {
  batchLaunchWorkflow,
  emptyUsesDefault,
  launchConfigBody,
  nodeIdsForWorkflow,
  writerNodeId,
} from './launchConfigs'

test('each workflow offers its nodes in registry order', () => {
  expect(nodeIdsForWorkflow('chat')).toEqual(['chat', 'judge', 'probe'])
  expect(nodeIdsForWorkflow('narrative')).toEqual(['narrative', 'judge', 'probe'])
  expect(nodeIdsForWorkflow('scene')).toEqual([
    'scene_outline',
    'scene_draft',
    'scene_critique',
    'scene_rewrite',
    'judge',
    'probe',
  ])
})

test('the writer config is the draft on a scene fixture, and the outline is its own field', () => {
  const body = launchConfigBody('scene', {
    singles: {
      chat: 'orchestration',
      scene_outline: 'structure',
      scene_draft: 'writing',
      scene_critique: 'judgment',
      scene_rewrite: null,
    },
    judgeConfigIds: ['judgment'],
    probeConfigIds: [],
    comment: 'note',
    baseCommit: 'abc',
  })
  expect(writerNodeId('scene')).toBe('scene_draft')
  expect(body.config_id).toBe('writing')
  expect(body.outline_config_id).toBe('structure')
  expect(body.critique_config_id).toBe('judgment')
  expect(body.rewrite_config_id).toBeNull()
  expect(body.judge_config_ids).toEqual(['judgment'])
  expect(body.probe_config_ids).toEqual([])
  expect(body.comment).toBe('note')
  expect(body.base_commit).toBe('abc')
})

test('a chat launch names the chat node and does not name scene configs', () => {
  const body = launchConfigBody('chat', {
    singles: {
      chat: 'orchestration',
      scene_outline: 'structure',
      scene_critique: 'judgment',
      scene_rewrite: 'writing',
    },
    judgeConfigIds: [],
    probeConfigIds: [],
    comment: '',
    baseCommit: '',
  })
  expect(body.config_id).toBe('orchestration')
  expect(body.outline_config_id).toBeNull()
  expect(body.critique_config_id).toBeNull()
  expect(body.rewrite_config_id).toBeNull()
})

test('a narrative launch uses the narrative select as the writer config and does not name scene configs', () => {
  const body = launchConfigBody('narrative', {
    singles: {
      narrative: 'orchestration',
      scene_draft: 'writing',
      scene_outline: 'structure',
      scene_critique: 'judgment',
      scene_rewrite: 'writing',
    },
    judgeConfigIds: [],
    probeConfigIds: ['structure'],
    comment: '',
    baseCommit: '',
  })
  expect(body.config_id).toBe('orchestration')
  expect(body.probe_config_ids).toEqual(['structure'])
  expect(body.outline_config_id).toBeNull()
  expect(body.critique_config_id).toBeNull()
  expect(body.rewrite_config_id).toBeNull()
})

test('a batch names scene configs only when every fixture is a scene fixture', () => {
  expect(batchLaunchWorkflow(['scene', 'scene'])).toBe('scene')
  expect(batchLaunchWorkflow(['scene', 'chat'])).toBe('chat')
  expect(batchLaunchWorkflow(['narrative'])).toBe('chat')
  expect(batchLaunchWorkflow([])).toBe('chat')
})

test('an empty select description names the default role', () => {
  expect(emptyUsesDefault('writing')).toBe('Empty uses the default, writing.')
  expect(emptyUsesDefault('')).toBe('Empty uses the default.')
  expect(emptyUsesDefault(null)).toBe('Empty uses the default.')
})
