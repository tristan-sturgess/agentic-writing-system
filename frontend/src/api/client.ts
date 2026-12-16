// The frontend's calls to the Python API. The payload types come from
// `schema.d.ts`, which is generated from the service's OpenAPI document
// (`npm run api-types`), so nothing here restates the contract by hand.

import type { components } from './schema'

type Schemas = components['schemas']

export type StorySummary = Schemas['StorySummary']
export type Story = Schemas['StoryView']
export type Entity = Schemas['EntityView']
export type Property = Schemas['PropertyView']
export type Assertion = Schemas['AssertionView']
/** Named `StoryEvent` because `Event` is the browser's own type. */
export type StoryEvent = Schemas['EventView']
export type NarrativeUnit = Schemas['NarrativeUnitView']
export type Arc = Schemas['ArcView']
export type Span =
  | Schemas['AtSpan']
  | Schemas['RangeSpan']
  | Schemas['AfterSpan']
  | Schemas['BeforeSpan']
export type TimePoint = Schemas['TimestampPoint'] | Schemas['EventPoint']

/** The first sentence of a schema error, without the validator's prefix. */
function schemaMessage(detail: unknown): string | null {
  if (!Array.isArray(detail) || detail.length === 0) return null
  const first: unknown = detail[0]
  if (typeof first !== 'object' || first === null || !('msg' in first)) return null
  if (typeof first.msg !== 'string' || first.msg === '') return null
  const prefix = 'Value error, '
  return first.msg.startsWith(prefix) ? first.msg.slice(prefix.length) : first.msg
}

/** The API answered, with a status that is not a success. */
export class ApiError extends Error {
  readonly status: number

  constructor(status: number, message: string) {
    super(message)
    this.name = 'ApiError'
    this.status = status
  }
}

const NO_ANSWER = 'The service did not answer. Check that it is running.'

/** One sentence for the screen about a call that failed. */
export function describeFailure(error: Error): string {
  if (error instanceof ApiError) {
    return error.message
  }
  // `fetch` rejects when no response came back at all.
  return NO_ANSWER
}

async function get<T>(path: string): Promise<T> {
  const response = await fetch(`/api${path}`, {
    headers: { Accept: 'application/json' },
  })
  if (!response.ok) {
    throw new ApiError(response.status, await errorMessage(response))
  }
  return (await response.json()) as T
}

/**
 * The API's `404` and `503` bodies are `{ "detail": "one sentence" }`.
 * A `400` is `{ "detail": [{ "msg": "..." }] }`, and the first message is the reason.
 */
async function errorMessage(response: Response): Promise<string> {
  try {
    const body: unknown = await response.json()
    if (typeof body === 'object' && body !== null && 'detail' in body) {
      if (typeof body.detail === 'string') return body.detail
      const message = schemaMessage(body.detail)
      if (message) return message
    }
  } catch {
    // Not JSON, so not the API's own body.
  }
  // The dev server's proxy answers for a service that is down or too slow.
  if (response.status === 502 || response.status === 504) {
    return NO_ANSWER
  }
  return `The service answered ${response.status}.`
}

export function listStories(): Promise<StorySummary[]> {
  return get('/stories')
}

/** A new empty story. The store assigns the id, and the framing starts blank. */
export async function createStory(): Promise<Story> {
  const response = await fetch('/api/stories', {
    method: 'POST',
    headers: { Accept: 'application/json' },
  })
  if (response.status === 201) {
    return (await response.json()) as Story
  }
  throw new ApiError(response.status, await errorMessage(response))
}

/**
 * Removes the story, its records, its history, and its conversations.
 * A story with a running turn is `409`, and the message names that.
 */
export async function deleteStory(storyId: string): Promise<void> {
  const response = await fetch(`/api/stories/${encodeURIComponent(storyId)}`, {
    method: 'DELETE',
    headers: { Accept: 'application/json' },
  })
  if (response.status === 204) return
  throw new ApiError(response.status, await errorMessage(response))
}

