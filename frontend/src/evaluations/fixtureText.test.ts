import { expect, test } from 'vitest'

import { formatExpectation, formatProbe } from './fixtureText'

test('an expectation lists the predicates it sets', () => {
  expect(
    formatExpectation({
      after_message: 2,
      unit_brief_containing: 'must not name the ship',
    }),
  ).toBe('after message 2; unit brief containing must not name the ship')
  expect(formatExpectation({ assertion_linking: ['Mara', 'Elias'] })).toBe(
    'assertion linking Mara, Elias',
  )
  expect(formatExpectation({ min_entities: 4 })).toBe('min entities 4')
})

test('a probe names its question and the message it follows', () => {
  expect(formatProbe({ name: 'one_place', question: 'At least one entity is a place.' })).toBe(
    'one_place: At least one entity is a place.',
  )
  expect(
    formatProbe({ name: 'later', question: 'The ship is named.', after_message: 2 }),
  ).toBe('later: The ship is named. (after message 2)')
})
