import { afterEach, describe, expect, test } from "bun:test"
import { writeFileSync } from "node:fs"
import { testRender } from "@opentui/solid"
import { App } from "./app"
import { createChat } from "./chat"
import { ICONS } from "./components/composer"
import { createVoiceController, resolveAstaCommand } from "./voice-input"

function fakeMcpScript(opts?: { crashAfterInit?: boolean; transcript?: string }) {
  const transcript = opts?.transcript ?? "hello from voice"
  return [
    "node",
    "-e",
    `
    const fs = require('fs');
    let buf = '';
    process.stdin.on('data', chunk => {
      buf += chunk.toString();
      let idx;
      while ((idx = buf.indexOf('\\n')) !== -1) {
        const line = buf.slice(0, idx).trim();
        buf = buf.slice(idx + 1);
        if (!line) continue;
        const msg = JSON.parse(line);
        if (msg.method === 'initialize') {
          process.stdout.write(JSON.stringify({ jsonrpc: '2.0', id: msg.id, result: { protocolVersion: '2024-11-05', capabilities: {}, serverInfo: { name: 'astra-voice', version: '1.1.0' } } }) + '\\n');
          ${opts?.crashAfterInit ? "setTimeout(() => process.exit(1), 80);" : ""}
        } else if (msg.method === 'tools/call') {
          const ok = fs.existsSync(msg.params.arguments.audio_path);
          process.stdout.write(JSON.stringify({ jsonrpc: '2.0', id: msg.id, result: { content: [{ type: 'text', text: JSON.stringify({ ok, text: ${JSON.stringify(transcript)} }) }] } }) + '\\n');
        }
      }
    });
    `,
  ]
}

function fakeRecorderCmd(wavPath: string) {
  // Write a valid 44-byte WAV header + 100 bytes of PCM, then sleep until killed.
  const header = Buffer.alloc(144)
  header.write("RIFF", 0)
  header.writeUInt32LE(136, 4)
  header.write("WAVE", 8)
  header.write("fmt ", 12)
  header.writeUInt32LE(16, 16)
  header.writeUInt16LE(1, 20)
  header.writeUInt16LE(1, 22)
  header.writeUInt32LE(16000, 24)
  header.writeUInt32LE(32000, 28)
  header.writeUInt16LE(2, 32)
  header.writeUInt16LE(16, 34)
  header.write("data", 36)
  header.writeUInt32LE(100, 40)
  writeFileSync(wavPath, header)
  return { cmd: "sleep", args: ["30"] }
}

