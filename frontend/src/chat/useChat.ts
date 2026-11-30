import { useCallback, useEffect, useMemo, useRef, useState } from 'react'

import {
  ApiError,
  createConversation,
  describeFailure,
  getConversation,
  getTurn,
  listConversations,
  startTurn,
  stopTurnRequest,
  type ConversationDetail,
} from '../api/client'
import { createCoalescedRunner } from './reloadCoalesce'
import {
  applyStreamEvent,
  buildTranscript,
  sentByService,
  cutTranscriptAfterLastUser,
  shouldApplyStreamEvent,
  turnEndFromEvent,
  turnEndFromRow,
  turnIsLive,
  type StreamEventType,
  type TranscriptLine,
  type TurnEnd,
} from './transcript'

const STREAM_TYPES: StreamEventType[] = [
  'started',
  'assistant_delta',
  'tool_call',
  'tool_result',
  'commit',
  'done',
  'cancelled',
  'error',
]

const TERMINAL_EVENTS = new Set<StreamEventType>(['done', 'cancelled', 'error'])

export type ChatLoad =
  | { status: 'loading' }
  | { status: 'failed'; error: Error }
  | {
      status: 'ready'
      conversationId: string | null
      lines: TranscriptLine[]
      turnRunning: boolean
      stopping: boolean
      turnEnd: TurnEnd | null
    }

export type ChatAlert = {
  title: string
  reason: string
  needsSettings?: boolean
}

export type SendResult =
  | { status: 'sent' }
  | { status: 'refused'; reason: string; needsSettings?: boolean }

export type ChatActions = {
  send: (message: string, recordId: string | null) => Promise<SendResult>
  stop: () => Promise<void>
  startNewConversation: () => Promise<void>
}

export type ChatState = {
  load: ChatLoad
  alert: ChatAlert | null
  clearAlert: () => void
  actions: ChatActions
}

function parseEventData(raw: string): unknown {
  try {
    return JSON.parse(raw) as unknown
  } catch {
    return {}
  }
}

function eventSourceUrl(turnId: string): string {
  return `/api/turns/${encodeURIComponent(turnId)}/events`
}

