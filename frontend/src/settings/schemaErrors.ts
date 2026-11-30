import type { SchemaError } from '../api/client'

const PREFIX = 'Value error, '

function schemaMessage(msg: string): string {
  return msg.startsWith(PREFIX) ? msg.slice(PREFIX.length) : msg
}

/** The last string segment of a validation location, when it names a body field. */
export function fieldNameFromLoc(loc: readonly (string | number)[]): string | null {
  const parts = loc.filter((part): part is string => typeof part === 'string')
  if (parts.length === 0) return null
  const bodyIndex = parts.indexOf('body')
  if (bodyIndex >= 0 && bodyIndex < parts.length - 1) {
    return parts[parts.length - 1] ?? null
  }
  if (parts[0] === 'path') return null
  return parts[parts.length - 1] ?? null
}

/** Map a `400` schema error list to form field messages. */
export function fieldErrorsFromSchema(detail: readonly SchemaError[]): Record<string, string> {
  const errors: Record<string, string> = {}
  for (const item of detail) {
    const field = fieldNameFromLoc(item.loc)
    if (!field) continue
    const message = schemaMessage(item.msg)
    errors[field] = errors[field] ? `${errors[field]} ${message}` : message
  }
  return errors
}