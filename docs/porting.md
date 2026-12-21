# Porting effects to another pedal

**Porting** means taking an effect that already exists and making it work on another pedal. Say you like a distortion
published for the Valeton GP-150, but you play a GP-50: you can prepare that same effect for your pedal
and send it to the [marketplace](https://tonefx-hub.com/), so that other GP-50 owners can use it too.

You do it with the `vfx-sdk` tool, in a terminal ([how to install it](../README.md#start-by-hand), or ask an AI agent to
do it with you). In short:

1. **Download** the effect's source code.
2. **Say which pedal** you want it for, and build it.
3. **Try it** on the pedal.
4. **Send it** for review. It appears on the marketplace after an administrator approves it.

Only **open source** effects can be ported: the source of a closed one is read by its author and the administrator only.

### Did you have to change the code?

Often the effect works as it is. Sometimes it needs changes, for example to use less memory on a smaller pedal. This
decides whose work it is:

- **No, the code is untouched: it is a port.** It is still the original author's effect, now also available for your
  pedal. Their name and price stay, and the store says that you ported it.
- **Yes, you changed the code: it is a derived effect.** It becomes a new publication in your name, because you now
  answer for how it works. The store shows that it is based on the original.

Changing only `manifest.json`, the file that lists the pedals and their settings, is not changing the code.

## Who can port what

| I want to... | Open source effect | Closed effect |
|---|---|---|
| download the code and try it on my pedal | anybody, no account needed | nobody else |
| publish a port (code untouched) | with `publish` or `fwdev` | nobody else |
| publish a derived effect (code changed) | `publish` in the Community; "Verified" for a new Verified one | not allowed |

The permissions:

- **`publish`** is for effect creators: it lets you publish in the Community, ask for verification and send ports.
- **Verified** lets you send new effects straight to review for the Verified channel.
- **`fwdev`** (firmware developer) is for those who bring effects to a pedal's firmware: it installs every effect without
  paying and sends ports of the open-source ones. It does not read closed source.

### How to ask for a permission

Both are granted by an administrator of the marketplace. Sign in to the [marketplace](https://tonefx-hub.com/) once, then
fill in the [access request form](https://docs.google.com/forms/d/e/1FAIpQLScRk7-xVjxAeekBJ8D6Gdb7USrtr6yRlr69BtePMLcCAKpWOQ/viewform)
("Solicitar Acesso"). The answer is not automatic: an administrator reads it and turns the permission on.

`vfx-sdk whoami --json` shows what you have. A permission can be revoked, and with it what you installed without paying.

## A port

```sh
vfx-sdk login                                 # not needed to download
vfx-sdk download                              # what can be ported
vfx-sdk download ds1-1a2b3c --name ds1        # into effects/ds1
# add the pedal to "targets" in effects/ds1/manifest.json
vfx-sdk build ds1 --target gp50
vfx-sdk install ds1 --target gp50 --slot N      # listen on the pedal
vfx-sdk publish ds1 --target gp50 --tested-on-device
```

The source must stay byte for byte. Adapt only the manifest, per pedal:

```json
"targets": { "gp150": {}, "gp50": { "blocks": ["pre"] } }
```

`blocks` picks the pedal's block when it has none with the effect's kind; `params` may lower a knob's maximum or hide the
last ones, and `name` shortens a name the pedal cannot show. The author, the price, the licence, the description and the
other builds do not change. Only an administrator publishes a port.

A newer version by the author replaces the listing **without** the ports: download it and port again.

## When the code has to change

```sh
# change effect.c, and give it a new "id" in manifest.json
vfx-sdk preview ds1 --target gp50                 # this build is the one sent
vfx-sdk publish ds1 --derived --target gp50 --description "..."
```

It is published like any effect of yours (Community by default, `--channel verified` for review), with `derivedFrom`
pointing to the original. Only from an open
source. The licence is the original's unless you give another, and a copyleft one (GPL, LGPL, AGPL, MPL) cannot change.
Later versions take `--derived` again.

The sample rate alone is rarely a reason to change code: pedals run at 44.1 or 48 kHz, and a portable effect uses
`env->rate` ([writing an effect](authoring.md)).

## What does not port

- An effect written against a pedal's own headers (such as `gp150_module.h`) only builds for that pedal.
- An effect that does not fit the smaller pedal's memory or DSP.

## Somebody else's code

Code you build runs as your user and **can read your sign-in**: read an effect before you build it, and `vfx-sdk logout`
when you are done.
