# GitHub publication, 2026-12-13

| | |
|---|---|
| Repository | https://github.com/fargamer18/AutoDex (**private**) |
| Published commit | `e8f0836` on `main`: a single-commit snapshot of development commit `095ced1`, plus later doc commits |
| Size | 156 files, about 0.8 MB of text. Local `.git` 1.7 MB. No binaries. |
| Settings | Issues on, Wiki and Projects off, description and 10 topics set. Collaborators: the owner only. |
| Draft release | `v0.1.0-alpha`, draft and pre-release, untagged until published (assets below) |
| Branch protection | **Not available:** GitHub answers 403, "Upgrade to GitHub Pro or make this repository public". Not worked around. |
| Force push | Never used. Normal `git push` only. |

## History audit (development repository, 31 commits)

| Check | Result |
|---|---|
| Commit author and committer | **Every commit carries the owner's personal email address.** This is why the history was not pushed. |
| Credentials, tokens, keys | None. Searched all history for GitHub/AWS token formats, private key blocks, `storepass` and `password=` values. The only key password in history is `autodex-dev`, the default for the git-ignored **development** keystore (`android/build.sh`). It protects nothing that is distributed. |
| Personal paths and names | No `/home/<user>`, username, real name or email in any file content |
| Private IP addresses | Only `10.0.2.2` (the emulator's host alias), `10.0.0.1` (a fake client address in tests) and the private-range check in `ops/phone-backend.sh`. No real LAN address. |
| Device | "Galaxy A55" is named as the target test phone in reports. It is a model name, not an identifier, so it was kept. No serial numbers, IMEI or Wi-Fi details. |
| Collector contact | `ops/collector-contact` (the Wikimedia contact) was never committed and is git-ignored |
| Large or binary files | None ever committed (no blob over 300 KB). No datasets, photos, weights (`.onnx`, `.pt`), databases, APKs or keystores. |
| Sealed evaluation sets, private photos | Live under `data/` and `artifacts/`, never tracked |

**Decision taken:** publish a fresh snapshot (`~/autodex-publish`) authored as
`fargamer18 <88483040+fargamer18@users.noreply.github.com>`. The development repository was **not** rewritten. The
distillation run uses it, and its history stays local. The snapshot was scanned again before pushing (same patterns, binary
check, file-name check): clean.

`.gitignore` additions: release outputs (`android/dist/`, `*.apk`, `*.aab`), key and certificate files (`*.jks`, `*.p12`,
`*.pem`, `*.key`, `password`), `.env*`, SQLite files, and weight formats (`*.safetensors`, `*.pth`, `*.ckpt`, `*.npz`).

## Keeping the two repositories in step

Work continues in `~/autodex`. To publish, copy the changed tracked files into `~/autodex-publish`, review `git diff`, and
commit there under the no-reply identity (it is set in that repository's `.git/config`). Then use a plain `git push`. Before
each push, run the scan in "Pre-push check" below. Never push `~/autodex` itself, and never force-push.

### Pre-push check

    git grep -nIE '<personal email>|/home/|192\.168\.|ghp_|github_pat_|BEGIN [A-Z ]*PRIVATE' ; git ls-files | grep -iE 'jks|keystore|\.env|\.db$|\.onnx|\.apk'

Both must print nothing. Replace `<personal email>` with your real address, typed locally and never committed.

## Licensing

- **No licence file.** You have not chosen one, so all rights are reserved. README, CONTRIBUTING and THIRD_PARTY_NOTICES say so.
- Dependencies: 142 shipped components, all permissive (THIRD_PARTY_NOTICES.md, `docs/sbom.cdx.json`).
- Weights: not published. Their rights are unresolved (ImageNet initialisation; Commons attribution and ShareAlike).

## Adding testers (you do this, by hand)

On a **personal** repository, every collaborator gets **write** access. Since there is no branch protection on the free plan,
a tester could therefore push to `main`, and could see draft releases. Two choices, yours to make:

1. **Accept it** for a few trusted friends: Settings → Collaborators → Add people → their GitHub username. They must accept
   the email invitation, and they need a GitHub account to download the APK.
2. **Move the repository to a free organisation**, where collaborators can be given the **Read** role, and drafts stay hidden
   from readers. This creates an organisation on GitHub, so it waits for your approval.

Either way, only **publish** the draft release when it is ready. Testers see published releases only.

## Draft release assets

| Asset | Bytes | SHA-256 |
|---|---|---|
| AutoDex-v0.1.0-alpha.apk | 57,947 | `2fed8d6ad94d81bdb5ab103bdf61fa1a4d2125af6f70aed43b6d3efc397b0e26` |
| SHA256SUMS.txt, INSTALL.md, CHANGELOG.md, PRIVACY.md | | |

The uploaded APK was downloaded again and checked against `SHA256SUMS.txt`: OK.

## GitHub Actions

`.github/workflows/host-tests.yml` runs the Rust tests and is **manual only** (`workflow_dispatch`). It has read-only
permissions, uses no secrets and does not persist credentials. Private repositories get a limited free minutes allowance,
which is why the workflow never runs automatically. Signing stays on the PC: the key never goes to GitHub.
