// One scene run for the story page. The stream is the chat turn's stream.
// A commit loads the story again. The draft's text is not a reply, so this
// hook never reads assistant text.

import { useCallback, useEffect, useMemo, useRef, useState } from 'react'

import {
  ApiError,
  describeFailure,
  getTurn,
  listStoryTurns,
  startScene,
  stopTurnRequest,
} from '../api/client'
import { createCoalescedRunner } from '../chat/reloadCoalesce'
import { sentByService, turnIsLive } from '../chat/transcript'
import {
  applySceneEvent,
  emptyFollow,
  type SceneFollow,
} from './sceneProgress'

const NO_KEY = 'No OpenRouter API key is set.'

export type ScenePhase = 'idle' | 'running' | 'stopping' | 'error' | 'done' | 'cancelled'

export type SceneRunView = {
  unitId: string | null
  turnId: string | null
  phase: ScenePhase
  follow: SceneFollow
  needsSettings: boolean
}

const IDLE: SceneRunView = {
  unitId: null,
  turnId: null,
  phase: 'idle',
  follow: emptyFollow(),
  needsSettings: false,
}

const STREAM_TYPES = ['step', 'commit', 'done', 'cancelled', 'error'] as const

function eventSourceUrl(turnId: string): string {
  return `/api/turns/${encodeURIComponent(turnId)}/events`
}

function parseEventData(raw: string): unknown {
  try {
    return JSON.parse(raw) as unknown
  } catch {
    return {}
  }
}

export function useSceneRun(storyId: string, reloadStory: () => Promise<void>) {
  const [view, setView] = useState<SceneRunView>(IDLE)
  const sourceRef = useRef<EventSource | null>(null)
  const turnRef = useRef<string | null>(null)
  const seenRef = useRef(0)
  const storyRef = useRef(storyId)
  const scheduleReload = useMemo(() => createCoalescedRunner(reloadStory), [reloadStory])

  const close = useCallback(() => {
    sourceRef.current?.close()
    sourceRef.current = null
  }, [])

  const follow = useCallback(
    (turnId: string, unitId: string) => {
      if (turnRef.current === turnId && sourceRef.current) return
      close()
      turnRef.current = turnId
      seenRef.current = 0
      setView({
        unitId,
        turnId,
        phase: 'running',
        follow: emptyFollow(),
        needsSettings: false,
      })
      const source = new EventSource(eventSourceUrl(turnId))
      sourceRef.current = source
      const take = (event: Event, type: string) => {
        if (!sentByService(event)) return
        if (turnRef.current !== turnId) return
        const sequence = Number(event.lastEventId)
        const terminal = type === 'done' || type === 'cancelled' || type === 'error'
        if (Number.isFinite(sequence) && sequence <= seenRef.current && !terminal) return
        if (Number.isFinite(sequence)) seenRef.current = Math.max(seenRef.current, sequence)
        if (type === 'commit') scheduleReload()
        const data = parseEventData(event.data)
        setView((prev) => {
          if (prev.turnId !== turnId) return prev
          const follow = applySceneEvent(prev.follow, type, data)
          let phase: ScenePhase = prev.phase === 'stopping' ? 'stopping' : 'running'
          if (follow.ended === 'error') phase = 'error'
          else if (follow.ended === 'done') phase = 'done'
          else if (follow.ended === 'cancelled') phase = 'cancelled'
          return { ...prev, follow, phase }
        })
        if (terminal && sourceRef.current === source) {
          source.close()
          sourceRef.current = null
        }
      }
      for (const type of STREAM_TYPES) {
        source.addEventListener(type, (event) => take(event, type))
      }
      source.onerror = () => {
        void (async () => {
          try {
            const row = await getTurn(turnId)
            if (turnIsLive(row.status, row.interrupted)) return
            if (sourceRef.current !== source) return
            source.close()
            sourceRef.current = null
            setView((prev) => {
              if (prev.turnId !== turnId || prev.phase === 'done' || prev.phase === 'cancelled') {
                return prev
              }
              if (row.status === 'error') {
                return {
                  ...prev,
                  phase: 'error',
                  follow: applySceneEvent(prev.follow, 'error', { message: row.error ?? '' }),
                }
              }
              if (row.status === 'cancelled') {
                return {
                  ...prev,
                  phase: 'cancelled',
                  follow: applySceneEvent(prev.follow, 'cancelled', {}),
                }
              }
              if (row.status === 'success') {
                return {
                  ...prev,
                  phase: 'done',
                  follow: { ...prev.follow, ended: 'done' },
                }
              }
              return prev
            })
          } catch {
            // The browser retries the stream.
          }
        })()
      }
    },
    [close, scheduleReload],
  )

  useEffect(() => {
    storyRef.current = storyId
    /* eslint-disable react-hooks/set-state-in-effect */
    close()
    turnRef.current = null
    seenRef.current = 0
    setView(IDLE)
    /* eslint-enable react-hooks/set-state-in-effect */
    if (!storyId) return
    let cancel = false
    void (async () => {
      try {
        const listed = await listStoryTurns(storyId, 'scene')
        if (cancel || storyRef.current !== storyId || turnRef.current) return
        const live = listed.turns.find((turn) => turnIsLive(turn.status, turn.interrupted))
        if (!live) return
        follow(live.turn_id, live.unit_id)
      } catch {
        // A story that failed to load is already reported on the page.
      }
    })()
    return () => {
      cancel = true
      close()
    }
  }, [close, follow, storyId])

  const start = useCallback(
    async (unitId: string, replace: boolean) => {
      try {
        const outcome = await startScene(storyId, unitId, replace)
        if (storyRef.current !== storyId) return
        if (outcome.status === 'started') {
          follow(outcome.turnId, unitId)
          return
        }
        if (outcome.status === 'running') {
          try {
            const row = await getTurn(outcome.running.turn_id)
            follow(row.turn_id, row.unit_id || unitId)
          } catch (reason) {
            setView({
              unitId,
              turnId: outcome.running.turn_id,
              phase: 'error',
              follow: applySceneEvent(emptyFollow(), 'error', {
                message: reason instanceof ApiError ? reason.message : describeFailure(reason),
              }),
              needsSettings: false,
            })
          }
          return
        }
        setView({
          unitId,
          turnId: null,
          phase: 'error',
          follow: applySceneEvent(emptyFollow(), 'error', { message: outcome.message }),
          needsSettings: outcome.message === NO_KEY,
        })
      } catch (reason) {
        const message = reason instanceof ApiError ? reason.message : describeFailure(reason)
        setView({
          unitId,
          turnId: null,
          phase: 'error',
          follow: applySceneEvent(emptyFollow(), 'error', { message }),
          needsSettings: false,
        })
      }
    },
    [follow, storyId],
  )

  const stop = useCallback(async () => {
    const turnId = turnRef.current
    if (!turnId) return
    setView((prev) => (prev.turnId === turnId ? { ...prev, phase: 'stopping' } : prev))
    try {
      await stopTurnRequest(turnId)
    } catch (reason) {
      const message = reason instanceof ApiError ? reason.message : describeFailure(reason)
      setView((prev) =>
        prev.turnId === turnId
          ? {
              ...prev,
              phase: 'error',
              follow: applySceneEvent(prev.follow, 'error', { message }),
            }
          : prev,
      )
    }
  }, [])

  const dismiss = useCallback(() => {
    setView((prev) =>
      prev.phase === 'running' || prev.phase === 'stopping' ? prev : IDLE,
    )
  }, [])

  return { view, start, stop, dismiss }
}
