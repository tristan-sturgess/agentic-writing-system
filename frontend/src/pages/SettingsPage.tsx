import { Divider, Loader, Stack, Text, Title } from '@mantine/core'
import { useCallback, useMemo, useRef, useState } from 'react'

import {
  ApiError,
  describeFailure,
  getModels,
  listConfigs,
  listNodes,
  type CatalogModelView,
  type ConfigView,
  type NodeView,
} from '../api/client'
import { ApiKeySection } from '../settings/ApiKeySection'
import { ConfigsSection } from '../settings/ConfigsSection'
import { configStamp } from '../settings/configStamp'
import { NodesSection } from '../settings/NodesSection'
import { useReloadableLoad } from '../useLoad'

type StoreData = {
  configs: ConfigView[]
  nodes: NodeView[]
}

type CatalogLoad =
  | { kind: 'ready'; models: CatalogModelView[]; fetchedAt: string }
  | { kind: 'unavailable'; message: string }

export function SettingsPage() {
  const loadStore = useCallback(async (): Promise<StoreData> => {
    const [configs, nodes] = await Promise.all([listConfigs(), listNodes()])
    return { configs, nodes }
  }, [])
  const [store, reloadStore] = useReloadableLoad(loadStore)
  const [pickedId, setPickedId] = useState<string | null>(null)

  const catalogRefresh = useRef(false)
  const loadCatalog = useCallback(async (): Promise<CatalogLoad> => {
    try {
      const catalog = await getModels(catalogRefresh.current)
      catalogRefresh.current = false
      return { kind: 'ready', models: catalog.models, fetchedAt: catalog.fetched_at }
    } catch (error) {
      catalogRefresh.current = false
      if (error instanceof ApiError && error.status === 503) {
        return { kind: 'unavailable', message: error.message }
      }
      throw error
    }
  }, [])
  const [catalog, reloadCatalog] = useReloadableLoad(loadCatalog)

  const storeError = store.status === 'failed' ? describeFailure(store.error) : null
  const configs = store.status === 'loaded' ? store.data.configs : []
  const nodes = store.status === 'loaded' ? store.data.nodes : []

  const selectedId = useMemo(() => {
    if (store.status !== 'loaded') return pickedId
    const list = store.data.configs
    if (pickedId && list.some((config) => config.id === pickedId)) return pickedId
    return list[0]?.id ?? null
  }, [pickedId, store])

  const models =
    catalog.status === 'loaded' && catalog.data.kind === 'ready' ? catalog.data.models : null
  const catalogError =
    catalog.status === 'loaded' && catalog.data.kind === 'unavailable'
      ? catalog.data.message
      : catalog.status === 'failed'
        ? describeFailure(catalog.error)
        : null
  const catalogLoading = catalog.status === 'loading'
  const catalogFetchedAt =
    catalog.status === 'loaded' && catalog.data.kind === 'ready' ? catalog.data.fetchedAt : null

  const reloadAll = useCallback(async () => {
    await reloadStore()
  }, [reloadStore])

  const refreshModels = useCallback(() => {
    catalogRefresh.current = true
    void reloadCatalog()
  }, [reloadCatalog])

  return (
    <Stack gap="lg">
      <Title order={2}>Settings</Title>
      <ApiKeySection />
      <Divider />
      {store.status === 'loading' ? (
        <Stack gap="xs">
          <Loader size="sm" />
          <Text size="sm">Loading nodes and configs…</Text>
        </Stack>
      ) : (
        <>
          <NodesSection nodes={nodes} configs={configs} onReload={reloadAll} />
          <Divider />
          <ConfigsSection
            configs={configs}
            nodes={nodes}
            selectedId={selectedId}
            onSelect={setPickedId}
            onReload={reloadAll}
            models={models}
            catalogError={catalogError}
            catalogLoading={catalogLoading}
            catalogFetchedAt={catalogFetchedAt}
            onRefreshModels={refreshModels}
            loadError={storeError}
            configStamp={configStamp}
          />
        </>
      )}
    </Stack>
  )
}