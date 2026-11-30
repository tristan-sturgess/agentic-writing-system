import { describe, expect, it } from 'vitest'

import { modelOptionsForSearch } from './modelOptions'

const SAMPLE = [
  { id: 'google/gemini-3.5-flash-lite', name: 'Google: Gemini 3.5 Flash Lite' },
  { id: 'anthropic/claude-sonnet-5', name: 'Anthropic: Claude Sonnet 5' },
  { id: 'openai/gpt-5.6-luna', name: 'OpenAI GPT 5.6 Luna' },
] as const

describe('modelOptionsForSearch', () => {
  it('finds by name and returns the bare id as value', () => {
    const options = modelOptionsForSearch(SAMPLE, 'flash lite', 50)
    expect(options).toHaveLength(1)
    expect(options[0]?.value).toBe('google/gemini-3.5-flash-lite')
    expect(options[0]?.name).toBe('Google: Gemini 3.5 Flash Lite')
  })

  it('finds by part of the id', () => {
    const options = modelOptionsForSearch(SAMPLE, 'gemini-3.5', 50)
    expect(options.map((row) => row.value)).toContain('google/gemini-3.5-flash-lite')
  })

  it('returns the first limit models on an empty search', () => {
    const many = Array.from({ length: 60 }, (_, index) => ({
      id: `vendor/model-${index}`,
      name: `Model ${index}`,
    }))
    const options = modelOptionsForSearch(many, '', 50)
    expect(options).toHaveLength(50)
    expect(options[0]?.value).toBe('vendor/model-0')
    expect(options[49]?.value).toBe('vendor/model-49')
  })

  it('holds the limit when more models match', () => {
    const many = Array.from({ length: 80 }, (_, index) => ({
      id: `vendor/model-${index}`,
      name: `Flash family ${index}`,
    }))
    const options = modelOptionsForSearch(many, 'flash', 10)
    expect(options).toHaveLength(10)
  })
})