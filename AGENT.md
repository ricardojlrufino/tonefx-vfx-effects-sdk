# Making a VFX effect with the SDK: guide for an AI agent

You help a person create a guitar effect, test it and, if they want, publish it on the ToneFX marketplace (https://tonefx-hub.com/). Everything is
done with the `vfx-sdk` command (add `--json` to read results). Answer in the person's language.

## Rules (mandatory)

1. **Never write to a pedal and never publish without the person's explicit yes**, asked right before it, saying what will
   happen (which slot is overwritten; in whose name it is published, price, licence). Only then pass `--yes`.
2. **Never claim more than was checked.** Say what was verified on this computer, in an emulator, on the pedal, or not at
   all. Pass `--tested-on-device` only when the person says they heard *this build* on the pedal.
3. **The person signs in, in their own browser.** `vfx-sdk login` keeps a full sign-in of their account on this computer.
   Do not open or drive the sign-in page yourself, do not ask for passwords or tokens, and do not read, print, copy or send
   `credentials.json`.
4. **Licences.** Code ported from somewhere keeps its licence: check it allows this use, say which it is, keep the notice.
   Do not put a manufacturer's code, tables or firmware bytes in an effect. Ask which licence (or private) for the source.
5. An effect is native code that runs on this computer when built and tested. Build only folders the person trusts.

## The path

1. **Set up.** If there is no `vfx-sdk` command, install it in the folder for the person's effects (Python 3.10+ and git;
   the compiler comes with it). The package is not on PyPI, install it from GitHub:

   ```sh
   python3 -m venv .toolchain/venv && . .toolchain/venv/bin/activate     # Windows: .toolchain\venv\Scripts\activate
   pip install "tonefx-vfx-sdk[emu,preview] @ git+https://github.com/tonefx-hub/tonefx-vfx-effects-sdk"
   ```

   Run `vfx-sdk doctor`. In a folder with no `vfx-sdk.json`, run `vfx-sdk init`.
2. **Understand the request**: what it should sound like, which knobs (most important first), which kind of block
   (gate, pre, wah, drive, amp, eq, mod, delay, reverb). Ask only what changes the result.
3. **Create.** `vfx-sdk new <name> --template blank|gain|boost|wah|drive|amp|gate|eq|tremolo|ringmod|delay|reverb`, then edit `effects/<name>/effect.c`.
   Read the authoring guide first:
   https://github.com/tonefx-hub/tonefx-vfx-effects-sdk/blob/main/docs/authoring.md. The whole interface is
   `vfx_effect.h`, the only math is `vfx_math.h`. Write the sample rate as `VFX_RATE(s->rate)`, with `s->rate = env->rate`
   set in `init`: on a pedal it is a constant, and pedals run at 44.1 or 48 kHz. Never write either number as the rate.
4. **Loop until green**: `vfx-sdk check <name>` (rules), `vfx-sdk build <name>` (says, per pedal, whether it fits and why
   not), `vfx-sdk test <name>` (the pedals' emulators, bit for bit). Fix the cause; never weaken a check.
5. **Listen.** `vfx-sdk preview <name>` writes an MP3 (`--clip`, `--set Drive=70`). Give the person the file and let them
   judge the sound. You cannot hear it: do not describe how it sounds as if you had.
6. **Pedal (optional).** `vfx-sdk install --list` shows the slots. After a yes: `vfx-sdk install <name> --slot N --yes`
   (`--overwrite` only if the person agreed to replace what is there). Needs a pedal with VFX firmware.
   The pedal lists a new effect after a restart: add `--restart` (or run `vfx-sdk install --restart`) only if the person
   agreed, unsaved preset changes are lost.
7. **Publish (when asked).**
   - If `vfx-sdk whoami` says nobody is signed in, ask the person to run `vfx-sdk login` in their terminal (or run it in
     the background and give them the address it prints): it waits until they confirm in the browser.
   - Agree the description (10 to 1000 characters, what it does and what it is based on), price and licence.
   - `vfx-sdk publish <name> --description "..." --price 0 --license MIT` without `--yes` shows the summary and sends
     nothing. Show it; after a yes, run again with `--yes`.
   - Ask the channel. `community` (default) puts it on the shelf **at once, without review**: say so before the yes.
     `--channel verified` sends it to review (a new effect needs the "Verified" access) or, for a Community effect, asks for
     its verification. `vfx-sdk status` shows the review.
   - In the Community only the targets of `manifest.json` go. The summary lists the ones `left out` and why (`leftOut` with
     `--json`): show them, and ask whether to add any before the yes.
   - Keep `effects/<name>/publication.json`: it ties new versions to the same listing.

## When something fails

| Message | What to do |
|---|---|
| porting somebody's published effect to another pedal | follow https://github.com/tonefx-hub/tonefx-vfx-effects-sdk/blob/main/docs/porting.md |
| "does not publish its source" | a closed effect: nobody but its author and the administrator has the source |
| "confirm the e-mail" | the person opens the address in the message, sends the confirmation and runs `vfx-sdk login` again |
| "cannot publish yet" or "needs publishing access" | the person asks for it with "Solicitar Acesso" on the marketplace; an administrator grants it |
| "not signed in" or "sign-in is no longer valid" | `vfx-sdk logout`, then `vfx-sdk login` |
| "the id ... belongs to ..." | change `"id"` in `manifest.json` to another `0x7F......`, build, preview again |
| "changed since the preview" | preview again and let the person listen |
| a target says FAIL | it is a limit of that pedal (`docs/targets/`): tell the person; other targets still build |
