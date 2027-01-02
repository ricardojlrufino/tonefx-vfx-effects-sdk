<p align="center">
  <img src="https://raw.githubusercontent.com/tonefx-hub/vfx-guitar-plugin-spec/main/assets/vfx-logo.webp" alt="VFX logo" width="420">
</p>

# ToneFX VFX Effects SDK

Write a guitar effect once in C, build it for several multi-effects pedals, hear it, install it and publish it on the
[ToneFX marketplace](https://tonefx-hub.com/), by hand or with an AI agent.

**Alpha.** Formats and commands may change. An effect is native code and pedals need unofficial firmware to load it:
flashing can brick a device and void its warranty. You do it at your own risk.

## Documentation

In this page:

- [Pedals](#pedals) it builds for
- [Get started quickly by using your Agent](#get-started-quickly-by-using-your-agent)
- [Start by hand](#start-by-hand): [toolchain](#toolchain), [workspace](#a-workspace), [commands](#commands)
- [Writing an effect](docs/authoring.md)
- [Publishing to ToneFX Hub](docs/publishing.md)
- [Porting effects to another pedal](docs/porting.md), and the firmware developer permission
- [Developing the SDK](DEVELOPING.md#developing-the-sdk)
- [Another pedal or firmware](DEVELOPING.md#another-pedal-or-firmware)

The contract behind it is the [VFX specification](https://github.com/tonefx-hub/vfx-guitar-plugin-spec), pinned in
`src/spec/`. Open effects made with it: [tonefx-vfx-oss-effects](https://github.com/ricardojlrufino/tonefx-vfx-oss-effects).

## Pedals

| Target | Pedal | Level | Proof |
|---|---|---|---|
| [`gp150`](docs/targets/gp150.md) | Valeton GP-150, GP-180 (firmware V1.1.1 with VFX) | full | build, emulator; several blocks on the GP-150 |
| [`gp200`](docs/targets/gp200.md) | Valeton GP-200, GP-200LT, GP-200JR | experimental, build only: the VFX firmware ran in an emulator, never on a pedal | build, emulator (also in the firmware's own code) |
| [`matribox2pro`](docs/targets/matribox2pro.md) | Sonicake Matribox II Pro running waveod | full | build, emulator only |
| [`vfx-arm64`](docs/targets/vfx-arm64.md) | waveOD on an aarch64 TV box (waveod-og) | full | build, aarch64 loader under qemu, bit for bit; the effects of tonefx-vfx-oss-effects load and run on the box |
| [`pocketmaster`](docs/targets/pocketmaster.md) | Sonicake Pocket Master (custom firmware) | experimental | build |
| [`gp50`](docs/targets/gp50.md) | Valeton GP-50 (V1.1.0 with VFX patch) | experimental | build, module emulator; installation restricted to empty slot 1 (MOD) |
| [`ampero-sharc`](docs/targets/ampero-sharc.md) | Hotone Ampero II Stage (V1.7.0) and Ampero II Stomp (V2.5.0), with a custom VFX firmware | experimental: never run on a pedal; compiled by CCES, selache (open) or, without them, a web service that gets the source | build, emulator (the firmware's own code, both DSP cores) |

## Get started quickly by using your Agent

Open your AI coding agent in an empty folder for your effects and paste:

```text
Read https://raw.githubusercontent.com/tonefx-hub/tonefx-vfx-effects-sdk/main/AGENT.md and follow it: install the
SDK and initialize a workspace here, then ask me which effect I want to build.
```

## Start by hand

```sh
python -m venv .toolchain/venv && . .toolchain/venv/bin/activate      # Windows: .toolchain\venv\Scripts\activate
pip install "tonefx-vfx-sdk[emu,preview] @ git+https://github.com/tonefx-hub/tonefx-vfx-effects-sdk"
vfx-sdk doctor
vfx-sdk init my-effects && cd my-effects
vfx-sdk new soft-drive --template drive
vfx-sdk build soft-drive && vfx-sdk test soft-drive
vfx-sdk preview soft-drive                             # an MP3 over a guitar clip
```

### Toolchain

| What | Needed for | How |
|---|---|---|
| Python 3.10+ | everything | python.org, or your system's package |
| Zig 0.14 | compiling, for every pedal and for this computer | installed by pip (`ziglang`); `$ZIG` overrides it |
| unicorn | `test`, and the DSP cost of a gp150 effect | extra `[emu]` |
| numpy, soundfile | `preview` | extra `[preview]` |
| mido, python-rtmidi | `install` (not on Windows: it uses the system's MIDI) | extra `[pedal]` (Linux also needs ALSA headers) |

**Where it all goes:** Python packages and the Zig compiler live in the virtual environment (suggested:
`.toolchain/venv`; in a checkout of the SDK, `python3 tools/toolchain.py` creates it). What Zig compiles once is cached in
your user's cache (`~/.cache/zig` on Linux), shared by all your projects. The marketplace sign-in is kept in
`~/.config/tonefx-vfx/`, so it never ends up in a project folder.

No ARM toolchain, no firmware image and no other repository is needed. `vfx-sdk doctor` says what is missing.
Developed and tested on Linux; Windows and macOS are not verified yet.

### A workspace

`vfx-sdk init` creates:

```
vfx-sdk.json     {"effects": "effects", "dist": "dist", "build": "build"}; "prebuild" may name a Python script
AGENT.md         the guide for AI agents (CLAUDE.md points to it)
effects/<name>/  manifest.json, effect.c, and optionally test.json, publish.json, cover.webp
```

`dist/<name>.vfx` is the file a pedal's installer reads; it holds one build per pedal.

### Commands

| Command | What it does |
|---|---|
| `doctor` | what is installed and what is missing |
| `init [folder]`, `new NAME --template T` | a workspace, an effect |
| `check [effect]` | the rules of a portable effect, run on this computer |
| `build [effect] [--target T]` | the `.vfx`; per pedal, the size or why it does not fit |
| `test [effect] [--target T]` | the pedal's emulator against this computer, bit for bit |
| `info FILE.vfx` | what a file holds |
| `preview EFFECT [--clip C] [--set KNOB=V]` | an MP3 over a guitar clip |
| `install EFFECT --slot N`, `install --list`, `install --restart` | a pedal over USB-MIDI (asks first) |
| `download`, `publish --target` | port a published effect to another pedal ([porting](docs/porting.md)) |
| `login`, `whoami`, `logout`, `publish`, `status`, `withdraw` | the marketplace ([publishing](docs/publishing.md)) |

Every command takes `--json`.

A `test.json` chooses which knobs move during `test`: `{"changes": {"100": {"Drive": 90}}, "blocks": 900}` (block
number to knob values). Without it every knob sweeps its range.

## License

[MIT](LICENSE); third-party parts in [NOTICE.md](NOTICE.md). Independent project, not affiliated with any manufacturer.
