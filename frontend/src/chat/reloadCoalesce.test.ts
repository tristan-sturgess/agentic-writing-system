import { describe, expect, it, vi } from 'vitest'

import { createCoalescedRunner } from './reloadCoalesce'

describe('createCoalescedRunner', () => {
  it('runs one more time when called while busy', async () => {
    let count = 0
  const deferrals: Array<() => void> = []
    const run = vi.fn(() => {
      count += 1
      return new Promise<void>((resolve) => {
        if (count === 1) deferrals.push(resolve)
        else resolve()
      })
    })
    const schedule = createCoalescedRunner(run)
    schedule()
    schedule()
    schedule()
    expect(run).toHaveBeenCalledTimes(1)
    deferrals[0]()
    await vi.waitFor(() => expect(run).toHaveBeenCalledTimes(2))
  })
})