# Onboarding

For the two contributors joining the project lead. Goal: from a fresh clone to your first pull request without needing the
owner's computer, private data, model weights, production credentials or anyone's chat history.

## 1. What you are joining (10 minutes)

Read, in this order:
1. [README.md](../README.md): what AutoDex is and what has been measured.
2. [AGENTS.md](../AGENTS.md): the rules, constraints and workflow. Your coding agent follows the same file.
3. [docs/ARCHITECTURE.md](ARCHITECTURE.md) and [docs/API.md](API.md).
4. Your track's part of [docs/ROADMAP.md](ROADMAP.md) and [docs/KNOWN-ISSUES.md](KNOWN-ISSUES.md).

The three tracks:

| Track | You work in | Start with |
|---|---|---|
| Lead / AI & Systems | `ml/`, `core/`, `native/`, `taxonomy/` | [docs/ML-PIPELINE.md](ML-PIPELINE.md), [docs/DATASETS.md](DATASETS.md) |
| Backend & Infrastructure | `server/`, `deploy/`, `dev/` | [docs/DEPLOYMENT.md](DEPLOYMENT.md), [docs/CATALOGUE.md](CATALOGUE.md), `server/src/` |
| Android & Product Design | `android/` | [docs/API.md](API.md), `android/src/`, [docs/beta-release.md](beta-release.md) |

## 2. Accounts and access

- A GitHub account. The repository is public (docs/HISTORY.md, "Visibility"); to push branches the owner adds you as a
  collaborator: accept the email invitation.
- Collaborators on a personal repository get **write** access. `main` is protected: pull requests only, with the `guard`
  and `ci` checks passing, no force-push. The rest of [CONTRIBUTING.md](../CONTRIBUTING.md) is agreement, backed by a local
  hook.
- You do **not** need any cloud account, database credential, signing key or dataset. If a task seems to need one, it is an
  owner task: say so on the issue.

## 3. Tools

| Needed for | Install |
|---|---|
| Everyone | git, Python 3.11+ (standard library is enough for `dev/`), a coding agent if you use one |
| Backend, and running the dev server | Rust stable (1.99 used; `rustup`), nothing else: SQLite is bundled |
| Android | JDK 17+, Android SDK command-line tools: build-tools 36.1.0, platform android-36 (`ANDROID_JAR`), platform-tools (adb), an emulator image (API 35 x86_64 used). kotlinc (`KOTLIN_HOME`). No Gradle. |
| ML | Python packages in `ml/requirements.txt` (PyTorch etc.). A GPU only for training, which needs the owner's data. |

Exact versions and variables: [docs/DEVELOPMENT.md](DEVELOPMENT.md) ("Toolchain and reproducible builds").

## 4. First run (15 minutes)

    git clone https://github.com/fargamer18/AutoDex.git && cd AutoDex
    git config core.hooksPath .githooks          # once: the guard runs on every commit
    cd server && cargo test --locked && cd ..    # must pass: unit, API and contract tests
    dev/run-server.sh                            # terminal 1: server + fake model on 127.0.0.1:8420
    python3 dev/seed.py                          # terminal 2: users alice / bob / carol, password "development only 1"
    curl -s 127.0.0.1:8420/v1/about              # "model_version": "fake-dev"

The fake model ignores shapes and picks a car from the photo's average colour (grey or dark photos are "not recognised").
Answers are meaningless, but every flow works: identify, claim, XP, duplicates, corrections, friends.

Android contributors, additionally:

    python3 dev/mock_server.py                   # canned answers on :8421, no Rust needed
    DEV_SERVER=http://10.0.2.2:8420 android/build.sh    # or :8421 for the mock
    adb install -r android/build/autodex.apk
    android/test/run.sh                          # policy tests on the host JVM

On the emulator, photograph or pick a strongly coloured picture to get a "recognised" answer from the fake model.

## 5. Start your agent

From the repository root:

- **Claude Code:** `claude`, then: "Read AGENTS.md and docs/ONBOARDING.md, then work on issue #N." (`CLAUDE.md` imports
  `AGENTS.md` automatically.)
- **Codex and others:** they read `AGENTS.md` at the root. Give them the issue number and ask them to read the issue
  (`gh issue view N`).

Agents must stop and ask before anything in AGENTS.md section 7 (training, dependencies, protected files, deployment, pushing
to `main`).

## 6. Your first task

1. Open the project board **AutoDex Development** (repository → Projects). Filter by your track (field **Track**, or label
   `track:backend`, `track:android`, `track:ml-systems`). Good first tasks carry the `good first issue` label.
2. Take one from **Ready** that nobody is assigned to: assign yourself, move it to **In Progress**.
3. `git switch -c feature/<track>/<issue>-<slug>` (branch names in [CONTRIBUTING.md](../CONTRIBUTING.md)).
4. Work, test, open a pull request with `Closes #N`. The project lead reviews and merges.

## 7. Things that will bite you

- Measurements: always state PC, emulator or phone. An emulator number is never a phone number.
- Release builds cannot talk plain HTTP, and development builds only to one address. That is deliberate.
- The app's photos never go to the server's disk, and must not start to.
- Changing an API response breaks the other track: follow [docs/API.md](API.md) "Changing the contract".
- Do not open issues or PRs with photos showing people or readable number plates.
- The catalogue stays at 24 recognised cars until the owner says otherwise. Synthetic catalogues for tests are fine
  (`server/tests/scale.rs` generates one).
