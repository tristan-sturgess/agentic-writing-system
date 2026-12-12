import {
  Alert,
  Anchor,
  Button,
  Group,
  Loader,
  SegmentedControl,
  Stack,
  Table,
  Text,
  Title,
} from '@mantine/core'
import { useCallback, useMemo, useState } from 'react'
import { Link, useSearchParams } from 'react-router'

import { deleteCalls, describeFailure, listCalls, type CallSummary } from '../api/client'
import { useReloadableLoad } from '../useLoad'
import { CallRecordDrawer } from './CallRecordDrawer'
import {
  CALL_FILTER_PARAM_NAMES,
  type CallFilterKey,
  type CallFilters,
  callStatusLabel,
  filtersToSearchParams,
  formatDurationMs,
  formatLocalTime,
  formatTokensLine,
  isPresentList,
  isPresentString,
  kindSummaryLabel,
  parseCallFilters,
  selectedCallId,
  shortenId,
  toListCallsQuery,
} from './calls'

const KIND_OPTIONS = [
  { label: 'All', value: 'all' },
  { label: 'Model calls', value: 'model_call' },
  { label: 'Tool calls', value: 'tool_call' },
] as const

type FirstPage = {
  calls: CallSummary[]
  nextBefore: string | null
}

export function CallsPage() {
  const [searchParams, setSearchParams] = useSearchParams()
  const filters = useMemo(() => parseCallFilters(searchParams), [searchParams])
  const listQueryKey = useMemo(() => filtersToSearchParams(filters).toString(), [filters])
  const openCallId = selectedCallId(searchParams)

  const [olderRows, setOlderRows] = useState<CallSummary[]>([])
  const [olderLoading, setOlderLoading] = useState(false)
  const [olderError, setOlderError] = useState<string | null>(null)
  const [pageNextBefore, setPageNextBefore] = useState<string | null>(null)

  const loadFirstPage = useCallback(async (): Promise<FirstPage> => {
    const pageFilters = parseCallFilters(new URLSearchParams(listQueryKey))
    const page = await listCalls(toListCallsQuery(pageFilters))
    setOlderRows([])
    setPageNextBefore(page.next_before)
    return { calls: page.calls, nextBefore: page.next_before }
  }, [listQueryKey])

  const [listLoad, reloadList] = useReloadableLoad(loadFirstPage)

  const firstRows = listLoad.status === 'loaded' ? listLoad.data.calls : []
  const rows = [...firstRows, ...olderRows]
  const nextBefore =
    olderRows.length > 0 ? pageNextBefore : listLoad.status === 'loaded' ? listLoad.data.nextBefore : null
  const listLoading = listLoad.status === 'loading' && rows.length === 0
  const listError =
    listLoad.status === 'failed'
      ? describeFailure(listLoad.error)
      : olderError

  async function loadOlder() {
    if (nextBefore == null) return
    setOlderLoading(true)
    setOlderError(null)
    try {
      const page = await listCalls(toListCallsQuery(filters, { before: nextBefore }))
      setOlderRows((existing) => [...existing, ...page.calls])
      setPageNextBefore(page.next_before)
    } catch (error) {
      const reason = error instanceof Error ? error : new Error(String(error))
      setOlderError(describeFailure(reason))
    } finally {
      setOlderLoading(false)
    }
  }

  const kindValue =
    filters.kind === 'model_call' || filters.kind === 'tool_call' ? filters.kind : 'all'

  function setKind(next: string) {
    const nextFilters: CallFilters = { ...filters }
    if (next === 'all') delete nextFilters.kind
    else nextFilters.kind = next
    setSearchParams(filtersToSearchParams(nextFilters, { call: openCallId }))
  }

  function removeFilter(key: CallFilterKey) {
    const nextFilters: CallFilters = { ...filters }
    delete nextFilters[key]
    setSearchParams(filtersToSearchParams(nextFilters, { call: openCallId }))
  }

  function selectCall(callId: string) {
    setSearchParams(filtersToSearchParams(filters, { call: callId }))
  }

  function closeCall() {
    setSearchParams(filtersToSearchParams(filters, { call: null }))
  }

  const [clearConfirm, setClearConfirm] = useState(false)
  const [clearPending, setClearPending] = useState(false)
  const [clearMessage, setClearMessage] = useState<string | null>(null)
  const [clearError, setClearError] = useState<string | null>(null)

  async function confirmClearLog() {
    setClearPending(true)
    setClearError(null)
    try {
      const result = await deleteCalls()
      setClearMessage(
        result.deleted === 1
          ? 'Removed 1 call record.'
          : `Removed ${result.deleted} call records.`,
      )
      setClearConfirm(false)
      closeCall()
      await reloadList()
    } catch (error) {
      const reason = error instanceof Error ? error : new Error(String(error))
      setClearError(describeFailure(reason))
    } finally {
      setClearPending(false)
    }
  }

  return (
    <Stack gap="lg">
      <Group justify="space-between" align="flex-end" wrap="wrap">
        <Title order={2}>Calls</Title>
        <Group gap="sm">
          <Button variant="default" onClick={() => void reloadList()} disabled={listLoading}>
            Refresh
          </Button>
          {!clearConfirm ? (
            <Button variant="light" color="red" onClick={() => setClearConfirm(true)}>
              Clear log
            </Button>
          ) : (
            <Group gap="xs">
              <Text size="sm">
                Remove your call records? A call still in flight and a record an evaluation run cites
                are kept.
              </Text>
              <Button color="red" loading={clearPending} onClick={() => void confirmClearLog()}>
                Clear log
              </Button>
              <Button variant="default" disabled={clearPending} onClick={() => setClearConfirm(false)}>
                Cancel
              </Button>
            </Group>
          )}
        </Group>
      </Group>

      {clearMessage && (
        <Alert color="green" onClose={() => setClearMessage(null)} withCloseButton>
          {clearMessage}
        </Alert>
      )}
      {clearError && (
        <Alert color="red" onClose={() => setClearError(null)} withCloseButton>
          {clearError}
        </Alert>
      )}

      <Stack gap="sm">
        <SegmentedControl
          data={[...KIND_OPTIONS]}
          value={kindValue}
          onChange={setKind}
          size="xs"
        />
        {CALL_FILTER_PARAM_NAMES.some((key) => key !== 'kind' && filters[key] != null) && (
          <Group gap="xs">
            {CALL_FILTER_PARAM_NAMES.map((key) => {
              if (key === 'kind') return null
              const value = filters[key]
              if (value == null) return null
              return (
                <Button
                  key={key}
                  size="compact-sm"
                  variant="light"
                  rightSection={
                    <Text span size="xs" aria-hidden>
                      ×
                    </Text>
                  }
                  onClick={() => removeFilter(key)}
                >
                  {key}: {shortenId(value, 12, 6)}
                </Button>
              )
            })}
          </Group>
        )}
      </Stack>

      {listError && (
        <Alert
          color="red"
          onClose={olderError ? () => setOlderError(null) : undefined}
          withCloseButton={olderError != null}
        >
          {listError}
        </Alert>
      )}

      {listLoading ? (
        <Stack gap="xs">
          <Loader size="sm" />
          <Text size="sm">Loading calls…</Text>
        </Stack>
      ) : rows.length === 0 ? (
        <Text size="sm">There are no calls.</Text>
      ) : (
        <Table highlightOnHover>
          <Table.Thead>
            <Table.Tr>
              <Table.Th>Started</Table.Th>
              <Table.Th>Kind</Table.Th>
              <Table.Th>Model / tool</Table.Th>
              <Table.Th>Status</Table.Th>
              <Table.Th>Duration</Table.Th>
              <Table.Th>Tokens</Table.Th>
              <Table.Th>Run</Table.Th>
            </Table.Tr>
          </Table.Thead>
          <Table.Tbody>
            {rows.map((call) => (
              <CallRow
                key={call.call_id}
                call={call}
                selected={openCallId === call.call_id}
                onSelect={() => selectCall(call.call_id)}
              />
            ))}
          </Table.Tbody>
        </Table>
      )}

      {nextBefore != null && (
        <Button variant="default" loading={olderLoading} onClick={() => void loadOlder()}>
          Older
        </Button>
      )}

      {openCallId != null && (
        <CallRecordDrawer callId={openCallId} filters={filters} onClose={closeCall} />
      )}
    </Stack>
  )
}

