// What a scene run's stream means for the panel. The hook applies these
// events; this file does not talk to the network.

export const SCENE_STEPS = ['outline', 'draft', 'critique', 'rewrite', 'apply'] as const

export type SceneStepName = (typeof SCENE_STEPS)[number]

export type SceneFollow = {
  step: SceneStepName | null
  /** The unit the latest step is writing. Empty until a step names one. */
  stepUnitId: string
  dropped: number
  /** Set when apply finishes. Null until then, including a scene with no rewrites. */
  rewritten: number | null
  skipped: number | null
  error: string | null
  ended: 'done' | 'cancelled' | 'error' | null
}

export function emptyFollow(): SceneFollow {
  return {
    step: null,
    stepUnitId: '',
    dropped: 0,
    rewritten: null,
    skipped: null,
    error: null,
    ended: null,
  }
}

const STEP_LABEL: Record<SceneStepName, string> = {
  outline: 'Outline',
  draft: 'Draft',
  critique: 'Critique',
  rewrite: 'Rewrite',
  apply: 'Apply',
}

export function stepLabel(step: SceneStepName, sectionTitle?: string): string {
  if (sectionTitle) return `${STEP_LABEL[step]}: ${sectionTitle}`
  return STEP_LABEL[step]
}

export function applySceneEvent(follow: SceneFollow, type: string, data: unknown): SceneFollow {
  if (type === 'step') return applyStep(follow, data)
  if (type === 'error') {
    const message = textField(data, 'message')
    return { ...follow, error: message || 'The scene run failed.', ended: 'error' }
  }
  if (type === 'done') return { ...follow, ended: 'done' }
  if (type === 'cancelled') return { ...follow, ended: 'cancelled' }
  return follow
}

/** The lines under the unit once the run has ended. Empty while it is going. */
export function sceneOutcomeLines(follow: SceneFollow): string[] {
  if (follow.ended === 'error') return [follow.error || 'The scene run failed.']
  if (follow.ended === 'cancelled') return ['Stopped.']
  if (follow.ended !== 'done') return []
  const lines: string[] = []
  if (follow.skipped != null && follow.skipped > 0) {
    lines.push(`Rewrote ${follow.rewritten ?? 0}. Skipped ${follow.skipped}.`)
  }
  if (follow.dropped > 0) {
    lines.push(`Set aside ${follow.dropped}.`)
  }
  return lines
}

function applyStep(follow: SceneFollow, data: unknown): SceneFollow {
  if (!isRecord(data)) return follow
  const name = data.name
  const status = data.status
  if (!isStep(name) || (status !== 'started' && status !== 'finished')) return follow
  const unitId = typeof data.unit_id === 'string' ? data.unit_id : follow.stepUnitId
  let next: SceneFollow = { ...follow, step: name, stepUnitId: unitId }
  if (name === 'critique' && status === 'finished') {
    const dropped = typeof data.dropped === 'number' ? data.dropped : 0
    next = { ...next, dropped: follow.dropped + dropped }
  }
  if (name === 'apply' && status === 'finished') {
    const rewritten = typeof data.rewritten === 'number' ? data.rewritten : 0
    const skipped = typeof data.skipped === 'number' ? data.skipped : 0
    next = {
      ...next,
      rewritten: (follow.rewritten ?? 0) + rewritten,
      skipped: (follow.skipped ?? 0) + skipped,
    }
  }
  return next
}

function isStep(value: unknown): value is SceneStepName {
  return typeof value === 'string' && (SCENE_STEPS as readonly string[]).includes(value)
}

function textField(data: unknown, key: string): string {
  if (!isRecord(data)) return ''
  const value = data[key]
  return typeof value === 'string' ? value : ''
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null
}
