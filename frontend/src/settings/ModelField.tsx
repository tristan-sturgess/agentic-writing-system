import { Autocomplete, Button, Group, Stack, Text, TextInput } from '@mantine/core'
import { useMemo, useState } from 'react'

import type { CatalogModelView } from '../api/client'
import { modelOptionsForSearch } from './modelOptions'

const RENDER_LIMIT = 50

export function ModelField({
  label = 'Model',
  value,
  onChange,
  models,
  catalogError,
  catalogLoading,
  catalogFetchedAt,
  onRefresh,
  error,
  disabled,
}: {
  label?: string
  value: string
  onChange: (modelId: string) => void
  models: CatalogModelView[] | null
  catalogError: string | null
  catalogLoading: boolean
  catalogFetchedAt: string | null
  onRefresh: () => void
  error?: string
  disabled?: boolean
}) {
  const [search, setSearch] = useState(value)

  const nameById = useMemo(() => new Map(models?.map((item) => [item.id, item.name]) ?? []), [models])

  const optionRows = useMemo(
    () => modelOptionsForSearch(models ?? [], search, RENDER_LIMIT),
    [models, search],
  )

  const data = useMemo(() => optionRows.map((row) => row.value), [optionRows])

  const catalogLine =
    models && catalogFetchedAt
      ? `${models.length} models, fetched ${new Date(catalogFetchedAt).toLocaleString()}`
      : null

  const refreshButton = (
    <Button
      type="button"
      variant="default"
      size="xs"
      loading={catalogLoading}
      disabled={disabled}
      onClick={onRefresh}
    >
      Refresh
    </Button>
  )

  if (catalogError) {
    return (
      <Stack gap={4}>
        <Text size="sm" c="dimmed">
          {catalogError}
        </Text>
        <Group align="flex-end" wrap="nowrap" gap="xs">
          <TextInput
            label={label}
            value={value}
            disabled={disabled}
            onChange={(event) => onChange(event.currentTarget.value)}
            error={error}
            style={{ flex: 1 }}
          />
          {refreshButton}
        </Group>
      </Stack>
    )
  }

  return (
    <Stack gap={4}>
      <Group align="flex-end" wrap="nowrap" gap="xs">
        <Autocomplete
          label={label}
          value={search}
          disabled={disabled}
          onChange={(next) => {
            setSearch(next)
            onChange(next)
          }}
          onOptionSubmit={(optionValue) => {
            setSearch(optionValue)
            onChange(optionValue)
          }}
          data={data}
          filter={({ options }) => options}
          renderOption={({ option }) => {
            const id = typeof option === 'string' ? option : option.value
            const name = nameById.get(id)
            return (
              <Group gap="xs" wrap="nowrap" justify="space-between">
                <Text size="sm" truncate style={{ flex: 1 }}>
                  {name ?? id}
                </Text>
                {name && (
                  <Text size="xs" c="dimmed" truncate>
                    {id}
                  </Text>
                )}
              </Group>
            )
          }}
          error={error}
          style={{ flex: 1 }}
          comboboxProps={{ withinPortal: true }}
        />
        {refreshButton}
      </Group>
      {catalogLine && (
        <Text size="sm" c="dimmed">
          {catalogLine}
        </Text>
      )}
    </Stack>
  )
}