import {
  Alert,
  Button,
  Group,
  NumberInput,
  Select,
  Stack,
  Text,
  Textarea,
  TextInput,
} from '@mantine/core'
import { useForm, type UseFormReturnType } from '@mantine/form'
import { useState, type ReactNode } from 'react'

import {
  deleteConfig,
  describeFailure,
  saveConfigChecked,
  type CatalogModelView,
  type ConfigInput,
  type ConfigView,
  type NodeView,
} from '../api/client'
import { fieldErrorsFromSchema } from './schemaErrors'
import { ModelField } from './ModelField'

const REASONING_OPTIONS = [
  { value: '', label: 'None' },
  { value: 'minimal', label: 'minimal' },
  { value: 'low', label: 'low' },
  { value: 'medium', label: 'medium' },
  { value: 'high', label: 'high' },
  { value: 'xhigh', label: 'xhigh' },
  { value: 'max', label: 'max' },
]

type Draft = {
  name: string
  model: string
  temperature: string
  reasoning_effort: string
  max_tokens: string
  system_prompt_prefix: string
}

function draftFromConfig(config: ConfigView): Draft {
  return {
    name: config.name,
    model: config.model,
    temperature: config.temperature == null ? '' : String(config.temperature),
    reasoning_effort: config.reasoning_effort ?? '',
    max_tokens: config.max_tokens == null ? '' : String(config.max_tokens),
    system_prompt_prefix: config.system_prompt_prefix,
  }
}

function draftToBody(draft: Draft): ConfigInput {
  const temperature = draft.temperature.trim()
  const maxTokens = draft.max_tokens.trim()
  const reasoning = draft.reasoning_effort.trim()
  return {
    name: draft.name,
    model: draft.model,
    temperature: temperature === '' ? null : Number(temperature),
    max_tokens: maxTokens === '' ? null : Number(maxTokens),
    reasoning_effort:
      reasoning === ''
        ? null
        : (reasoning as ConfigInput['reasoning_effort']),
    system_prompt_prefix: draft.system_prompt_prefix,
  }
}

export function ConfigForm({
  config,
  nodes,
  models,
  catalogError,
  catalogLoading,
  catalogFetchedAt,
  onRefreshModels,
  onReload,
  onSaved,
  onDirty,
}: {
  config: ConfigView
  nodes: NodeView[]
  models: CatalogModelView[] | null
  catalogError: string | null
  catalogLoading: boolean
  catalogFetchedAt: string | null
  onRefreshModels: () => void
  onReload: () => Promise<void>
  onSaved: () => void
  onDirty: () => void
}) {
  const form = useForm<Draft>({
    mode: 'uncontrolled',
    initialValues: draftFromConfig(config),
    onValuesChange: () => onDirty(),
  })
  const [pending, setPending] = useState(false)
  const [saveError, setSaveError] = useState<string | null>(null)
  const [confirmReset, setConfirmReset] = useState(false)
  const [confirmDelete, setConfirmDelete] = useState(false)

  async function save() {
    setPending(true)
    setSaveError(null)
    form.clearErrors()
    const values = form.getValues()
    try {
      const outcome = await saveConfigChecked(config.id, draftToBody(values))
      if (outcome.status === 'schema') {
        form.setErrors(fieldErrorsFromSchema(outcome.detail))
        return
      }
      await onReload()
      form.resetDirty()
      onSaved()
    } catch (error) {
      setSaveError(describeFailure(error instanceof Error ? error : new Error(String(error))))
    } finally {
      setPending(false)
    }
  }

  async function resetRole() {
    setPending(true)
    setSaveError(null)
    try {
      await deleteConfig(config.id)
      setConfirmReset(false)
      await onReload()
    } catch (error) {
      setSaveError(describeFailure(error instanceof Error ? error : new Error(String(error))))
    } finally {
      setPending(false)
    }
  }

  async function removeConfig() {
    setPending(true)
    setSaveError(null)
    try {
      await deleteConfig(config.id)
      setConfirmDelete(false)
      await onReload()
    } catch (error) {
      setSaveError(describeFailure(error instanceof Error ? error : new Error(String(error))))
    } finally {
      setPending(false)
    }
  }

  const nodesUsing = nodes.filter((node) => node.config_id === config.id)

  return (
    <Stack gap="sm">
      <Text fw={600}>
        {config.name}
        {config.is_role ? ' (role)' : ''}
      </Text>
      <ConfigFields
        form={form}
        models={models}
        catalogError={catalogError}
        catalogLoading={catalogLoading}
        catalogFetchedAt={catalogFetchedAt}
        onRefreshModels={onRefreshModels}
        disabled={pending}
      />
      <Group gap="xs">
        <Button type="button" loading={pending} onClick={() => void save()}>
          Save
        </Button>
        {config.is_role && !confirmReset && (
          <Button type="button" variant="default" disabled={pending} onClick={() => setConfirmReset(true)}>
            Reset to default
          </Button>
        )}
        {!config.is_role && !confirmDelete && (
          <Button type="button" variant="default" color="red" disabled={pending} onClick={() => setConfirmDelete(true)}>
            Delete
          </Button>
        )}
      </Group>
      {confirmReset && (
        <Stack gap="xs">
          <Text size="sm">Reset this role to its default seed?</Text>
          <Group gap="xs">
            <Button type="button" loading={pending} onClick={() => void resetRole()}>
              Reset to default
            </Button>
            <Button type="button" variant="default" disabled={pending} onClick={() => setConfirmReset(false)}>
              Cancel
            </Button>
          </Group>
        </Stack>
      )}
      {confirmDelete && (
        <Stack gap="xs">
          <Text size="sm">Delete this config?</Text>
          {nodesUsing.length > 0 && (
            <Text size="sm">
              {nodesUsing
                .map((node) => `${node.label} (back to ${node.default_config_id})`)
                .join('; ')}
              .
            </Text>
          )}
          <Group gap="xs">
            <Button type="button" color="red" loading={pending} onClick={() => void removeConfig()}>
              Delete
            </Button>
            <Button type="button" variant="default" disabled={pending} onClick={() => setConfirmDelete(false)}>
              Cancel
            </Button>
          </Group>
        </Stack>
      )}
      {saveError && (
        <Alert color="red" title="The config could not be saved">
          {saveError}
        </Alert>
      )}
    </Stack>
  )
}

