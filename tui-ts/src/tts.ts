/** Single-instance TTS playback.
 *
 * Spoken replies are streamed sentence by sentence. Sentences queue up and play
 * one after another, but a newer turn (or TTS toggle off) stops the current
 * player immediately instead of letting several mpv processes talk at once.
 */

export interface TtsPlayerHandle {
  readonly exited: Promise<number>
  kill(): void
}

export class TtsPlayer {
  private chain: Promise<void> = Promise.resolve()
  private generation = 0
  private active: TtsPlayerHandle | undefined
  private controller: AbortController | undefined

  constructor(
    private readonly synthesize: (text: string, signal?: AbortSignal) => Promise<Uint8Array>,
    private readonly write: (path: string, data: Uint8Array) => void,
    private readonly spawn: (path: string) => TtsPlayerHandle,
    private readonly tempPath: () => string,
  ) {}

  /** Stop the current player, cancel any synthesis in flight, and drop queued speech. */
  stop(): void {
    this.generation += 1
    this.controller?.abort()
    this.controller = undefined
    const active = this.active
    this.active = undefined
    active?.kill()
  }

  /** Queue a sentence. Resolves when it finishes or is superseded. */
  enqueue(text: string): Promise<void> {
    if (!text.trim()) return Promise.resolve()
    const generation = this.generation
    this.chain = this.chain.then(() => this.play(text, generation))
    return this.chain
  }

  private async play(text: string, generation: number): Promise<void> {
    if (generation !== this.generation) return
    const controller = new AbortController()
    this.controller = controller
    let player: TtsPlayerHandle | undefined
    try {
      const data = await this.synthesize(text, controller.signal)
      if (generation !== this.generation) return
      const path = this.tempPath()
      this.write(path, data)
      player = this.spawn(path)
      this.active = player
      await player.exited
    } catch {
      // Voice is optional; the written reply is already in the transcript.
    } finally {
      if (this.active === player) this.active = undefined
      if (this.controller === controller) this.controller = undefined
    }
  }
}