describe("voice-input", () => {
  const prevReduce = process.env.SPIDY_REDUCE_MOTION
  const prevAuto = process.env.SPIDY_VOICE_AUTOSEND

  afterEach(() => {
    if (prevReduce === undefined) delete process.env.SPIDY_REDUCE_MOTION
    else process.env.SPIDY_REDUCE_MOTION = prevReduce
    if (prevAuto === undefined) delete process.env.SPIDY_VOICE_AUTOSEND
    else process.env.SPIDY_VOICE_AUTOSEND = prevAuto
  })

  test("discovers astra-voice server command", () => {
    const cmd = resolveAstaCommand()
    expect(cmd).not.toBeNull()
    expect(cmd!.join(" ")).toContain("astra-voice")
  })

  test("toggle start -> stop inserts transcript by default (0) and auto-sends when SPIDY_VOICE_AUTOSEND=1", async () => {
    const got: Array<{ text: string; auto: boolean }> = []
    delete process.env.SPIDY_VOICE_AUTOSEND
    const vc = createVoiceController({
      mcpCommand: fakeMcpScript({ transcript: "open youtube" }),
      recorderCmd: fakeRecorderCmd,
      onTranscript: (text, auto) => got.push({ text, auto }),
    })

    vc.toggle()
    await Bun.sleep(150)
    expect(vc.state()).toBe("recording")

    vc.toggle()
    await Bun.sleep(250)
    expect(vc.state()).toBe("idle")
    expect(got).toEqual([{ text: "open youtube", auto: false }])

    process.env.SPIDY_VOICE_AUTOSEND = "1"
    vc.toggle()
    await Bun.sleep(150)
    vc.toggle()
    await Bun.sleep(250)
    expect(got[1]).toEqual({ text: "open youtube", auto: true })
    vc.dispose()
  })

  test("empty transcript sets no speech detected error", async () => {
    const vc = createVoiceController({
      mcpCommand: fakeMcpScript({ transcript: "   " }),
      recorderCmd: fakeRecorderCmd,
      onTranscript: () => {},
    })
    vc.toggle()
    await Bun.sleep(150)
    vc.toggle()
    await Bun.sleep(250)
    expect(vc.state()).toBe("error")
    expect(vc.errorMsg()).toBe("no speech detected")
    vc.dispose()
  })

  test("appending transcript in Composer works at 120x30 and 40x12", async () => {
    const { createSignal } = await import("solid-js")
    const { Composer } = await import("./components/composer")
    const { theme } = await import("./theme")

    for (const [w, h] of [[120, 30], [40, 12]] as const) {
      const [inject, setInject] = createSignal<{ id: number; text: string; append?: boolean } | null>(null)
      const setup = await testRender(() => (
        <Composer
          accent={theme()}
          commands={[]}
          streaming={false}
          mode="agent"
          model="nemotron-3-ultra"
          provider="nim"
          active={true}
          width={w >= 70 ? Math.min(w - 4, Math.round(w * 0.7)) : Math.max(20, w - 2)}
          placement="below"
          focusSignal={0}
          inject={inject()}
          onSend={() => {}}
          onStop={() => {}}
          onCommand={() => {}}
          onToggleMode={() => {}}
          onModel={() => {}}
          attachments={[]}
          onAttach={() => {}}
          onRemoveAttachment={() => {}}
          onPicker={() => {}}
          onPasteClipboard={async () => null}
          suggestPaths={async () => []}
        />
      ), { width: w, height: h })

      setInject({ id: 1, text: "hello world", append: true })
      await setup.renderOnce()
      expect(setup.captureCharFrame()).toContain("hello world")

      setInject({ id: 2, text: "next part", append: true })
      await setup.renderOnce()
      expect(setup.captureCharFrame()).toContain("hello world next part")
      setup.renderer.destroy()
    }
  })

  test("cancel discards audio and returns to idle", async () => {
    const got: string[] = []
    const vc = createVoiceController({
      mcpCommand: fakeMcpScript(),
      recorderCmd: fakeRecorderCmd,
      onTranscript: (t) => got.push(t),
    })
    vc.toggle()
    await Bun.sleep(120)
    expect(vc.state()).toBe("recording")
    vc.cancel()
    expect(vc.state()).toBe("idle")
    expect(got).toEqual([])
    vc.dispose()
  })

  test("killing asta mid-recording transitions cleanly to error", async () => {
    const vc = createVoiceController({
      mcpCommand: fakeMcpScript({ crashAfterInit: true }),
      recorderCmd: fakeRecorderCmd,
      onTranscript: () => {},
    })
    vc.toggle()
    await Bun.sleep(200)
    expect(vc.state()).toBe("error")
    expect(vc.errorMsg()).toContain("asta")
    vc.dispose()
  })

  test("responsive chat bar renders icon-only mic button across 120x30, 80x24, 60x20, 40x12 and SPIDY_ICONS=plain", async () => {
    delete process.env.SPIDY_REDUCE_MOTION
    delete process.env.SPIDY_ICONS
    const chat = createChat({ health: async () => ({ status: "ok", app: "spidy" }) } as never)
    const setup = await testRender(() => <App chat={chat} />, { width: 120, height: 30 })

    await setup.renderOnce()
    const wideFrame = setup.captureCharFrame()
    expect(wideFrame).toContain(` ${ICONS.mic} `)
    expect(wideFrame).not.toContain("[◉ mic]")
    expect(wideFrame).not.toContain("◉")

    setup.resize(80, 24)
    await setup.renderOnce()
    expect(setup.captureCharFrame()).toContain(` ${ICONS.mic} `)

    setup.resize(60, 20)
    await setup.renderOnce()
    const medFrame = setup.captureCharFrame()
    expect(medFrame).toContain(` ${ICONS.mic} `)
    expect(medFrame).not.toContain("no model ⌄")

    setup.resize(40, 12)
    await setup.renderOnce()
    expect(setup.captureCharFrame()).toContain(` ${ICONS.mic} `)

    setup.resize(60, 7)
    await setup.renderOnce()
    const floatFrame = setup.captureCharFrame()
    expect(floatFrame).toContain(` ${ICONS.mic} `)
    expect(floatFrame).toContain(` ${ICONS.send} `)
    expect(floatFrame).toContain("spidy ●")
    expect(floatFrame).toContain("· ctx 0")
    expect(floatFrame).not.toContain("╭")

    setup.resize(30, 8)
    await setup.renderOnce()
    const tinyWideFrame = setup.captureCharFrame()
    expect(tinyWideFrame).toContain(` ${ICONS.mic} `)
    expect(tinyWideFrame).toContain(` ${ICONS.send} `)
    expect(tinyWideFrame).toContain("> ")

    setup.resize(20, 8)
    await setup.renderOnce()
    const micOnlyFrame = setup.captureCharFrame()
    expect(micOnlyFrame).toContain(` ${ICONS.mic} `)
    expect(micOnlyFrame).not.toContain(` ${ICONS.send} `)

    setup.resize(14, 8)
    await setup.renderOnce()
    const noBtnFrame = setup.captureCharFrame()
    expect(noBtnFrame).not.toContain(ICONS.mic)
    expect(noBtnFrame).not.toContain(ICONS.send)

    process.env.SPIDY_ICONS = "plain"
    setup.resize(80, 24)
    await setup.renderOnce()
    expect(setup.captureCharFrame()).toContain(` ${ICONS.micPlain} `)
    delete process.env.SPIDY_ICONS

    setup.renderer.destroy()
  })
})
