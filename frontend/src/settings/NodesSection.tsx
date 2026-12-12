import { Alert, Select, Stack, Text } from '@mantine/core'
import { useState } from 'react'

import { ApiError, describeFailure, selectNode, type ConfigView, type NodeView } from '../api/client'

export function NodesSection({
  nodes,
  configs,
  onReload,
}: {
  nodes: NodeView[]
  configs: ConfigView[]
  onReload: () => Promise<void>
}) {
  const configOptions = configs.map((config) => ({
    value: config.id,
    label: config.is_role ? `${config.name} (role)` : config.name,
  }))

  return (
    <Stack gap="md">
      <Text fw={600} size="lg">
        Nodes
      </Text>
      {nodes.map((node) => (
        <NodeRow key={node.node_id} node={node} configOptions={configOptions} onReload={onReload} />
      ))}
    </Stack>
  )
}

function NodeRow({
  node,
  configOptions,
  onReload,
}: {
  node: NodeView
  configOptions: { value: string; label: string }[]
  onReload: () => Promise<void>
}) {
  const [pending, setPending] = useState(false)
  const [message, setMessage] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)

  async function choose(configId: string | null) {
    if (!configId || configId === node.config_id) return
    setPending(true)
    setMessage(null)
    setError(null)
    try {
      await selectNode(node.node_id, configId)
      await onReload()
      setMessage('Saved.')
    } catch (err) {
      if (err instanceof ApiError && err.status === 422) {
        setError(err.message)
      } else {
        setError(describeFailure(err instanceof Error ? err : new Error(String(err))))
      }
    } finally {
      setPending(false)
    }
  }

  return (
    <Stack gap={4}>
      <Text fw={600}>{node.label}</Text>
      <Text size="sm" c="dimmed">
        {node.description}
      </Text>
      <Select
        label="Config"
        data={configOptions}
        value={node.config_id}
        onChange={(value) => void choose(value)}
        disabled={pending}
        searchable
        comboboxProps={{ withinPortal: true }}
      />
      {message && (
        <Text size="sm" c="teal">
          {message}
        </Text>
      )}
      {error && (
        <Alert color="red" title="The selection could not be saved">
          {error}
        </Alert>
      )}
    </Stack>
  )
}