export function getStory(storyId: string): Promise<Story> {
  return get(`/stories/${encodeURIComponent(storyId)}`)
}

export type EventTimes = Schemas['EventTimes']
export type EventTime = Schemas['EventTime']
export type EventTimePoint = Schemas['EventTimePoint']

/** What the service resolved for each Event's spans. The timeline draws this. */
export function getEventTimes(storyId: string): Promise<EventTimes> {
  return get(`/stories/${encodeURIComponent(storyId)}/event-times`)
}

export type StatementTimes = Schemas['StatementTimes']
export type StatementTime = Schemas['StatementTime']
export type InForce = Schemas['InForce']
export type InForceStatement = Schemas['InForceStatement']
export type UnresolvedComparison = Schemas['UnresolvedComparison']

/** What the service resolved for each Property and Assertion span. */
export function getStatementTimes(storyId: string): Promise<StatementTimes> {
  return get(`/stories/${encodeURIComponent(storyId)}/statement-times`)
}

/** A query point for the in-force read: a timestamp, or one end of an Event. */
export type InForceRequest =
  | { timestamp: string }
  | { eventId: string; edge: 'start' | 'end' }

/** The statements in force at one story time. A caller that names a time uses this. */
export function getInForce(storyId: string, query: InForceRequest): Promise<InForce> {
  const params = new URLSearchParams()
  if ('timestamp' in query) {
    params.set('timestamp', query.timestamp)
  } else {
    params.set('event_id', query.eventId)
    params.set('edge', query.edge)
  }
  return get(`/stories/${encodeURIComponent(storyId)}/in-force?${params.toString()}`)
}

export type InForceStretches = Schemas['InForceStretches']
export type InForceStretch = Schemas['InForceStretch']

/** The stretches in which one Entity's in-force set stays the same. */
export function getInForceStretches(storyId: string, entityId: string): Promise<InForceStretches> {
  const params = new URLSearchParams({ entity_id: entityId })
  return get(`/stories/${encodeURIComponent(storyId)}/in-force-stretches?${params.toString()}`)
}

export type CommitView = Schemas['CommitView']
export type ChangeView = Schemas['ChangeView']

/** The story's commits, newest first. */
export function getHistory(storyId: string): Promise<CommitView[]> {
  return get(`/stories/${encodeURIComponent(storyId)}/history`)
}

export type StoryDocument = Schemas['StoryDocument']

/** The story as an export document: no story id, no revisions, no times. */
export function getExport(storyId: string): Promise<StoryDocument> {
  return get(`/stories/${encodeURIComponent(storyId)}/export`)
}

export type Write = Schemas['Write']
export type UpdateWrite = Schemas['UpdateWrite']
export type Committed = Schemas['Committed']
export type Refusal = Schemas['Refusal']
export type Problem = Schemas['Problem']
export type ConflictResponse = Schemas['ConflictResponse']
export type ConflictRowView = Schemas['ConflictRowView']

/** What a save can come back as. Anything else is thrown, as `get` throws. */
export type CommitOutcome =
  | { status: 'committed'; result: Committed }
  | { status: 'refused'; refusal: Refusal }
  | { status: 'conflict'; conflict: ConflictResponse }
  | { status: 'busy'; message: string }

/**
 * One commit. The four outcomes the screen holds an edit through are tagged.
 * A story that is gone, or a body the schema rejects, is thrown.
 */
export async function postCommit(storyId: string, writes: readonly Write[]): Promise<CommitOutcome> {
  const response = await fetch(`/api/stories/${encodeURIComponent(storyId)}/commits`, {
    method: 'POST',
    headers: { Accept: 'application/json', 'Content-Type': 'application/json' },
    body: JSON.stringify({ writes }),
  })
  if (response.status === 200) {
    return { status: 'committed', result: (await response.json()) as Committed }
  }
  if (response.status === 422) {
    return { status: 'refused', refusal: (await response.json()) as Refusal }
  }
  if (response.status === 409) {
    return { status: 'conflict', conflict: (await response.json()) as ConflictResponse }
  }
  if (response.status === 503) {
    return { status: 'busy', message: await errorMessage(response) }
  }
  throw new ApiError(response.status, await errorMessage(response))
}

