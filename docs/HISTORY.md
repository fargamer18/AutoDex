# Why the public history starts at a snapshot

The GitHub repository's history begins on 2026-12-13 with one commit, `e8f0836` "AutoDex 0.1.0-alpha: private beta
snapshot". The project is older than that: development started on 2026-12-11 in a separate local repository, which has
not been pushed anywhere. This page says why, what was and was not changed, and how the two histories relate. Nothing here
rewrites or reconstructs history.

## The reason

Every commit in the development repository is authored and committed with the owner's **personal email address**. Pushing
those commits would publish the address in each one, permanently: anyone can read commit metadata, forks and clones keep
it, and removing it later means rewriting history that others have already pulled.

The audit before the first push (2026-12-13, details in [github-publication.md](github-publication.md)) found nothing else
to hide: no credentials, tokens or keys; no personal paths, names or LAN addresses in file content; no weights, datasets,
photos, databases or APKs ever committed. The email address in the commit metadata was the only problem.

## What was done, and what was not

- **Not done:** the development repository was not rewritten (no `filter-repo`, no rebase, no amended authors). Its commits
  stay exactly as written, locally. The distillation run and other jobs were using it at the time.
- **Done:** a separate publication clone was created from a copy of the files, and its first commit was authored as the
  owner's GitHub no-reply identity. Later work reaches GitHub through `ops/publish.sh export`, which copies files (never
  commits), runs the pre-push scan (guard, email and home-path search, author check) and makes one new commit per sync.
- **Never done on GitHub:** force-push or history rewriting. Every published commit is still there.

So the public history is accurate but coarse: one GitHub commit can stand for several development commits, and the
development commit messages are summarised in the GitHub commit's message.

## How the two histories correspond

| GitHub commit | Date | Development commits it carries (local repository) |
|---|---|---|
| `e8f0836` AutoDex 0.1.0-alpha: private beta snapshot | 2026-12-13 | everything up to `095ced1` (29 commits, from `311044f` "Foundation" on 2026-12-11) |
| `1d3d92c` Publication and beta-release records | 2026-12-13 | `0a68240` |
| `b8fec6e` Collaboration workspace | 2026-12-14 | `778f26b` |
| `c115cab` Server on libSQL; Vercel + Turso test backend | 2026-12-14 | `b7ef901` |
| `c50aa16` Development model pays nothing; release backend prepared | 2026-12-14 | `91543a1` |
| `699848e` Review response: format, lint, CI, Activity split, catalogue, retrieval index, docs | 2026-12-15 | `6d8feee` to `cd454ae` (16 commits, listed in its message) |

The sync state (the last development and GitHub commits that match) is kept in the publication clone's `.git/`, outside
the repository. Development commits made after the last sync appear on GitHub at the next `ops/publish.sh export`.

## From now on

Commits are small and each says what changed and why. Contributors work on GitHub branches and pull requests, and their
commits are never squashed or rewritten without their agreement (CONTRIBUTING.md). The owner's development commits still
reach GitHub through `ops/publish.sh`, one GitHub commit per sync. To keep the public history fine-grained, the owner can
sync after each meaningful change, or move development to a no-reply commit identity and push directly. Either is
the owner's choice.

## Visibility (corrected 2026-12-15)

Earlier documents described the GitHub repository as private. It is **public**: GitHub's event log shows it public from
2026-12-12 22:28 UTC, the moment it was created and before the first push. So everything ever pushed (the five commits above,
54 issues, labels, milestones) has been public from the start. A public audit on 2026-12-15 found no credentials, personal
email, personal paths, invitation codes or binaries in any commit, issue or release asset. The draft release
`v0.1.0-alpha` is a draft and is not visible to the public. One fork exists (created 2026-12-14). On 2026-12-15 the owner
decided to keep it public, with branch protection on `main` and private vulnerability reporting enabled.
