import { describe, expect, test } from 'vitest'

import {
  callStatusLabel,
  filtersToSearchParams,
  formatDurationMs,
  formatMessageContent,
  formatTokensLine,
  parseCallFilters,
  selectedCallId,
} from './calls'

describe('callStatusLabel', () => {
  test('running plus interrupted', () => {
    expect(callStatusLabel('running', true)).toBe('interrupted')
  })

  test('running without interrupted', () => {
    expect(callStatusLabel('running', false)).toBe('running')
  })

  test('finished states', () => {
    expect(callStatusLabel('success', false)).toBe('success')
    expect(callStatusLabel('error', true)).toBe('error')
  })
})

describe('parseCallFilters and filtersToSearchParams', () => {
  test('reads known filters and keeps call separately', () => {
    const params = new URLSearchParams(
      'run_id=abc&kind=model_call&call=call-1&extra=ignored',
    )
    expect(parseCallFilters(params)).toEqual({ run_id: 'abc', kind: 'model_call' })
    expect(selectedCallId(params)).toBe('call-1')
  })

  test('writes filters back and preserves call', () => {
    const written = filtersToSearchParams(
      { run_id: 'abc', parent_call_id: 'parent-1' },
      { call: 'detail-9' },
    )
    expect(written.toString()).toBe('run_id=abc&parent_call_id=parent-1&call=detail-9')
    expect(parseCallFilters(written)).toEqual({
      run_id: 'abc',
      parent_call_id: 'parent-1',
    })
    expect(selectedCallId(written)).toBe('detail-9')
  })

  test('omits empty filter values', () => {
    const written = filtersToSearchParams({ run_id: 'x', workflow: '' })
    expect(written.has('workflow')).toBe(false)
    expect(written.get('run_id')).toBe('x')
  })
})

describe('formatMessageContent', () => {
  test('plain string is unchanged', () => {
    const raw = '<script>alert(1)</script>\n**bold**'
    expect(formatMessageContent(raw)).toBe(raw)
  })

  test('text blocks join with newlines', () => {
    expect(
      formatMessageContent([
        { type: 'text', text: 'line one' },
        { type: 'text', text: 'line two' },
      ]),
    ).toBe('line one\nline two')
  })

  test('non-text block is indented JSON', () => {
    const block = { type: 'image', url: 'https://example.com/x.png' }
    expect(formatMessageContent([block])).toBe(JSON.stringify(block, null, 2))
  })
})

describe('formatDurationMs', () => {
  test('milliseconds and seconds', () => {
    expect(formatDurationMs(null)).toBeNull()
    expect(formatDurationMs(450)).toBe('450 ms')
    expect(formatDurationMs(1500)).toBe('1.5 s')
  })
})

describe('formatTokensLine', () => {
  test('lists only numbers that are present', () => {
    expect(
      formatTokensLine({
        input: 100,
        output: null,
        reasoning: 5,
        cached_input: null,
        total: 105,
      }),
    ).toBe('in 100, reasoning 5, total 105')
  })

  test('null tokens object', () => {
    expect(formatTokensLine(null)).toBeNull()
  })
})
