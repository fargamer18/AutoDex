# Contributing

AutoDex is built by three people. These rules are short on purpose: they protect the main branch, the evaluation data and
the users' privacy, and otherwise stay out of the way. Agents follow the same rules ([AGENTS.md](AGENTS.md)).

## Workflow

1. **Issue first.** Every piece of work has a GitHub issue. Take one from your track's **Ready** column, assign yourself and
   move it to **In Progress**. One person per issue; if it is assigned to someone else, ask on the issue first.
2. **Branch** from current `main`:

   | Work | Branch |
   |---|---|
   | ML, data, recognition core | `feature/ml/<issue>-<short-name>` |
   | Server, database, deployment | `feature/backend/<issue>-<short-name>` |
   | Android app, UI/UX | `feature/android/<issue>-<short-name>` |
   | Bug fix in any area | `fix/<issue>-<short-name>` |
   | Documentation only | `docs/<short-name>` |

3. **Pull request** into `main` with `Closes #<issue>`. Fill in the template: what changed, why, which tests ran and where
   (PC, emulator, phone), risks. Move the card to **Review**.
4. **The project lead reviews and merges.** `main` is protected: changes arrive only through pull requests whose `guard` and
   `ci` checks pass; force-pushes and deletion are refused. Nobody force-pushes a shared branch either.
5. Keep PRs small: one topic, reviewable in one sitting. Draft PRs are welcome for early feedback.

## Requirements for a pull request

- Tests pass for every area touched: `cargo test --locked` in `server/`, `core/`, `native/`; `android/test/run.sh`;
  `pytest ml/tests`. UI changes: say how you checked them (emulator, with the mock or dev server).
- A fix comes with a test that fails without it. Significant changes come with documentation in the same PR
  (`docs/API.md` + `contracts/` for API changes, `docs/KNOWN-ISSUES.md`, `CHANGELOG.md` for user-visible changes).
- Measurements say where they were taken and on what. Never present estimates as results.
- `tools/guard.sh` passes (pre-commit hook: `git config core.hooksPath .githooks`; it also runs on every PR).
- CI passes (`.github/workflows/ci.yml`): `cargo fmt --check`, `cargo clippy --all-targets -- -D warnings` and
  `cargo test --locked` for Rust; `android/test/run.sh`, `android/build.sh` and `android/check-apk.sh` (64 KiB APK budget)
  for the app. Run the same commands locally first (docs/DEVELOPMENT.md, "Continuous integration").

## Never commit

Model weights or checkpoints, datasets, photos of people or readable plates, databases, APKs, keystores, passwords, tokens,
database or deployment credentials, `.env` files, personal email addresses. The guard blocks the common cases; check
`git status` anyway.

## Needs the project lead's approval first

- Changes to protected files: `baselines/`, `taxonomy/pilot_unknown.csv`, `fresh_unknown.csv`, `pilot_other.csv`,
  `pilot_hardneg.csv` (PR label `owner-approved`, applied by the lead).
- Training runs, crawls, large downloads, more than 24 recognised classes.
- New dependencies, paid services, infrastructure or accounts; Gradle or Android libraries.
- API contract changes (label `contract-change`; Backend and Android agree on the issue first).
- Anything touching releases, signing, the application id, repository settings or access.

## Style

Rust and Kotlin, kept light. Short functions, comments that explain why, no abstraction before its second use. Rust builds are
`--locked`. Commit messages say what changed and why, one topic per commit.

## Licence

No licence has been chosen yet, so all rights are reserved, although the repository is public (reading is allowed; reuse is not). How contributions will be licensed is an open owner decision
(issue in milestone "Friends-only alpha"). Until it is settled, talk to the project lead before starting large changes.

## Reports from testers

The "Wrong recognition" template asks for the car, the app's answer and the conditions. Attach a photo only if it shows no
person and no readable plate. Photos sent in issues are **not** used for training.