export type RevertRequest = Schemas['RevertRequest']
export type TurnTarget = Schemas['TurnTarget']

/**
 * Undo the named commits or one turn. The same four outcomes as a save. A
 * story that is gone, or a body the schema rejects, is thrown.
 */
export async function postRevert(storyId: string, body: RevertRequest): Promise<CommitOutcome> {
  const response = await fetch(`/api/stories/${encodeURIComponent(storyId)}/revert`, {
    method: 'POST',
    headers: { Accept: 'application/json', 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  })
  if (response.status === 200) {
    return { status: 'committed', result: (await response.json()) as Committed }
  }
  if (response.status === 422) {
    return { status: 'refused', refusal: (await response.json()) as Refusal }
  }
  if (response.status === 409) {
    return { status: 'conflict', conflict: (await response.json()) as ConflictResponse }
  }
  if (response.status === 503) {
    return { status: 'busy', message: await errorMessage(response) }
  }
  throw new ApiError(response.status, await errorMessage(response))
}

export type KeyState = Schemas['KeyState']
export type ConfigView = Schemas['ConfigView']
export type ConfigInput = Schemas['ConfigInput']
export type NodeView = Schemas['NodeView']
export type ModelCatalogView = Schemas['ModelCatalogView']
export type CatalogModelView = Schemas['CatalogModelView']
export type SchemaError = Schemas['SchemaError']

async function putJson<T>(path: string, body: unknown): Promise<T> {
  const response = await fetch(`/api${path}`, {
    method: 'PUT',
    headers: { Accept: 'application/json', 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  })
  if (!response.ok) {
    throw new ApiError(response.status, await errorMessage(response))
  }
  return (await response.json()) as T
}

async function deleteJson<T>(path: string): Promise<T> {
  const response = await fetch(`/api${path}`, {
    method: 'DELETE',
    headers: { Accept: 'application/json' },
  })
  if (!response.ok) {
    throw new ApiError(response.status, await errorMessage(response))
  }
  return (await response.json()) as T
}

/** DELETE that succeeds with an empty body, such as removing a set. */
async function deleteEmpty(path: string): Promise<void> {
  const response = await fetch(`/api${path}`, {
    method: 'DELETE',
    headers: { Accept: 'application/json' },
  })
  if (response.ok) return
  throw new ApiError(response.status, await errorMessage(response))
}

export function getKeyState(): Promise<KeyState> {
  return get('/key')
}

export function putKey(key: string): Promise<KeyState> {
  return putJson('/key', { key })
}

export function deleteKey(): Promise<KeyState> {
  return deleteJson('/key')
}

export async function listConfigs(): Promise<ConfigView[]> {
  const body = await get<Schemas['ConfigList']>('/configs')
  return body.configs
}

export async function saveConfig(configId: string, body: ConfigInput): Promise<ConfigView> {
  return putJson(`/configs/${encodeURIComponent(configId)}`, body)
}

/**
 * A save the schema rejects. The caller puts each message on the field its
 * `loc` names.
 */
export async function saveConfigChecked(
  configId: string,
  body: ConfigInput,
): Promise<{ status: 'ok'; config: ConfigView } | { status: 'schema'; detail: SchemaError[] }> {
  const response = await fetch(`/api/configs/${encodeURIComponent(configId)}`, {
    method: 'PUT',
    headers: { Accept: 'application/json', 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  })
  if (response.status === 200) {
    return { status: 'ok', config: (await response.json()) as ConfigView }
  }
  if (response.status === 400) {
    try {
      const payload: unknown = await response.json()
      if (
        typeof payload === 'object' &&
        payload !== null &&
        'detail' in payload &&
        Array.isArray((payload as { detail: unknown }).detail)
      ) {
        return { status: 'schema', detail: (payload as { detail: SchemaError[] }).detail }
      }
    } catch {
      // Fall through to the generic error.
    }
  }
  throw new ApiError(response.status, await errorMessage(response))
}

export async function deleteConfig(configId: string): Promise<void> {
  const response = await fetch(`/api/configs/${encodeURIComponent(configId)}`, {
    method: 'DELETE',
    headers: { Accept: 'application/json' },
  })
  if (response.status === 204) return
  if (!response.ok) {
    throw new ApiError(response.status, await errorMessage(response))
  }
}

export async function listNodes(): Promise<NodeView[]> {
  const body = await get<Schemas['NodeList']>('/configs/nodes')
  return body.nodes
}

export async function selectNode(nodeId: string, configId: string): Promise<NodeView> {
  return putJson(`/configs/nodes/${encodeURIComponent(nodeId)}`, { config_id: configId })
}

export function getModels(refresh = false): Promise<ModelCatalogView> {
  const suffix = refresh ? '?refresh=true' : ''
  return get(`/models${suffix}`)
}

export type ConversationList = Schemas['ConversationList']
export type ConversationItem = Schemas['ConversationItem']
export type ConversationDetail = Schemas['ConversationDetail']
export type ConversationCreated = Schemas['ConversationCreated']
export type TranscriptItem = Schemas['TranscriptItem']
export type StartTurn = Schemas['StartTurn']
export type TurnStarted = Schemas['TurnStarted']
export type TurnView = Schemas['TurnView']
export type RunningTurn = Schemas['RunningTurn']

/** The chat view's two agents. A conversation belongs to one of them. */
export type AgentWorkflow = 'chat' | 'narrative'

export function listConversations(
  storyId: string,
  workflow?: AgentWorkflow,
): Promise<ConversationList> {
  const query = workflow ? `?workflow=${workflow}` : ''
  return get(`/stories/${encodeURIComponent(storyId)}/conversations${query}`)
}

export async function createConversation(
  storyId: string,
  workflow: AgentWorkflow = 'chat',
): Promise<ConversationCreated> {
  const response = await fetch(`/api/stories/${encodeURIComponent(storyId)}/conversations`, {
    method: 'POST',
    headers: { Accept: 'application/json', 'Content-Type': 'application/json' },
    body: JSON.stringify({ workflow }),
  })
  if (response.status === 201) {
    return (await response.json()) as ConversationCreated
  }
  throw new ApiError(response.status, await errorMessage(response))
}

export function getConversation(conversationId: string): Promise<ConversationDetail> {
  return get(`/conversations/${encodeURIComponent(conversationId)}`)
}

export type StartTurnOutcome =
  | { status: 'started'; turnId: string }
  | { status: 'running'; running: RunningTurn }
  | { status: 'no_key'; message: string }

export async function startTurn(conversationId: string, body: StartTurn): Promise<StartTurnOutcome> {
  const response = await fetch(`/api/conversations/${encodeURIComponent(conversationId)}/turns`, {
    method: 'POST',
    headers: { Accept: 'application/json', 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  })
  if (response.status === 201) {
    const started = (await response.json()) as TurnStarted
    return { status: 'started', turnId: started.turn_id }
  }
  if (response.status === 409) {
    return { status: 'running', running: (await response.json()) as RunningTurn }
  }
  if (response.status === 422) {
    return { status: 'no_key', message: await errorMessage(response) }
  }
  throw new ApiError(response.status, await errorMessage(response))
}

export type StoryTurn = Schemas['StoryTurn']
export type StoryTurnList = Schemas['StoryTurnList']

export function listStoryTurns(
  storyId: string,
  workflow?: 'chat' | 'narrative' | 'scene',
): Promise<StoryTurnList> {
  const query = workflow ? `?workflow=${workflow}` : ''
  return get(`/stories/${encodeURIComponent(storyId)}/turns${query}`)
}

export type StartSceneOutcome =
  | { status: 'started'; turnId: string }
  | { status: 'running'; running: RunningTurn }
  | { status: 'refused'; message: string }

export async function startScene(
  storyId: string,
  unitId: string,
  replace: boolean,
): Promise<StartSceneOutcome> {
  const response = await fetch(
    `/api/stories/${encodeURIComponent(storyId)}/units/${encodeURIComponent(unitId)}/prose`,
    {
      method: 'POST',
      headers: { Accept: 'application/json', 'Content-Type': 'application/json' },
      body: JSON.stringify({ replace }),
    },
  )
  if (response.status === 201) {
    const started = (await response.json()) as TurnStarted
    return { status: 'started', turnId: started.turn_id }
  }
  if (response.status === 409) {
    const body: unknown = await response.json()
    if (isRunningTurn(body)) return { status: 'running', running: body }
    return { status: 'refused', message: detailText(body) }
  }
  if (response.status === 422) {
    return { status: 'refused', message: await errorMessage(response) }
  }
  throw new ApiError(response.status, await errorMessage(response))
}

function isRunningTurn(body: unknown): body is RunningTurn {
  return (
    typeof body === 'object' &&
    body !== null &&
    'turn_id' in body &&
    typeof body.turn_id === 'string' &&
    'detail' in body &&
    typeof body.detail === 'string'
  )
}

function detailText(body: unknown): string {
  if (typeof body === 'object' && body !== null && 'detail' in body && typeof body.detail === 'string') {
    return body.detail
  }
  return 'The scene run was not started.'
}

export function getTurn(turnId: string): Promise<TurnView> {
  return get(`/turns/${encodeURIComponent(turnId)}`)
}

export async function stopTurnRequest(turnId: string): Promise<TurnView> {
  const response = await fetch(`/api/turns/${encodeURIComponent(turnId)}/stop`, {
    method: 'POST',
    headers: { Accept: 'application/json' },
  })
  if (response.status === 202) {
    return (await response.json()) as TurnView
  }
  throw new ApiError(response.status, await errorMessage(response))
}

export type CallPage = Schemas['CallPage']
export type CallSummary = Schemas['CallSummary']
export type ModelCallSummary = Schemas['ModelCallSummary']
export type ToolCallSummary = Schemas['ToolCallSummary']
export type CallRecordView = Schemas['CallRecordView']
export type ModelCallView = Schemas['ModelCallView']
export type ToolCallView = Schemas['ToolCallView']
export type Tokens = Schemas['Tokens']
export type PromptMessageView = Schemas['PromptMessageView']
export type LoggedToolCallView = Schemas['LoggedToolCallView']
export type CallsDeleted = Schemas['CallsDeleted']

export type ListCallsQuery = {
  run_id?: string
  thread_id?: string
  workflow_run_id?: string
  story_id?: string
  workflow?: string
  node_id?: string
  config_id?: string
  kind?: 'model_call' | 'tool_call'
  parent_call_id?: string
  limit?: number
  before?: string
}

function callsQueryString(query: ListCallsQuery): string {
  const params = new URLSearchParams()
  for (const [key, value] of Object.entries(query)) {
    if (value == null || value === '') continue
    params.set(key, String(value))
  }
  const text = params.toString()
  return text ? `?${text}` : ''
}

/** Newest-first page of call summaries. */
export function listCalls(query: ListCallsQuery = {}): Promise<CallPage> {
  return get(`/calls${callsQueryString(query)}`)
}

/** One call record, whole. */
export function getCall(callId: string): Promise<CallRecordView> {
  return get(`/calls/${encodeURIComponent(callId)}`)
}

/** Remove uncited call records for the acting user. */
export function deleteCalls(): Promise<CallsDeleted> {
  return deleteJson('/calls')
}

export type Fixture = Schemas['Fixture']
export type Expectation = Schemas['Expectation']
export type ProbeQuestion = Schemas['ProbeQuestion']
export type Comparison = Schemas['Comparison']
export type ComparedRun = Schemas['ComparedRun']
export type RunView = Schemas['RunView']
export type LaunchRun = Schemas['LaunchRun']

export function listFixtures(): Promise<Fixture[]> {
  return get<Schemas['FixtureList']>('/fixtures').then((body) => body.fixtures)
}

export function getComparison(fixtureId: string, version: number): Promise<Comparison> {
  return get(
    `/fixtures/${encodeURIComponent(fixtureId)}/versions/${version}/comparison`,
  )
}

export function launchRun(body: LaunchRun): Promise<RunView> {
  return postJson('/runs', body)
}

export function stopRun(evalId: string): Promise<RunView> {
  return postJson(`/runs/${encodeURIComponent(evalId)}/stop`, {})
}

export type FixtureSet = Schemas['FixtureSet']
export type BatchView = Schemas['BatchView']
export type HistorySeries = Schemas['HistorySeries']
export type HistoryPoint = Schemas['HistoryPoint']
export type BaseCommit = Schemas['BaseCommit']
export type CreateSet = Schemas['CreateSet']
export type RenameSet = Schemas['RenameSet']
export type LaunchBatch = Schemas['LaunchBatch']

export function listSets(): Promise<FixtureSet[]> {
  return get<Schemas['FixtureSetList']>('/sets').then((body) => body.sets)
}

export function createSet(body: CreateSet): Promise<FixtureSet> {
  return postJson('/sets', body)
}

export function renameSet(setId: string, body: RenameSet): Promise<FixtureSet> {
  return putJson(`/sets/${encodeURIComponent(setId)}`, body)
}

export function deleteSet(setId: string): Promise<void> {
  return deleteEmpty(`/sets/${encodeURIComponent(setId)}`)
}

export function addSetMember(setId: string, fixtureId: string): Promise<FixtureSet> {
  return postJson(`/sets/${encodeURIComponent(setId)}/fixtures`, { fixture_id: fixtureId })
}

export function removeSetMember(setId: string, fixtureId: string): Promise<FixtureSet> {
  return deleteJson(
    `/sets/${encodeURIComponent(setId)}/fixtures/${encodeURIComponent(fixtureId)}`,
  )
}

export function launchBatch(body: LaunchBatch): Promise<BatchView> {
  return postJson('/runs/batch', body)
}

/** The running batch, or null when none is running. */
export function getRunningBatch(): Promise<BatchView | null> {
  return get('/runs/batch')
}

export function listRuns(fixtureId?: string): Promise<RunView[]> {
  const params = new URLSearchParams()
  if (fixtureId) params.set('fixture_id', fixtureId)
  const text = params.toString()
  return get<Schemas['RunList']>(`/runs${text ? `?${text}` : ''}`).then((body) => body.runs)
}

export function getRunHistory(fixtureId: string | null): Promise<HistorySeries> {
  const params = new URLSearchParams()
  if (fixtureId) params.set('fixture_id', fixtureId)
  const text = params.toString()
  return get(`/runs/history${text ? `?${text}` : ''}`)
}

export function getBaseCommit(): Promise<BaseCommit> {
  return get('/evaluations/base-commit')
}

/** Download the run export. The file has no bible copies. */
export async function downloadRunExport(evalId: string): Promise<void> {
  const response = await fetch(`/api/runs/${encodeURIComponent(evalId)}/export`, {
    headers: { Accept: 'application/json' },
  })
  if (!response.ok) {
    throw new ApiError(response.status, await errorMessage(response))
  }
  const blob = await response.blob()
  const filename =
    filenameFromDisposition(response.headers.get('Content-Disposition')) ??
    `eval-${evalId}.json`
  const url = URL.createObjectURL(blob)
  const link = document.createElement('a')
  link.href = url
  link.download = filename
  document.body.appendChild(link)
  link.click()
  link.remove()
  window.setTimeout(() => URL.revokeObjectURL(url), 0)
}

function filenameFromDisposition(header: string | null): string | null {
  if (header == null) return null
  const match = /filename="([^"]+)"/.exec(header)
  return match?.[1] ?? null
}

async function postJson<T>(path: string, body: unknown): Promise<T> {
  const response = await fetch(`/api${path}`, {
    method: 'POST',
    headers: { Accept: 'application/json', 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  })
  if (response.ok) {
    return (await response.json()) as T
  }
  throw new ApiError(response.status, await errorMessage(response))
}
