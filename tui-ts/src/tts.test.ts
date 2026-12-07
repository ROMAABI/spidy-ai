import { describe, expect, test } from "bun:test"
import { TtsPlayer, type TtsPlayerHandle } from "./tts"

function fakeHandle() {
  let finish!: (code: number) => void
  let killed = 0
  const handle: TtsPlayerHandle = {
    exited: new Promise<number>((resolve) => {
      finish = resolve
    }),
    kill() {
      killed += 1
      finish(1)
    },
  }
  return { handle, finish: () => finish(0), get killed() { return killed } }
}

function setup() {
  const spawned: string[] = []
  const spoken: string[] = []
  const handles: ReturnType<typeof fakeHandle>[] = []
  const signals: AbortSignal[] = []
  const player = new TtsPlayer(
    async (text, signal) => {
      signals.push(signal!)
      return new TextEncoder().encode(text)
    },
    (_path, data) => spoken.push(new TextDecoder().decode(data)),
    (path) => {
      spawned.push(path)
      const handle = fakeHandle()
      handles.push(handle)
      return handle.handle
    },
    () => `tts-${spawned.length}.mp3`,
  )
  return { player, spawned, spoken, handles, signals }
}

describe("TtsPlayer", () => {
  test("queued sentences play one at a time", async () => {
    const { player, spawned, handles } = setup()
    const first = player.enqueue("one.")
    const second = player.enqueue("two.")

    await Bun.sleep(10)
    expect(spawned.length).toBe(1)
    handles[0]!.finish()
    await first

    await Bun.sleep(10)
    expect(spawned.length).toBe(2)
    handles[1]!.finish()
    await second
    expect(spawned.length).toBe(2)
  })

  test("stop kills the current player and drops queued speech", async () => {
    const { player, spawned, handles } = setup()
    const first = player.enqueue("one.")
    const second = player.enqueue("two.")
    await Bun.sleep(10)
    expect(spawned.length).toBe(1)

    player.stop()
    expect(handles[0]!.killed).toBe(1)
    await Promise.all([first, second])
    await Bun.sleep(10)
    expect(spawned.length).toBe(1)
  })

  test("a new turn aborts stale synthesis and only the fresh sentence speaks", async () => {
    const { player, spawned, spoken, signals, handles } = setup()
    const stale = player.enqueue("old.")
    player.stop()

    const fresh = player.enqueue("new.")
    await Bun.sleep(10)
    expect(spawned.length).toBe(1)
    handles[0]!.finish()
    await Promise.all([stale, fresh])
    expect(spoken).toEqual(["new."])
    // The stale sentence never reached synthesis: generation checking stopped it.
    expect(signals.length).toBe(1)
  })
})
