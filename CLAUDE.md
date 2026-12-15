# CLAUDE.md

All project instructions for coding agents live in `AGENTS.md`, so that Claude Code, Codex and other agents follow the same
rules. Claude Code loads it through the import below; do not copy its content here.

@AGENTS.md

## Claude Code notes

- Start a session with: "Read AGENTS.md and docs/ONBOARDING.md, then work on issue #N." The issue holds the task's
  requirements and acceptance criteria (`gh issue view N`).
- Use plan mode for anything touching more than one track's paths, `core/`, migrations or `contracts/`.
- Before committing, run the tests for the touched area and `tools/guard.sh staged`. Open the PR with `gh pr create`.
- Catalogue work: the 24 recognised cars and the thousands of browse-only Wikidata vehicles are different things
  (AGENTS.md §6, "Catalogue and recognition"). Check `recognisable` handling and run the scale test for query changes.
- Never push to `main`, never force-push, and never rewrite a collaborator's commits; integrate through pull requests.
- Anything in AGENTS.md §7 (training, crawls, deploys, Turso loads, invitations, weights): stop and ask the owner.
