import { Anchor, Group, Stack, Title } from '@mantine/core'
import { Link, Outlet, useMatch } from 'react-router'

const LINKS = [
  { to: '/evaluations', label: 'History' },
  { to: '/evaluations/run', label: 'Run' },
  { to: '/evaluations/fixtures', label: 'Fixtures' },
  { to: '/evaluations/sets', label: 'Sets' },
] as const

export function EvaluationsLayout() {
  return (
    <Stack gap="lg">
      <Stack gap="sm">
        <Title order={2}>Evaluations</Title>
        <Group gap="md">
          {LINKS.map((link) => (
            <EvaluationsLink key={link.to} to={link.to} label={link.label} />
          ))}
        </Group>
      </Stack>
      <Outlet />
    </Stack>
  )
}

function EvaluationsLink({ to, label }: { to: string; label: string }) {
  const match = useMatch({ path: to, end: true })
  return (
    <Anchor
      component={Link}
      to={to}
      fw={match ? 700 : 500}
      underline={match ? 'always' : 'hover'}
      aria-current={match ? 'page' : undefined}
    >
      {label}
    </Anchor>
  )
}
