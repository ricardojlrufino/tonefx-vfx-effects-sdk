# Publishing to ToneFX Hub

```sh
vfx-sdk preview soft-drive                   # listen first: what you heard is what the listing plays
vfx-sdk login                                # once per computer
vfx-sdk publish soft-drive --description "..." --price 0 --license MIT
vfx-sdk status
```

Publishing needs an account on the [marketplace](https://tonefx-hub.com/) with a confirmed e-mail. There are two channels:

| | `--channel community` (default) | `--channel verified` |
|---|---|---|
| Review | none: on the shelf at once | an administrator, or 3 testers, approve it |
| Who | publishing access ("Solicitar Acesso") | a new effect needs the "Verified" access; asking to verify a Community one does not |
| Price | yours | yours |
| Limit | 5 effects listed per account | 10 submissions waiting |

To have a Community effect **verified**, run the same folder with `--channel verified`: that is the request. It stays in the
Community until it is approved, then it is Verified and its place among the 5 is free again. Testers are told by e-mail.

The source is always sent. `--license` publishes it under that licence; without it the source stays **private**: only you
and the marketplace's administrator read it (testers do not). `--tested-on-device` records that you heard this build on the
pedal. A Community publication carries a build for every target in `"targets"` of `manifest.json`, and no other. Before
you confirm, `publish` lists the targets of this SDK that are **left out** and why: not in the manifest, or it did not
build. To include one, add it (`"gp200": {}`), try it (`vfx-sdk test`) and publish. `publication.json`, written in the effect folder, keeps the listing: commit it with the effect.

Your effects and their reviews are at [Account](https://tonefx-hub.com/#/account).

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
