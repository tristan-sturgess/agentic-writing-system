import { describe, expect, it } from 'vitest'

import { CONFIG_ID_PATTERN, configIdFromName, slugConfigName } from './configIdFromName'

describe('slugConfigName', () => {
  it('lowercases and turns spaces into hyphens', () => {
    expect(slugConfigName('My Draft Config')).toBe('my-draft-config')
  })

  it('collapses runs of separators', () => {
    expect(slugConfigName('a---b__c')).toBe('a-b__c')
  })

  it('trims leading and trailing separators', () => {
    expect(slugConfigName('---hello---')).toBe('hello')
  })

  it('uses a fallback when nothing usable remains', () => {
    expect(slugConfigName('!!!')).toBe('config')
    expect(slugConfigName('   ')).toBe('config')
  })

  it('caps length at 64 characters', () => {
    expect(slugConfigName('a'.repeat(100)).length).toBeLessThanOrEqual(64)
  })
})

describe('configIdFromName', () => {
  it('matches the id pattern', () => {
    expect(CONFIG_ID_PATTERN.test(configIdFromName('Hello', []))).toBe(true)
  })

  it('never returns reserved path ids', () => {
    expect(configIdFromName('nodes', [])).not.toBe('nodes')
    expect(configIdFromName('export', [])).not.toBe('export')
    expect(configIdFromName('import', [])).not.toBe('import')
  })

  it('adds a numeric suffix when the id is taken', () => {
    expect(configIdFromName('My Config', ['my-config'])).toBe('my-config-2')
    expect(configIdFromName('My Config', ['my-config', 'my-config-2'])).toBe('my-config-3')
  })

  it('fits the suffix inside 64 characters', () => {
    const long = 'x'.repeat(62)
    const id = configIdFromName(long, [long])
    expect(id.length).toBeLessThanOrEqual(64)
    expect(CONFIG_ID_PATTERN.test(id)).toBe(true)
  })

  it('names with only capitals and spaces become a slug then an id', () => {
    expect(configIdFromName('Fast Draft', [])).toBe('fast-draft')
  })
})