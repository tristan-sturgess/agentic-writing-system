import type { Expectation, ProbeQuestion } from '../api/client'

const EXPECTATION_LABELS = {
  after_message: 'after message',
  entity_named: 'entity named',
  min_entities: 'min entities',
  min_assertions: 'min assertions',
  min_events: 'min events',
  min_arcs: 'min arcs',
  min_units: 'min units',
  leaf_depicts: 'leaf depicts',
  unit_brief_containing: 'unit brief containing',
  assertion_linking: 'assertion linking',
  property_entity: 'property entity',
  property_containing: 'property containing',
  event_titled: 'event titled',
  arc_titled: 'arc titled',
} satisfies Record<keyof Expectation, string>

export function formatExpectation(expectation: Expectation): string {
  const parts: string[] = []
  for (const key of Object.keys(EXPECTATION_LABELS) as (keyof Expectation)[]) {
    const value = expectation[key]
    if (value == null) continue
    if (Array.isArray(value)) {
      if (value.length === 0) continue
      parts.push(`${EXPECTATION_LABELS[key]} ${value.join(', ')}`)
    } else {
      parts.push(`${EXPECTATION_LABELS[key]} ${value}`)
    }
  }
  return parts.join('; ')
}

export function formatProbe(probe: ProbeQuestion): string {
  const after =
    probe.after_message == null ? '' : ` (after message ${probe.after_message})`
  return `${probe.name}: ${probe.question}${after}`
}
