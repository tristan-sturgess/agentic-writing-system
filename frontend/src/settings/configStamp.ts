import type { ConfigView } from '../api/client'

/** Bumps when the stored config row changes, so the form can remount. */
export function configStamp(config: ConfigView): string {
  return [
    config.id,
    config.name,
    config.model,
    config.temperature,
    config.reasoning_effort,
    config.max_tokens,
    config.system_prompt_prefix,
  ].join('\0')
}