function fieldError(message: string | ReactNode | undefined): string | undefined {
  return typeof message === 'string' ? message : undefined
}

function ConfigFields({
  form,
  models,
  catalogError,
  catalogLoading,
  catalogFetchedAt,
  onRefreshModels,
  disabled,
}: {
  form: UseFormReturnType<Draft>
  models: CatalogModelView[] | null
  catalogError: string | null
  catalogLoading: boolean
  catalogFetchedAt: string | null
  onRefreshModels: () => void
  disabled: boolean
}) {
  return (
    <Stack gap="sm">
      <TextInput
        label="Name"
        key={form.key('name')}
        disabled={disabled}
        {...form.getInputProps('name')}
      />
      <ModelField
        key={`${form.key('model')}:${form.getValues().model}`}
        value={form.getValues().model}
        onChange={(model) => form.setFieldValue('model', model)}
        models={models}
        catalogError={catalogError}
        catalogLoading={catalogLoading}
        catalogFetchedAt={catalogFetchedAt}
        onRefresh={onRefreshModels}
        error={fieldError(form.errors.model)}
        disabled={disabled}
      />
      <NumberInput
        label="Temperature"
        description="Leave empty for the provider default (0 to 2)."
        key={form.key('temperature')}
        disabled={disabled}
        allowDecimal
        allowNegative={false}
        value={form.getValues().temperature === '' ? '' : Number(form.getValues().temperature)}
        onChange={(value) => form.setFieldValue('temperature', value === '' ? '' : String(value))}
        error={fieldError(form.errors.temperature)}
      />
      <Select
        label="Reasoning effort"
        data={REASONING_OPTIONS}
        key={form.key('reasoning_effort')}
        disabled={disabled}
        allowDeselect={false}
        {...form.getInputProps('reasoning_effort')}
        error={fieldError(form.errors.reasoning_effort)}
      />
      <NumberInput
        label="Max tokens"
        description="Leave empty for no cap (at least 1 when set)."
        key={form.key('max_tokens')}
        disabled={disabled}
        allowDecimal={false}
        allowNegative={false}
        value={form.getValues().max_tokens === '' ? '' : Number(form.getValues().max_tokens)}
        onChange={(value) => form.setFieldValue('max_tokens', value === '' ? '' : String(value))}
        error={fieldError(form.errors.max_tokens)}
      />
      <Textarea
        label="Prefix"
        description="Standing system text on every call that uses this config."
        key={form.key('system_prompt_prefix')}
        disabled={disabled}
        autosize
        minRows={3}
        {...form.getInputProps('system_prompt_prefix')}
      />
    </Stack>
  )
}