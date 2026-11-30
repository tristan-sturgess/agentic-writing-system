/** Id the settings screen mints for a new config from the name the writer gives. */

const RESERVED = new Set(['nodes', 'export', 'import'])

/** The rule in the API schema and the model-configuration doc. */
export const CONFIG_ID_PATTERN = /^[a-z0-9][a-z0-9_-]{0,63}$/

/**
 * Turn a display name into the base of a config id before uniqueness and
 * reserved-id checks.
 */
export function slugConfigName(name: string): string {
  let slug = name
    .toLowerCase()
    .replace(/[^a-z0-9_-]+/g, '-')
    .replace(/-+/g, '-')
    .replace(/^-+|-+$/g, '')
  if (!slug || !/^[a-z0-9]/.test(slug)) slug = 'config'
  if (slug.length > 64) {
    slug = slug.slice(0, 64).replace(/-+$/g, '')
    if (!slug || !/^[a-z0-9]/.test(slug)) slug = 'config'
  }
  return slug
}

function withNumericSuffix(base: string, n: number): string {
  const suffix = `-${n}`
  const room = 64 - suffix.length
  let stem = base.slice(0, room).replace(/-+$/g, '')
  if (!stem || !/^[a-z0-9]/.test(stem)) {
    stem = 'config'.slice(0, room)
  }
  return `${stem}${suffix}`
}

/**
 * Mint an id from `name` that is not in `taken` and never equals a reserved
 * path segment. The suffix `-2`, `-3`, … is added when needed and still fits
 * in 64 characters.
 */
export function configIdFromName(name: string, taken: Iterable<string>): string {
  const takenSet = new Set(taken)
  const base = slugConfigName(name)

  const tryId = (id: string): string | null => {
    if (RESERVED.has(id)) return null
    if (takenSet.has(id)) return null
    if (!CONFIG_ID_PATTERN.test(id)) return null
    return id
  }

  const direct = tryId(base)
  if (direct) return direct

  for (let n = 2; n < 10_000; n += 1) {
    const candidate = tryId(withNumericSuffix(base, n))
    if (candidate) return candidate
  }
  throw new Error('Could not mint a config id from that name.')
}