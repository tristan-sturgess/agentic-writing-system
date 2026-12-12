import { Alert, Button, Group, Stack, Text, TextInput } from '@mantine/core'
import { useState } from 'react'

import {
  ApiError,
  describeFailure,
  saveConfig,
  type CatalogModelView,
  type ConfigView,
  type NodeView,
} from '../api/client'
import { configIdFromName } from './configIdFromName'
import { ConfigForm } from './ConfigForm'
export function ConfigsSection({
  configs,
  nodes,
  selectedId,
  onSelect,
  onReload,
  models,
  catalogError,
  catalogLoading,
  catalogFetchedAt,
  onRefreshModels,
  loadError,
  configStamp,
}: {
  configs: ConfigView[]
  nodes: NodeView[]
  selectedId: string | null
  onSelect: (configId: string | null) => void
  onReload: () => Promise<void>
  models: CatalogModelView[] | null
  catalogError: string | null
  catalogLoading: boolean
  catalogFetchedAt: string | null
  onRefreshModels: () => void
  loadError: string | null
  configStamp: (config: ConfigView) => string
}) {
  const [newName, setNewName] = useState('')
  const [creating, setCreating] = useState(false)
  const [createError, setCreateError] = useState<string | null>(null)
  const [configSaved, setConfigSaved] = useState(false)

  const selected = selectedId ? configs.find((config) => config.id === selectedId) : undefined

  async function createConfig() {
    const trimmed = newName.trim()
    if (trimmed === '') return
    setCreating(true)
    setCreateError(null)
    try {
      const id = configIdFromName(trimmed, configs.map((config) => config.id))
      const template = configs.find((config) => config.id === 'orchestration')
      const created = await saveConfig(id, {
        name: trimmed,
        model: template?.model ?? '',
        temperature: null,
        reasoning_effort: template?.reasoning_effort ?? null,
        max_tokens: null,
        system_prompt_prefix: '',
      })
      setNewName('')
      await onReload()
      onSelect(created.id)
    } catch (error) {
      if (error instanceof ApiError) {
        setCreateError(error.message)
      } else {
        setCreateError(describeFailure(error instanceof Error ? error : new Error(String(error))))
      }
    } finally {
      setCreating(false)
    }
  }

  return (
    <Stack gap="md">
      <Text fw={600} size="lg">
        Configs
      </Text>
      {loadError && (
        <Alert color="red" title="The configs could not be loaded">
          {loadError}
        </Alert>
      )}
      <Group gap="xs" align="flex-end" wrap="wrap">
        <TextInput
          label="New config"
          description="The id is made from the name."
          value={newName}
          onChange={(event) => setNewName(event.currentTarget.value)}
          style={{ flex: 1, minWidth: 200 }}
        />
        <Button
          type="button"
          loading={creating}
          disabled={newName.trim() === ''}
          onClick={() => void createConfig()}
        >
          New config
        </Button>
      </Group>
      {createError && (
        <Alert color="red" title="The config could not be created">
          {createError}
        </Alert>
      )}
      <Group align="flex-start" gap="md" wrap="wrap">
        <Stack gap={4} style={{ minWidth: 200 }}>
          {configs.map((config) => (
            <Button
              key={config.id}
              type="button"
              variant={config.id === selectedId ? 'light' : 'subtle'}
              justify="flex-start"
              onClick={() => {
                onSelect(config.id)
                setConfigSaved(false)
              }}
            >
              {config.name}
              {config.is_role ? ' (role)' : ''}
            </Button>
          ))}
        </Stack>
        {selected && (
          <Stack style={{ flex: 1, minWidth: 280 }}>
            {configSaved && (
              <Text size="sm" c="teal">
                Saved.
              </Text>
            )}
            <ConfigForm
              key={configStamp(selected)}
              config={selected}
              nodes={nodes}
              models={models}
              catalogError={catalogError}
              catalogLoading={catalogLoading}
              catalogFetchedAt={catalogFetchedAt}
              onRefreshModels={onRefreshModels}
              onReload={async () => {
                await onReload()
              }}
              onSaved={() => setConfigSaved(true)}
              onDirty={() => setConfigSaved(false)}
            />
          </Stack>
        )}
        {!selected && configs.length > 0 && (
          <Text size="sm" c="dimmed">
            Select a config to edit it.
          </Text>
        )}
      </Group>
    </Stack>
  )
}