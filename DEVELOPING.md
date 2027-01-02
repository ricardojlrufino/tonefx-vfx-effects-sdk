# Developing the ToneFX VFX Effects SDK

To write effects, see the [README](README.md).

## Developing the SDK

```sh
git clone https://github.com/tonefx-hub/tonefx-vfx-effects-sdk && cd tonefx-vfx-effects-sdk
python3 tools/toolchain.py                              # venv with the compiler in .toolchain/venv
. .toolchain/venv/bin/activate && pytest
python tools/sync_spec.py ../vfx-guitar-plugin-spec     # refresh the pinned specification
```

To publish a version, follow [RELEASING.md](RELEASING.md). What changed in each one is in [CHANGELOG.md](CHANGELOG.md).

## Another pedal or firmware

Is your pedal not in the list? VFX is open to any firmware that can load an effect. The
[VFX Guitar Plugin Specification](https://github.com/tonefx-hub/vfx-guitar-plugin-spec) is the contract, and it has
what you need to add it, by hand or with an AI agent:

1. Read its [LESSONS.md](https://github.com/tonefx-hub/vfx-guitar-plugin-spec/blob/main/LESSONS.md) and follow its
   [AGENT.md](https://github.com/tonefx-hub/vfx-guitar-plugin-spec/blob/main/AGENT.md), the order of work for adding
   VFX to a firmware ([what the firmware must do](https://github.com/tonefx-hub/vfx-guitar-plugin-spec/blob/main/spec/10-firmware.md)).
   Have the original firmware and a way to recover the pedal before the first write.
2. Describe the pedal as a target ([target profile](https://github.com/tonefx-hub/vfx-guitar-plugin-spec/blob/main/spec/09-target-profile.md)):
   a folder `src/targets/<id>/` here, with `target.json`, the packer (`pack.py`) and the adapter it compiles.
   `vfx-sdk build` finds it; [`src/targets/pocketmaster/`](src/targets/pocketmaster/) is the smallest example.
3. **As soon as an installed effect is validated on the pedal** (written by the transport, listed by `0x1003`, present in its
   block after a restart, processing audio), add the target to this SDK. This is mandatory, and an agent does it without
   waiting to be asked: get the SDK as in [Developing the SDK](#developing-the-sdk) (an existing checkout serves; keep its
   uncommitted work), create a branch `target-<id>` and make these changes.

| Change in the SDK | What | When |
|---|---|---|
| `src/targets/<id>/` | `target.json`, the packer, and the adapter and runtime if the target has its own. `vfx-sdk build` finds the folder by itself | always |
| `pack.py` | defines `VFX_RATE_HZ` (the rate of `target.json`) when it compiles the effect, if the pedal has one fixed rate | always |
| `target.json`, `firmware[].proof` | the proof of each block, as it was obtained: `device` only for the blocks heard on the device | always |
| `src/cli.py` | `<id>` in the `--target` choices of `install`; in `NO_RESTART` if the firmware lacks `0x1002` | always |
| `docs/targets/<id>.md` and the pedal table in `README.md` | processor, rate, knobs, blocks, memory, limits, level and proof | always |
| `tests/test_<id>.py` | builds the templates that fit and checks the record; runs the emulator if there is one | always |
| `src/targets/<id>/emulator.py`; `RUNNERS` and `EMULATED` in `src/test.py` | compares the built effect with this computer, bit for bit | when an emulator can run without the manufacturer's firmware |
| `src/spec/` | never edited by hand: change the specification, commit it, then `python tools/sync_spec.py PATH_TO_SPEC` | when the target needed a change there |

It is done when:

- `pytest` passes, including the targets that were already there;
- `vfx-sdk build` makes a `.vfx` for `<id>` from an effect whose manifest lists it, with the same container as the one validated on the device
  for the same sources and manifest;
- `vfx-sdk test` passes for `<id>`, or reports it as skipped because it has no emulator;
- `vfx-sdk install --target <id> --list` reads the pedal's slots.

Adding the target to the local checkout is automatic; pushing it or opening a pull request needs the owner's authorization.

A target must not carry the manufacturer's firmware, code or tables. Pull requests are welcome.
