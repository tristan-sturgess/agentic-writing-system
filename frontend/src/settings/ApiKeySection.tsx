import { Alert, Button, Group, PasswordInput, Stack, Text } from '@mantine/core'
import { useEffect, useState } from 'react'

import { ApiError, deleteKey, describeFailure, getKeyState, putKey } from '../api/client'

export function ApiKeySection() {
  const [keySet, setKeySet] = useState<boolean | null>(null)
  const [loadError, setLoadError] = useState<string | null>(null)
  const [draft, setDraft] = useState('')
  const [pending, setPending] = useState(false)
  const [actionError, setActionError] = useState<string | null>(null)
  const [fieldError, setFieldError] = useState<string | null>(null)
  const [confirmRemove, setConfirmRemove] = useState(false)

  useEffect(() => {
    let current = true
    getKeyState()
      .then((state) => {
        if (current) setKeySet(state.set)
      })
      .catch((error) => {
        if (current) {
          setKeySet(null)
          setLoadError(describeFailure(error instanceof Error ? error : new Error(String(error))))
        }
      })
    return () => {
      current = false
    }
  }, [])

  async function saveKey() {
    setPending(true)
    setActionError(null)
    setFieldError(null)
    try {
      const state = await putKey(draft)
      setKeySet(state.set)
      setDraft('')
    } catch (error) {
      if (error instanceof ApiError && error.status === 400) {
        setFieldError(error.message)
      } else {
        setActionError(describeFailure(error instanceof Error ? error : new Error(String(error))))
      }
    } finally {
      setPending(false)
    }
  }

  async function removeKey() {
    setPending(true)
    setActionError(null)
    try {
      const state = await deleteKey()
      setKeySet(state.set)
      setConfirmRemove(false)
    } catch (error) {
      setActionError(describeFailure(error instanceof Error ? error : new Error(String(error))))
    } finally {
      setPending(false)
    }
  }

  return (
    <Stack gap="sm">
      <Text fw={600} size="lg">
        API key
      </Text>
      {keySet === null && loadError === null && <Text size="sm">Loading whether a key is set…</Text>}
      {loadError && (
        <Alert color="red" title="The key could not be loaded">
          {loadError}
        </Alert>
      )}
      {keySet !== null && (
        <Text size="sm">{keySet ? 'An OpenRouter API key is set.' : 'No API key is set.'}</Text>
      )}
      <PasswordInput
        label="OpenRouter API key"
        value={draft}
        onChange={(event) => setDraft(event.currentTarget.value)}
        error={fieldError}
        autoComplete="off"
      />
      <Group gap="xs">
        <Button type="button" loading={pending} disabled={draft.trim() === ''} onClick={() => void saveKey()}>
          Save key
        </Button>
        {keySet && !confirmRemove && (
          <Button type="button" variant="default" color="red" disabled={pending} onClick={() => setConfirmRemove(true)}>
            Remove
          </Button>
        )}
      </Group>
      {confirmRemove && (
        <Stack gap="xs">
          <Text size="sm">Remove the stored API key?</Text>
          <Group gap="xs">
            <Button type="button" color="red" loading={pending} onClick={() => void removeKey()}>
              Remove
            </Button>
            <Button
              type="button"
              variant="default"
              disabled={pending}
              onClick={() => setConfirmRemove(false)}
            >
              Cancel
            </Button>
          </Group>
        </Stack>
      )}
      {actionError && (
        <Alert color="red" title="The key could not be changed">
          {actionError}
        </Alert>
      )}
    </Stack>
  )
}