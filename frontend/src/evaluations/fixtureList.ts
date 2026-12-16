import { describeFailure, type Fixture } from '../api/client'

export type FixtureChoice = {
  id: string
  title: string
  version: number
  workflow: string
}

export function latestFixtures(fixtures: Fixture[]): FixtureChoice[] {
  const byId = new Map<string, Fixture>()
  for (const fixture of fixtures) {
    const current = byId.get(fixture.fixture_id)
    if (current == null || fixture.version > current.version) {
      byId.set(fixture.fixture_id, fixture)
    }
  }
  return [...byId.values()]
    .sort((left, right) => left.title.localeCompare(right.title))
    .map((fixture) => ({
      id: fixture.fixture_id,
      title: fixture.title,
      version: fixture.version,
      workflow: fixture.workflow,
    }))
}

/** Every stored version of one fixture, newest first. */
export function versionsOf(fixtures: Fixture[], fixtureId: string): Fixture[] {
  return fixtures
    .filter((fixture) => fixture.fixture_id === fixtureId)
    .sort((left, right) => right.version - left.version)
}

export function fixtureLabel(id: string | null, choices: FixtureChoice[]): string {
  if (id == null || id === '') return 'none'
  return choices.find((choice) => choice.id === id)?.title ?? id
}

export function failureMessage(err: unknown): string {
  const error = err instanceof Error ? err : new Error(String(err))
  return describeFailure(error)
}
