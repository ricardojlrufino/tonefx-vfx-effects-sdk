# Changelog

What changed for who writes effects, newest first. How a version is made: [RELEASING.md](RELEASING.md).
The SDK is alpha: before 1.0.0 a minor version may change what an effect or a workspace needs, and says so here.

## [Unreleased]

## [0.2.0] - 2027-01-02

### Added

- `VFX_RATE(r)` in `vfx_effect.h`: the sample rate as a constant in a pedal's build, so coefficients that depend only on the rate
  are computed by the compiler. On this computer it is the rate given to `init`. See
  [the sample rate, at no cost](docs/authoring.md#the-sample-rate-at-no-cost).
- This changelog and the release guide.

### Changed

- matribox2pro: effects are compiled with the pedal's rate, as on the other pedals, so `VFX_RATE()` is a constant there too.

### Compatibility

- Existing effects need no change, and the ones that do not use `VFX_RATE()` build to the same binaries.
- An effect that uses `VFX_RATE()` needs SDK 0.2.0 or later to build. The `.vfx` it makes needs nothing new on the pedal.
- An effect that already defines a macro named `VFX_RATE` must rename it.

## 0.1.0 - 2026-12-13 to 2026-12-31

Before the first numbered release, installed from `main`.

- Targets: gp150, matribox2pro, pocketmaster; experimental gp50 and gp200; vfx-arm64 and vfx-x86_64.
- Commands to create, check, build, test, preview, install, download and publish an effect.
- A Lab template for every block.

[Unreleased]: https://github.com/tonefx-hub/tonefx-vfx-effects-sdk/compare/v0.2.0...HEAD
[0.2.0]: https://github.com/tonefx-hub/tonefx-vfx-effects-sdk/releases/tag/v0.2.0
