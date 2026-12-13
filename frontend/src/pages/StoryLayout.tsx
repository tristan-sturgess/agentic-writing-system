import {
  Alert,
  Anchor,
  Box,
  Button,
  Drawer,
  Group,
  Loader,
  Modal,
  Paper,
  Stack,
  Text,
  Title,
  useMantineTheme,
} from '@mantine/core'
import { useMediaQuery } from '@mantine/hooks'
import { useCallback, useEffect, useRef, useState } from 'react'
import {
  Link,
  Navigate,
  Outlet,
  useBlocker,
  useLocation,
  useMatch,
  useParams,
  useSearchParams,
  type BlockerFunction,
} from 'react-router'

import { ApiError, describeFailure, getExport, getStory } from '../api/client'
import { useChat } from '../chat/useChat'
import { sceneOutcomeLines, stepLabel } from '../story/sceneProgress'
import { useSceneRun } from '../story/useSceneRun'
import { CreatePanel, type CreateRequest } from '../story/CreatePanel'
import { DetailPanel } from '../story/DetailPanel'
import { indexRecords } from '../story/records'
import { useReloadableLoad } from '../useLoad'
import type { StoryOutlet } from './storyContext'

// A view is added here when its screen exists. This page does not link to a
// view that has no screen.
/** A download name: the title when the story has one, otherwise its id. */
function exportFilename(title: string, storyId: string): string {
  const cleaned = title
    .trim()
    .replace(/[\\/:*?"<>|]/g, ' ')
    .replace(/\s+/g, ' ')
    .trim()
  return `${cleaned || storyId}.json`
}

const VIEWS = [
  { path: 'records', label: 'Records' },
  { path: 'timeline', label: 'Timeline' },
  { path: 'entities', label: 'Entities' },
  { path: 'graph', label: 'Graph' },
  { path: 'history', label: 'History' },
  { path: 'chat', label: 'Chat' },
] as const

type Pending =
  | { kind: 'select'; id: string }
  | { kind: 'close' }
  | { kind: 'create'; request: CreateRequest }

/**
 * One story, loaded once for every view under it.
 *
 * `/stories/{id}` redirects to the records view. The selected record is
 * `?record=`, and the view links keep it, so it survives a reload and a
 * change of view. The detail panel lives here, so an edit survives a change
 * of view too.
 */
export function StoryLayout() {
  const { storyId = '' } = useParams()
  const location = useLocation()
  const [params, setParams] = useSearchParams()
  const load = useCallback(() => getStory(storyId), [storyId])
  const [story, reloadStory] = useReloadableLoad(load)
  const [reloadError, setReloadError] = useState<{ id: string; error: Error } | null>(null)
  const [exportState, setExportState] = useState<{
    storyId: string
    pending: boolean
    error: Error | null
  } | null>(null)
  const [createState, setCreateState] = useState<{
    storyId: string
    request: CreateRequest
  } | null>(null)
  const [dirty, setDirty] = useState(false)
  const [pending, setPending] = useState<{ id: string; action: Pending } | null>(null)
  const dirtyRef = useRef(false)
  const dirtySources = useRef(new Set<string>())
  const theme = useMantineTheme()
  const wide = useMediaQuery(`(min-width: ${theme.breakpoints.md})`, true, {
    getInitialValueInEffect: false,
  })

  const selectedId = params.get('record')
  const creating = createState?.storyId === storyId ? createState.request : null
  const action = pending?.id === storyId ? pending.action : null
  const reloadFailure = reloadError?.id === storyId ? reloadError.error : null

  // A failed reload is reported here and leaves the story already on screen.
  const reload = useCallback(async () => {
    try {
      await reloadStory()
      setReloadError(null)
    } catch (reason) {
      const error = reason instanceof Error ? reason : new Error(String(reason))
      setReloadError({ id: storyId, error })
    }
  }, [reloadStory, storyId])
  const stopCreating = useCallback(() => setCreateState(null), [])

  const selectRecord = useCallback(
    (id: string) => {
      setParams((prev) => {
        const next = new URLSearchParams(prev)
        next.set('record', id)
        return next
      })
    },
    [setParams],
  )
  const clearRecord = useCallback(() => {
    setParams((prev) => {
      const next = new URLSearchParams(prev)
      next.delete('record')
      return next
    })
  }, [setParams])

  const setDirtySource = useCallback((source: string, next: boolean) => {
    const sources = dirtySources.current
    if (next) sources.add(source)
    else sources.delete(source)
    const isDirty = sources.size > 0
    dirtyRef.current = isDirty
    setDirty(isDirty)
  }, [])
  const onPanelDirty = useCallback(
    (next: boolean) => setDirtySource('panel', next),
    [setDirtySource],
  )

  // Leaving the story drops every edit. Leaving the records view drops a
  // framing edit, which lives on that view. The panel stays mounted, so a
  // change of view keeps its edit.
  const shouldBlock = useCallback<BlockerFunction>(
    ({ nextLocation }) => {
      if (!dirtyRef.current) return false
      const path = nextLocation.pathname
      const base = `/stories/${storyId}`
      const inStory = path === base || path.startsWith(`${base}/`)
      if (!inStory) return true
      return dirtySources.current.has('framing') && !path.endsWith('/records')
    },
    [storyId],
  )
  const blocker = useBlocker(shouldBlock)

  const requestSelect = useCallback(
    (id: string) => {
      if (dirtyRef.current && (creating || id !== selectedId)) {
        setPending({ id: storyId, action: { kind: 'select', id } })
        return
      }
      stopCreating()
      selectRecord(id)
    },
    [creating, selectedId, selectRecord, stopCreating, storyId],
  )
  const requestClose = useCallback(() => {
    if (dirtyRef.current) {
      setPending({ id: storyId, action: { kind: 'close' } })
      return
    }
    stopCreating()
    clearRecord()
  }, [clearRecord, stopCreating, storyId])
  const beginCreate = useCallback(
    (request: CreateRequest) => {
      if (creating && createKey(creating) === createKey(request)) return
      if (dirtyRef.current) {
        setPending({ id: storyId, action: { kind: 'create', request } })
        return
      }
      setCreateState({ storyId, request })
    },
    [creating, storyId],
  )

  useEffect(() => {
    if (!dirty) return
    const onLeave = (event: BeforeUnloadEvent) => {
      event.preventDefault()
    }
    window.addEventListener('beforeunload', onLeave)
    return () => window.removeEventListener('beforeunload', onLeave)
  }, [dirty])

  function keepEditing() {
    setPending(null)
    if (blocker.state === 'blocked') blocker.reset()
  }

  function discardEdit() {
    const nextPath = blocker.state === 'blocked' ? blocker.location.pathname : null
    const base = `/stories/${storyId}`
    const inStory = nextPath != null && (nextPath === base || nextPath.startsWith(`${base}/`))
    // A view change only drops the framing edit. The panel stays where it is.
    // Leaving the story drops both. A panel action drops the panel's edit.
    if (inStory && !nextPath.endsWith('/records')) dirtySources.current.delete('framing')
    else if (blocker.state === 'blocked') dirtySources.current.clear()
    else dirtySources.current.delete('panel')
    const still = dirtySources.current.size > 0
    dirtyRef.current = still
    setDirty(still)
    const chosen = action
    setPending(null)
    if (blocker.state === 'blocked') {
      if (!inStory) stopCreating()
      blocker.proceed()
      return
    }
    if (chosen?.kind === 'select') {
      stopCreating()
      selectRecord(chosen.id)
    } else if (chosen?.kind === 'close') {
      stopCreating()
      clearRecord()
    } else if (chosen?.kind === 'create') {
      setCreateState({ storyId, request: chosen.request })
    }
  }

  const [sideSlot, setSideSlot] = useState<HTMLElement | null>(null)

  const loaded = story.status === 'loaded' ? story.data : null
  const exporting = exportState?.storyId === storyId && exportState.pending
  const exportError = exportState?.storyId === storyId ? exportState.error : null
  const downloadExport = useCallback(async () => {
    if (!loaded) return
    const title = loaded.title
    setExportState({ storyId, pending: true, error: null })
    try {
      const document = await getExport(storyId)
      const blob = new Blob([`${JSON.stringify(document, null, 2)}\n`], {
        type: 'application/json',
      })
      const url = URL.createObjectURL(blob)
      const link = window.document.createElement('a')
      link.href = url
      link.download = exportFilename(title, storyId)
      link.click()
      URL.revokeObjectURL(url)
      setExportState({ storyId, pending: false, error: null })
    } catch (reason) {
      const error = reason instanceof Error ? reason : new Error(String(reason))
      setExportState({ storyId, pending: false, error })
    }
  }, [loaded, storyId])
  const index = loaded ? indexRecords(loaded) : null
  // Hooks run on every render; the chat hook only subscribes once the story id is set.
  const chat = useChat(storyId, reload)
  const scene = useSceneRun(storyId, reload)
  const turnRunning = chat.agentRunning
  const sceneUnit =
    loaded && scene.view.unitId
      ? loaded.units.find((unit) => unit.id === scene.view.unitId)
      : undefined
  const sceneGoing = scene.view.phase === 'running' || scene.view.phase === 'stopping'
  const outlet = loaded ? (
    <Outlet
      context={
        {
          story: loaded,
          selectedId,
          selectRecord: requestSelect,
          sideSlot: wide ? sideSlot : null,
          reload,
          beginCreate,
          setDirtySource,
          chat,
        } satisfies StoryOutlet
      }
    />
  ) : (
    <Outlet context={null} />
  )

  const panel =
    loaded && index && creating ? (
      <CreatePanel
        key={createKey(creating)}
        request={creating}
        story={loaded}
        index={index}
        onSelect={requestSelect}
        onClose={requestClose}
        onDirtyChange={onPanelDirty}
        onCancel={stopCreating}
        onReload={reload}
        onCreated={(id) => {
          stopCreating()
          if (id) selectRecord(id)
        }}
      />
    ) : loaded && index && selectedId ? (
      <DetailPanel
        story={loaded}
        index={index}
        recordId={selectedId}
        onSelect={requestSelect}
        onClose={requestClose}
        onRemoved={clearRecord}
        onReload={reload}
        onDirtyChange={onPanelDirty}
        onBeginCreate={beginCreate}
        scene={scene.view}
        onWriteScene={scene.start}
        onStopScene={scene.stop}
      />
    ) : null

  const asking = action !== null || blocker.state === 'blocked'

  return (
    <Stack gap="md">
      <Anchor component={Link} to="/" size="sm">
        All stories
      </Anchor>
      {story.status === 'loading' && (
        <>
          <Loader />
          {outlet}
        </>
      )}
      {story.status === 'failed' && (
        <>
          <StoryFailed error={story.error} />
          {outlet}
        </>
      )}
      {loaded && index && (
        <>
          <Group justify="space-between" align="center" wrap="nowrap">
            <Title order={2}>{loaded.title || 'Untitled story'}</Title>
            <Button
              size="sm"
              variant="default"
              loading={exporting}
              onClick={() => void downloadExport()}
            >
              Export
            </Button>
          </Group>
          {exportError && (
            <Alert color="red" title="The story could not be exported">
              {describeFailure(exportError)}
            </Alert>
          )}
          {reloadFailure && (
            <Alert color="red" title="The story could not be loaded again">
              {describeFailure(reloadFailure)}
            </Alert>
          )}
          {sceneGoing && (
            <Group gap="xs" wrap="wrap">
              <Text size="sm">
                Writing {sceneUnit?.title || scene.view.unitId}
                {scene.view.phase === 'stopping'
                  ? ' — Stopping'
                  : scene.view.follow.step
                    ? ` — ${stepLabel(scene.view.follow.step)}`
                    : ''}
              </Text>
              <Button
                type="button"
                size="sm"
                variant="default"
                disabled={scene.view.phase === 'stopping'}
                onClick={() => void scene.stop()}
              >
                Stop
              </Button>
            </Group>
          )}
          {scene.view.phase === 'error' && (
            <Alert color="red" title="The scene run failed" withCloseButton onClose={scene.dismiss}>
              <Text size="sm">
                {sceneOutcomeLines(scene.view.follow)[0]}
                {scene.view.needsSettings && (
                  <>
                    {' '}
                    <Anchor component={Link} to="/settings">
                      Open Settings
                    </Anchor>
                  </>
                )}
              </Text>
            </Alert>
          )}
          <ViewLinks storyId={loaded.id} search={location.search} turnRunning={turnRunning} />
          <Group align="flex-start" wrap="nowrap" gap={0}>
            <Box style={{ flex: '1 1 auto', minWidth: 0 }}>{outlet}</Box>
            {wide && (
              // Each part of this column carries its own left margin, so the
              // column takes no room while it is empty.
              <Stack
                gap="md"
                style={{
                  flex: 'none',
                  position: 'sticky',
                  top: 8,
                  maxHeight: 'calc(100vh - 5rem)',
                  overflow: 'auto',
                }}
              >
                {panel && (
                  <Paper withBorder p="md" w={340} ml="lg">
                    {panel}
                  </Paper>
                )}
                <Stack gap="md" ref={setSideSlot} />
              </Stack>
            )}
          </Group>
          {!wide && (
            <Drawer
              position="right"
              size="md"
              opened={panel !== null}
              onClose={requestClose}
              withCloseButton={false}
            >
              {panel}
            </Drawer>
          )}
        </>
      )}
      <Modal opened={asking} onClose={keepEditing} title="Discard this edit?">
        <Stack gap="md">
          <Text size="sm">This edit has not been saved.</Text>
          <Group gap="xs" wrap="wrap">
            <Button type="button" color="red" onClick={discardEdit}>
              Discard
            </Button>
            <Button type="button" variant="default" onClick={keepEditing}>
              Keep editing
            </Button>
          </Group>
        </Stack>
      </Modal>
    </Stack>
  )
}

/** Two requests for the same create are one create, so a second click does not reset the form. */
function createKey(request: CreateRequest): string {
  return JSON.stringify(request)
}

/** `/stories/{id}` opens on the records view, at that view's own address. */
export function OpenRecords() {
  const { storyId } = useParams()
  const { search } = useLocation()
  return <Navigate to={{ pathname: `/stories/${storyId}/records`, search }} replace />
}

function ViewLinks({
  storyId,
  search,
  turnRunning,
}: {
  storyId: string
  search: string
  turnRunning: boolean
}) {
  return (
    <Group gap="md">
      {VIEWS.map((view) => (
        <ViewLink
          key={view.path}
          storyId={storyId}
          view={view}
          search={search}
          marked={view.path === 'chat' && turnRunning}
        />
      ))}
    </Group>
  )
}

function ViewLink({
  storyId,
  view,
  search,
  marked,
}: {
  storyId: string
  view: (typeof VIEWS)[number]
  search: string
  marked?: boolean
}) {
  const match = useMatch(`/stories/:storyId/${view.path}`)
  return (
    <Group gap={4} wrap="nowrap">
      <Anchor
        component={Link}
        to={{ pathname: `/stories/${storyId}/${view.path}`, search }}
        fw={match ? 700 : 500}
        underline={match ? 'always' : 'hover'}
        aria-current={match ? 'page' : undefined}
      >
        {view.label}
      </Anchor>
      {marked ? <Loader size={12} aria-label="A turn is running" /> : null}
    </Group>
  )
}

function StoryFailed({ error }: { error: Error }) {
  // A story the acting user does not own is the same `404` as one that is gone.
  if (error instanceof ApiError && error.status === 404) {
    return (
      <Alert color="yellow" title="There is no story at this address">
        It may have been deleted.
      </Alert>
    )
  }
  return (
    <Alert color="red" title="The story could not be loaded">
      {describeFailure(error)}
    </Alert>
  )
}
