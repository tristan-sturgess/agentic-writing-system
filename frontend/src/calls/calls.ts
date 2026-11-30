import type { components } from '../api/schema'

export type Tokens = components['schemas']['Tokens']

/** Query parameters the call list API accepts as filters. */
export const CALL_FILTER_PARAM_NAMES = [
  'run_id',
  'thread_id',
  'workflow_run_id',
  'story_id',
  'workflow',
  'node_id',
  'config_id',
  'kind',
  'parent_call_id',
] as const

export type CallFilterKey = (typeof CALL_FILTER_PARAM_NAMES)[number]

export type CallFilters = Partial<Record<CallFilterKey, string>>

type ListCallsFilterQuery = {
  run_id?: string
  thread_id?: string
  workflow_run_id?: string
  story_id?: string
  workflow?: string
  node_id?: string
  config_id?: string
  kind?: 'model_call' | 'tool_call'
  parent_call_id?: string
  before?: string
  limit?: number
}

/** Map URL filters to the typed query object the API client expects. */
export function toListCallsQuery(
  filters: CallFilters,
  extra?: { before?: string; limit?: number },
): ListCallsFilterQuery {
  const query: ListCallsFilterQuery = { ...extra }
  for (const key of CALL_FILTER_PARAM_NAMES) {
    const value = filters[key]
    if (value == null || value === '') continue
    if (key === 'kind') {
      if (value === 'model_call' || value === 'tool_call') query.kind = value
    } else {
      query[key] = value
    }
  }
  return query
}

const CALL_DETAIL_PARAM = 'call'

/** Status wording for the list and the record. */
export function callStatusLabel(
  status: 'running' | 'success' | 'error',
  interrupted: boolean,
): string {
  if (status === 'running') return interrupted ? 'interrupted' : 'running'
  return status
}

export function parseCallFilters(search: URLSearchParams): CallFilters {
  const filters: CallFilters = {}
  for (const key of CALL_FILTER_PARAM_NAMES) {
    const value = search.get(key)
    if (value != null && value !== '') filters[key] = value
  }
  return filters
}

export function selectedCallId(search: URLSearchParams): string | null {
  const id = search.get(CALL_DETAIL_PARAM)
  return id != null && id !== '' ? id : null
}

/**
 * Build search params from filters and an optional open record id. Unknown
 * params on the current URL are dropped.
 */
export function filtersToSearchParams(
  filters: CallFilters,
  options?: { call?: string | null },
): URLSearchParams {
  const params = new URLSearchParams()
  for (const key of CALL_FILTER_PARAM_NAMES) {
    const value = filters[key]
    if (value != null && value !== '') params.set(key, value)
  }
  const call = options?.call
  if (call != null && call !== '') params.set(CALL_DETAIL_PARAM, call)
  return params
}

export function isPresentString(value: string | null | undefined): boolean {
  return value != null && value !== ''
}

export function isPresentList<T>(value: readonly T[] | null | undefined): boolean {
  return value != null && value.length > 0
}

/** Shorten a long id for display; the full value stays in links and titles. */
export function shortenId(id: string, head = 8, tail = 4): string {
  if (id.length <= head + tail + 1) return id
  return `${id.slice(0, head)}…${id.slice(-tail)}`
}

/** Milliseconds to a short duration string. Null when there is no duration yet. */
export function formatDurationMs(ms: number | null | undefined): string | null {
  if (ms == null) return null
  if (ms < 1000) return `${ms} ms`
  const seconds = ms / 1000
  if (seconds < 60) return `${seconds.toFixed(seconds < 10 ? 1 : 0)} s`
  const minutes = Math.floor(seconds / 60)
  const rest = Math.round(seconds % 60)
  if (rest === 0) return `${minutes} min`
  return `${minutes} min ${rest} s`
}

/** One line for the list: input, output, total, plus reasoning and cached input when present. */
export function formatTokensLine(tokens: Tokens | null | undefined): string | null {
  if (tokens == null) return null
  const parts: string[] = []
  if (tokens.input != null) parts.push(`in ${tokens.input}`)
  if (tokens.output != null) parts.push(`out ${tokens.output}`)
  if (tokens.reasoning != null) parts.push(`reasoning ${tokens.reasoning}`)
  if (tokens.cached_input != null) parts.push(`cached in ${tokens.cached_input}`)
  if (tokens.total != null) parts.push(`total ${tokens.total}`)
  if (parts.length === 0) return null
  return parts.join(', ')
}

function isTextBlock(block: unknown): block is { type: 'text'; text: string } {
  return (
    typeof block === 'object' &&
    block !== null &&
    (block as { type?: unknown }).type === 'text' &&
    typeof (block as { text?: unknown }).text === 'string'
  )
}

/** Plain text for one prompt message's content: string, text blocks, or JSON. */
export function formatMessageContent(content: string | unknown[]): string {
  if (typeof content === 'string') return content
  if (!Array.isArray(content)) return JSON.stringify(content, null, 2)
  const parts: string[] = []
  for (const block of content) {
    if (isTextBlock(block)) parts.push(block.text)
    else parts.push(JSON.stringify(block, null, 2))
  }
  return parts.join('\n')
}

export function formatLocalTime(iso: string): string {
  const date = new Date(iso)
  if (Number.isNaN(date.getTime())) return iso
  return new Intl.DateTimeFormat(undefined, {
    dateStyle: 'medium',
    // Calls of one turn start seconds apart.
    timeStyle: 'medium',
  }).format(date)
}

export function kindSummaryLabel(kind: 'model_call' | 'tool_call'): string {
  return kind === 'model_call' ? 'Model call' : 'Tool call'
}

export function recordJsonValue(value: unknown): string {
  if (value === null || value === undefined) return ''
  if (typeof value === 'string') {
    if (value.trim() === '') return value
    try {
      return JSON.stringify(JSON.parse(value), null, 2)
    } catch {
      return value
    }
  }
  return JSON.stringify(value, null, 2)
}