export function useChat(
  storyId: string,
  reloadStory: () => Promise<void>,
): ChatState {
  const [load, setLoad] = useState<ChatLoad>({ status: 'loading' })
  const [alert, setAlert] = useState<ChatAlert | null>(null)
  const eventSource = useRef<EventSource | null>(null)
  const highestSeq = useRef(0)
  const conversationIdRef = useRef<string | null>(null)
  const turnIdRef = useRef<string | null>(null)
  const handleTerminalRef = useRef<(end: TurnEnd) => Promise<void>>(async () => {})
  const scheduleStoryReload = useMemo(() => createCoalescedRunner(reloadStory), [reloadStory])

  const closeStream = useCallback(() => {
    eventSource.current?.close()
    eventSource.current = null
  }, [])

  const applyDetail = useCallback((detail: ConversationDetail, joinRunning: boolean) => {
    conversationIdRef.current = detail.conversation_id
    const running = turnIsLive(detail.turn_status, detail.interrupted)
    let lines = buildTranscript(detail.transcript, { forLiveTurn: joinRunning && running })
    if (joinRunning && running) {
      lines = cutTranscriptAfterLastUser(lines)
    }
    setLoad({
      status: 'ready',
      conversationId: detail.conversation_id,
      lines,
      turnRunning: running,
      stopping: false,
      turnEnd: null,
    })
    return { running, turnId: detail.turn_id }
  }, [])

  const loadConversation = useCallback(
    async (conversationId: string, joinRunning: boolean, turnEndOverride?: TurnEnd | null) => {
      const detail = await getConversation(conversationId)
      const { running, turnId } = applyDetail(detail, joinRunning)
      if (turnEndOverride !== undefined) {
        setLoad((current) =>
          current.status === 'ready'
            ? { ...current, turnEnd: turnEndOverride?.kind === 'success' ? null : turnEndOverride }
            : current,
        )
      } else if (turnId && detail.turn_status && detail.turn_status !== 'success' && !running) {
        const row = await getTurn(turnId)
        const end = turnEndFromRow(row.status, row.ended_by, row.error, row.interrupted)
        if (end) {
          setLoad((current) => (current.status === 'ready' ? { ...current, turnEnd: end } : current))
        }
      }
      if (running && joinRunning && turnId) turnIdRef.current = turnId
      return { detail, running, turnId }
    },
    [applyDetail],
  )

  const refreshConversation = useCallback(
    async (turnEndFromTerminal?: TurnEnd) => {
      const id = conversationIdRef.current
      if (!id) return
      const detail = await getConversation(id)
      conversationIdRef.current = detail.conversation_id
      const running = turnIsLive(detail.turn_status, detail.interrupted)
      setLoad((current) => ({
        status: 'ready',
        conversationId: detail.conversation_id,
        lines: buildTranscript(detail.transcript),
        turnRunning: running,
        stopping: false,
        turnEnd:
          turnEndFromTerminal !== undefined
            ? turnEndFromTerminal.kind === 'success'
              ? null
              : turnEndFromTerminal
            : current.status === 'ready'
              ? current.turnEnd
              : null,
      }))
      if (turnEndFromTerminal === undefined && detail.turn_id && detail.turn_status && !running && detail.turn_status !== 'success') {
        const row = await getTurn(detail.turn_id)
        const end = turnEndFromRow(row.status, row.ended_by, row.error, row.interrupted)
        if (end) {
          setLoad((current) => (current.status === 'ready' ? { ...current, turnEnd: end } : current))
        }
      }
    },
    [],
  )

  const handleTerminal = useCallback(
    async (end: TurnEnd) => {
      closeStream()
      turnIdRef.current = null
      try {
        await refreshConversation(end)
        await reloadStory()
        setLoad((current) =>
          current.status === 'ready'
            ? {
                ...current,
                turnRunning: false,
                stopping: false,
              }
            : current,
        )
      } catch (reason) {
        const error = reason instanceof Error ? reason : new Error(String(reason))
        setLoad((current) =>
          current.status === 'ready'
            ? {
                ...current,
                turnRunning: false,
                stopping: false,
                turnEnd: end.kind === 'success' ? null : end,
              }
            : current,
        )
        setAlert({
          title: 'The conversation could not be loaded',
          reason: describeFailure(error),
        })
      }
    },
    [closeStream, refreshConversation, reloadStory],
  )

  useEffect(() => {
    handleTerminalRef.current = handleTerminal
  }, [handleTerminal])

  const subscribeToTurn = useCallback(
    (turnId: string) => {
      closeStream()
      highestSeq.current = 0
      turnIdRef.current = turnId
      const es = new EventSource(eventSourceUrl(turnId))
      eventSource.current = es

      es.onerror = () => {
        void (async () => {
          const id = turnIdRef.current
          if (!id) return
          try {
            const row = await getTurn(id)
            if (turnIsLive(row.status, row.interrupted)) return
            const end = turnEndFromRow(row.status, row.ended_by, row.error, row.interrupted) ?? { kind: 'success' }
            await handleTerminalRef.current(end)
          } catch {
            // EventSource will retry.
          }
        })()
      }

      const onStreamEvent = (type: StreamEventType) => (event: Event) => {
        // A dropped connection is `onerror`'s: EventSource connects again and the service replays.
        if (!sentByService(event)) return
        const seq = Number.parseInt(event.lastEventId, 10)
        if (!Number.isFinite(seq) && !TERMINAL_EVENTS.has(type)) return
        const sequence = Number.isFinite(seq) ? seq : 1
        const data = parseEventData(event.data)
        if (!shouldApplyStreamEvent(sequence, highestSeq.current, type)) return
        if (!TERMINAL_EVENTS.has(type) && sequence > highestSeq.current) highestSeq.current = sequence

        if (type === 'commit') {
          scheduleStoryReload()
        }

        if (TERMINAL_EVENTS.has(type)) {
          void handleTerminalRef.current(turnEndFromEvent(type as 'done' | 'cancelled' | 'error', data))
          return
        }

        setLoad((current) => {
          if (current.status !== 'ready') return current
          return {
            ...current,
            lines: applyStreamEvent(current.lines, type, data),
            turnRunning: true,
          }
        })
      }

      for (const type of STREAM_TYPES) {
        es.addEventListener(type, onStreamEvent(type))
      }
    },
    [closeStream, scheduleStoryReload],
  )

  useEffect(() => {
    let current = true
    closeStream()
    // eslint-disable-next-line react-hooks/set-state-in-effect -- story id change must clear the prior transcript.
    setLoad({ status: 'loading' })
    conversationIdRef.current = null
    turnIdRef.current = null
    highestSeq.current = 0

    void (async () => {
      try {
        const list = await listConversations(storyId)
        if (!current) return
        if (list.conversations.length === 0) {
          conversationIdRef.current = null
          setLoad({
            status: 'ready',
            conversationId: null,
            lines: [],
            turnRunning: false,
            stopping: false,
            turnEnd: null,
          })
          return
        }
        const first = list.conversations[0]
        const { running, turnId } = await loadConversation(first.conversation_id, true)
        if (!current) return
        if (running && turnId) subscribeToTurn(turnId)
      } catch (reason) {
        if (!current) return
        const error = reason instanceof Error ? reason : new Error(String(reason))
        setLoad({ status: 'failed', error })
      }
    })()

    return () => {
      current = false
      closeStream()
    }
  }, [storyId, closeStream, loadConversation, subscribeToTurn])

  const ensureConversation = useCallback(async (): Promise<string> => {
    if (conversationIdRef.current) return conversationIdRef.current
    const created = await createConversation(storyId)
    conversationIdRef.current = created.conversation_id
    setLoad((current) =>
      current.status === 'ready' ? { ...current, conversationId: created.conversation_id } : current,
    )
    return created.conversation_id
  }, [storyId])

  const send = useCallback(
    async (message: string, recordId: string | null): Promise<SendResult> => {
      if (load.status !== 'ready' || load.turnRunning) return { status: 'sent' }
      const trimmed = message.trim()
      if (trimmed === '') return { status: 'refused', reason: 'Enter a message.' }
      try {
        const conversationId = await ensureConversation()

        setLoad((current) =>
          current.status === 'ready'
            ? {
                ...current,
                lines: [...current.lines, { kind: 'user', text: trimmed }],
                turnRunning: true,
                stopping: false,
                turnEnd: null,
              }
            : current,
        )

        const outcome = await startTurn(conversationId, {
          message: trimmed,
          record_id: recordId,
        })
        if (outcome.status === 'no_key') {
          setLoad((current) => {
            if (current.status !== 'ready') return current
            const next = [...current.lines]
            if (next[next.length - 1]?.kind === 'user') next.pop()
            return { ...current, lines: next, turnRunning: false }
          })
          return { status: 'refused', reason: outcome.message, needsSettings: true }
        }
        if (outcome.status === 'running') {
          setLoad((current) => {
            if (current.status !== 'ready') return current
            const next = [...current.lines]
            if (next[next.length - 1]?.kind === 'user') next.pop()
            return { ...current, lines: next, turnRunning: true }
          })
          await loadConversation(conversationId, true)
          subscribeToTurn(outcome.running.turn_id)
          return { status: 'refused', reason: outcome.running.detail }
        }
        subscribeToTurn(outcome.turnId)
        return { status: 'sent' }
      } catch (reason) {
        setLoad((current) => {
          if (current.status !== 'ready') return current
          const next = [...current.lines]
          if (next[next.length - 1]?.kind === 'user') next.pop()
          return { ...current, lines: next, turnRunning: false }
        })
        if (reason instanceof ApiError) return { status: 'refused', reason: reason.message }
        return {
          status: 'refused',
          reason: describeFailure(reason instanceof Error ? reason : new Error(String(reason))),
        }
      }
    },
    [ensureConversation, load, loadConversation, subscribeToTurn],
  )

  const stop = useCallback(async () => {
    const turnId = turnIdRef.current
    if (!turnId) return
    setLoad((current) =>
      current.status === 'ready' ? { ...current, stopping: true } : current,
    )
    try {
      await stopTurnRequest(turnId)
    } catch (reason) {
      const error = reason instanceof Error ? reason : new Error(String(reason))
      setLoad((current) =>
        current.status === 'ready' ? { ...current, stopping: false } : current,
      )
      setAlert({
        title: 'The turn could not be stopped',
        reason: describeFailure(error),
      })
    }
  }, [])

  const startNewConversation = useCallback(async () => {
    if (load.status !== 'ready' || load.turnRunning) return
    closeStream()
    try {
      const created = await createConversation(storyId)
      conversationIdRef.current = created.conversation_id
      turnIdRef.current = null
      setLoad({
        status: 'ready',
        conversationId: created.conversation_id,
        lines: [],
        turnRunning: false,
        stopping: false,
        turnEnd: null,
      })
    } catch (reason) {
      const error = reason instanceof Error ? reason : new Error(String(reason))
      setAlert({
        title: 'A new conversation could not be started',
        reason: describeFailure(error),
      })
    }
  }, [closeStream, load, storyId])

  const clearAlert = useCallback(() => setAlert(null), [])

  return {
    load,
    alert,
    clearAlert,
    actions: { send, stop, startNewConversation },
  }
}