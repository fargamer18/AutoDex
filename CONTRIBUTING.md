# Contributing

AutoDex is in a private beta. Invited collaborators may open issues, and code contributions are welcome after asking first
in an issue. No licence has been chosen yet, so contributions cannot be accepted under any licence until one is. Please
wait for that before sending large changes.

## Ground rules

- Keep it light. Rust and Kotlin, no Gradle, no new runtime dependencies without discussion, no external services.
- Rust builds must stay `--locked`, and `cargo test` must pass in `server/`, `core/` and `native/`.
- Android: `android/test/run.sh` (host JVM policy tests) must pass. UI changes need a run of `android/emu_test.py` on an
  emulator, reported as an **emulator** result.
- Security-relevant rules live on the server (XP, rarity, duplicates, limits). Never move them to the app.
- No photos of people, readable number plates, personal data, model weights, datasets, keys, `.env` files or databases in git.
  `.gitignore` blocks the common ones, but check `git status` anyway.
- Measurements must state where they were taken (PC, emulator, phone) and on which data.
- The catalogue stays at 24 cars until the roadmap says otherwise.

## Commits

One topic per commit, with a message saying what changed and why. Add a test with every fix. Keep `CHANGELOG.md` up to date.

## Recognition reports

The "Wrong recognition" issue template asks for the car, the app's answer and the conditions. Attach a photo only if it shows
no person and no readable plate. Photos sent in issues are **not** used for training.
