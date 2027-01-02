# Making a release: guide for an AI agent

For whoever maintains this repository. To write effects, see [AGENT.md](AGENT.md).

## Rules (mandatory)

1. **`main` is already public.** ToneFX VFX Studio installs the SDK from `main` and updates itself when it starts, so a push
   to `main` reaches people before any tag. Push only what passed every check below.
2. **Push, tag and publish only with the owner's explicit yes** for this version. Preparing it on a branch needs none.
3. **Never move or reuse a published tag.** A mistake is fixed in a new version.
4. **The notes claim only what was checked.** Say "in the emulator" when it was the emulator; "on the pedal" only if a person
   heard that build there.
5. No secrets, personal data, local paths, or code of closed effects in commits and notes.

## While working

A change that somebody who writes effects would notice adds its line under `## [Unreleased]` in [CHANGELOG.md](CHANGELOG.md), in the same
commit. Internal refactors and test changes do not go there.

## Which version

| Change | 0.x.y (now) | From 1.0.0 |
|---|---|---|
| An effect, manifest or command that worked stops working, or needs an edit | minor, under **Compatibility** | major |
| Something new: a target, a command, a macro | minor | minor |
| Only corrections | patch | patch |

## The steps

1. **Start clean.** `git fetch --tags`; `main` equals `origin/main`, nothing uncommitted. Create the branch `release-X.Y.Z`.
2. **See what changed**: `git log vLAST..HEAD --oneline` and the diff, not only the messages. Every change people notice must be in
   the changelog.
3. **The specification.** `src/spec/` is never edited here. If it changed, the commit in `src/spec/SPEC_VERSION` must be on the public
   `main` of [vfx-guitar-plugin-spec](https://github.com/tonefx-hub/vfx-guitar-plugin-spec): push it there first (rule 2 applies).
4. **Write the version**: the same number in `pyproject.toml` and `src/__init__.py`. In the changelog, turn `[Unreleased]` into
   `## [X.Y.Z] - YYYY-MM-DD`, leave an empty `[Unreleased]` above it, and update the links at the end.
5. **Check**, in the development environment ([DEVELOPING.md](DEVELOPING.md)):
   - `pytest` passes, with no new skip;
   - if the header, a packer, an adapter or the flags changed: effects that did not change still build to the same binaries as with
     the last version. Build the templates with both and compare the `.vfx`. Keep both copies in folders whose paths have the same
     length: the `vfx-arm64` and `vfx-x86_64` records can change with the path. Explain any other difference in the notes;
   - a clean install works: `pip install` of the branch in a new virtual environment, then `vfx-sdk --version`, `doctor`, `init`,
     `new`, `build` and `test`.
6. **Write the notes**: `python tools/release_notes.py X.Y.Z > notes.md` (outside the repository). It refuses a version whose numbers
   or changelog do not match. Show them to the owner and ask for the yes.
7. **Publish**, after the yes:

   ```sh
   git checkout main && git merge --no-ff release-X.Y.Z
   git tag -a vX.Y.Z -m "X.Y.Z"
   git push --atomic origin main vX.Y.Z
   gh release create vX.Y.Z --verify-tag --title "X.Y.Z" --notes-file notes.md
   ```

   Before 1.0.0 it is still a normal release, not a pre-release: GitHub shows the latest one on the front page.
8. **Confirm**: `gh release view vX.Y.Z`, and install from the tag in a new environment:
   `pip install "tonefx-vfx-sdk @ git+https://github.com/tonefx-hub/tonefx-vfx-effects-sdk@vX.Y.Z"`; `vfx-sdk --version` says X.Y.Z.
9. **Tell the owner what depends on it**: the marketplace's converter keeps its own copy of the SDK, which a release does not
   update.

## If it goes wrong

- Before the push: fix the branch and start again at step 5.
- After the push: do not rewrite `main` or the tag. Revert or fix, and release the next patch.

## The notes

Written for people who make effects, in English. Start with what they can do now; give the command or the macro; link to the
documentation. **Compatibility** always says whether existing effects need a change, and whether the pedal's firmware does.
