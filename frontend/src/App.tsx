import { Anchor, AppShell, Container, Group, Text } from '@mantine/core'
import { Link, Outlet, RouterProvider, createBrowserRouter } from 'react-router'

import { EntitiesView } from './entities/EntitiesView'
import { GraphView } from './graph/GraphView'
import { ChatView } from './chat/ChatView'
import { HistoryView } from './history/HistoryView'
import { RecordsView } from './pages/RecordsView'
import { StoryListPage } from './pages/StoryListPage'
import { OpenRecords, StoryLayout } from './pages/StoryLayout'
import { CallsPage } from './calls/CallsPage'
import { EvaluationsLayout } from './evaluations/EvaluationsLayout'
import { FixturesPage } from './evaluations/FixturesPage'
import { HistoryPage } from './evaluations/HistoryPage'
import { RunPage } from './evaluations/RunPage'
import { SetsPage } from './evaluations/SetsPage'
import { SettingsPage } from './pages/SettingsPage'
import { TimelineView } from './timeline/TimelineView'

const router = createBrowserRouter([
  {
    element: <Shell />,
    children: [
      { index: true, element: <StoryListPage /> },
      { path: 'calls', element: <CallsPage /> },
      {
        path: 'evaluations',
        element: <EvaluationsLayout />,
        children: [
          { index: true, element: <HistoryPage /> },
          { path: 'run', element: <RunPage /> },
          { path: 'fixtures', element: <FixturesPage /> },
          { path: 'sets', element: <SetsPage /> },
        ],
      },
      { path: 'settings', element: <SettingsPage /> },
      {
        path: 'stories/:storyId',
        element: <StoryLayout />,
        children: [
          { index: true, element: <OpenRecords /> },
          { path: 'records', element: <RecordsView /> },
          { path: 'timeline', element: <TimelineView /> },
          { path: 'entities', element: <EntitiesView /> },
          { path: 'graph', element: <GraphView /> },
          { path: 'history', element: <HistoryView /> },
          { path: 'chat', element: <ChatView /> },
        ],
      },
      { path: '*', element: <NoSuchPage /> },
    ],
  },
])

export default function App() {
  return <RouterProvider router={router} />
}

function Shell() {
  return (
    <AppShell header={{ height: 52 }} padding="md">
      <AppShell.Header>
        <Group h="100%" px="md" justify="space-between" wrap="nowrap">
          <Anchor component={Link} to="/" fw={700} c="inherit" underline="never">
            Agentic Writing System
          </Anchor>
          <Group gap="md">
            <Anchor component={Link} to="/evaluations" fw={500} c="inherit" underline="hover">
              Evaluations
            </Anchor>
            <Anchor component={Link} to="/calls" fw={500} c="inherit" underline="hover">
              Calls
            </Anchor>
            <Anchor component={Link} to="/settings" fw={500} c="inherit" underline="hover">
              Settings
            </Anchor>
          </Group>
        </Group>
      </AppShell.Header>
      <AppShell.Main>
        <Container size="lg">
          <Outlet />
        </Container>
      </AppShell.Main>
    </AppShell>
  )
}

function NoSuchPage() {
  return (
    <Text>
      There is no page at this address.{' '}
      <Anchor component={Link} to="/">
        Go to the stories.
      </Anchor>
    </Text>
  )
}
