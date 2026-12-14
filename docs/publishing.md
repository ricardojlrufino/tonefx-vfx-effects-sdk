# Publishing to ToneFX Hub

```sh
vfx-sdk preview soft-drive                   # listen first: what you heard is what the listing plays
vfx-sdk login                                # once per computer
vfx-sdk publish soft-drive --description "..." --price 0 --license MIT
vfx-sdk status
```

You need an account on the [marketplace](https://tonefx-hub.com/) with publishing access ("Solicitar Acesso"). What you send goes to a **review queue**; an
administrator tests it and approves or refuses it. The marketplace distributes the gp150 build today.

`--license` publishes the source under that licence; without it the source stays private (the reviewer reads it either
way; so does a firmware developer with `fwdev`, to port it). `--tested-on-device` records that you heard this build on the pedal; without it the submission says it was not.
`publication.json`, written in the effect folder, keeps the listing: commit it with the effect.

## Somebody else's effect

Porting a published effect to another pedal, or publishing one made from it: [porting](porting.md).

## Signing in

`vfx-sdk login` opens the marketplace in your browser; you sign in there and confirm. The page hands your sign-in to the
tool on your own computer (`127.0.0.1`): you type no password in the terminal and copy no token. Over SSH, forward a port
and use it: `ssh -L 8765:127.0.0.1:8765 host`, then `vfx-sdk login --port 8765 --no-browser`.

**Know what is kept.** It is a full sign-in of your account, with the same access you have, in
`~/.config/tonefx-vfx/credentials.json` (readable only by your user).

- Code you build and run, such as an effect written by somebody else, runs as your user and **could read that file**.
  Build only what you trust, and run `vfx-sdk logout` when you are done.
- Publish with a creator account, **not an administrator's**.
- `logout` deletes the file. It cannot cancel a copy somebody already took: for that, change the account's password, or
  ask the marketplace's administrator to disable the account.
- **Confirm the sign-in page only when you have just run `vfx-sdk login` yourself.**
- The Firebase configuration inside the SDK is the public one of the website; it grants nothing. No key of the
  marketplace is in this repository (a test checks).

## Automation

An account dedicated to an automation, with only `publish`, may be used with `VFX_SDK_REFRESH_TOKEN` in place of
`login`: keep it in your CI's secrets, never in a file of the repository.

## Testing against the emulators

With fx-studio's `firebase/` emulators (auth, firestore, storage; project `demo-fxstudio`):

```sh
VFX_SDK_EMULATOR=1 VFX_SDK_PROJECT=demo-fxstudio pytest tests/test_marketplace.py
```
