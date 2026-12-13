import { expect, test } from 'vitest'

import { applySceneEvent, emptyFollow, sceneOutcomeLines } from './sceneProgress'

test('a critique past four and a skipped rewrite are named after the run', () => {
  let follow = emptyFollow()
  follow = applySceneEvent(follow, 'step', { name: 'critique', status: 'finished', dropped: 2 })
  follow = applySceneEvent(follow, 'step', {
    name: 'apply',
    status: 'finished',
    rewritten: 1,
    skipped: 2,
  })
  follow = applySceneEvent(follow, 'done', {})
  expect(sceneOutcomeLines(follow)).toEqual(['Rewrote 1. Skipped 2.', 'Set aside 2.'])
})

test('a finished scene that skipped nothing adds no rewrite line', () => {
  let follow = emptyFollow()
  follow = applySceneEvent(follow, 'step', {
    name: 'apply',
    status: 'finished',
    rewritten: 4,
    skipped: 0,
  })
  follow = applySceneEvent(follow, 'done', {})
  expect(sceneOutcomeLines(follow)).toEqual([])
})

test('an error keeps the message and a stop says it stopped', () => {
  const failed = applySceneEvent(emptyFollow(), 'error', {
    message: 'The reply was cut off by the length limit.',
  })
  expect(sceneOutcomeLines(failed)).toEqual(['The reply was cut off by the length limit.'])
  const stopped = applySceneEvent(emptyFollow(), 'cancelled', { ended_by: 'stop' })
  expect(sceneOutcomeLines(stopped)).toEqual(['Stopped.'])
})