function CallRow({
  call,
  selected,
  onSelect,
}: {
  call: CallSummary
  selected: boolean
  onSelect: () => void
}) {
  const name = call.kind === 'model_call' ? call.model : call.tool_name
  const duration = formatDurationMs(call.duration_ms) ?? '—'
  const tokens = call.kind === 'model_call' ? (formatTokensLine(call.tokens) ?? '—') : '—'
  const tools =
    call.kind === 'model_call' && isPresentList(call.requested_tools)
      ? call.requested_tools.join(', ')
      : null

  return (
    <Table.Tr
      onClick={onSelect}
      style={{ cursor: 'pointer', background: selected ? 'var(--mantine-color-gray-1)' : undefined }}
    >
      <Table.Td>{formatLocalTime(call.started_at)}</Table.Td>
      <Table.Td>{kindSummaryLabel(call.kind)}</Table.Td>
      <Table.Td>
        <Stack gap={2}>
          <Text size="sm">{name || '—'}</Text>
          {tools && (
            <Text size="xs" c="dimmed">
              Tools: {tools}
            </Text>
          )}
        </Stack>
      </Table.Td>
      <Table.Td>{callStatusLabel(call.status, call.interrupted)}</Table.Td>
      <Table.Td>{duration}</Table.Td>
      <Table.Td>{tokens}</Table.Td>
      <Table.Td onClick={(event) => event.stopPropagation()}>
        {isPresentString(call.run_id) ? (
          <Anchor
            component={Link}
            to={`/calls?${filtersToSearchParams({ run_id: call.run_id }).toString()}`}
            title={call.run_id}
            size="sm"
          >
            {shortenId(call.run_id)}
          </Anchor>
        ) : (
          '—'
        )}
      </Table.Td>
    </Table.Tr>
  )
}
