/**
 * Runs `run` at most once at a time. Calls while a run is in flight are
 * remembered and exactly one more run happens when it settles.
 */
export function createCoalescedRunner(run: () => Promise<void>): () => void {
  let running = false
  let pending = false

  return () => {
    if (running) {
      pending = true
      return
    }
    running = true
    void (async () => {
      try {
        do {
          pending = false
          await run()
        } while (pending)
      } finally {
        running = false
      }
    })()
  }
}