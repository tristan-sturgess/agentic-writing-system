import { Alert, Drawer, Loader, Stack, Text } from '@mantine/core'
import { useCallback } from 'react'

import { ApiError, describeFailure, getCall } from '../api/client'
import { useLoad } from '../useLoad'
import type { CallFilters } from './calls'
import { CallRecordDetail } from './CallRecordDetail'

export function CallRecordDrawer({
  callId,
  filters,
  onClose,
}: {
  callId: string
  filters: CallFilters
  onClose: () => void
}) {
  const loadRecord = useCallback(async () => {
    try {
      return await getCall(callId)
    } catch (error) {
      if (error instanceof ApiError && error.status === 404) {
        throw new ApiError(404, 'That call is not in the log.')
      }
      throw error
    }
  }, [callId])

  const recordLoad = useLoad(loadRecord)

  return (
    <Drawer opened position="right" size="lg" title="Call record" onClose={onClose} keepMounted>
      {recordLoad.status === 'loading' ? (
        <Stack gap="xs">
          <Loader size="sm" />
          <Text size="sm">Loading call…</Text>
        </Stack>
      ) : recordLoad.status === 'failed' ? (
        <Alert color="red">{describeFailure(recordLoad.error)}</Alert>
      ) : recordLoad.data == null ? null : (
        <CallRecordDetail record={recordLoad.data} currentFilters={filters} />
      )}
    </Drawer>
  )
}
