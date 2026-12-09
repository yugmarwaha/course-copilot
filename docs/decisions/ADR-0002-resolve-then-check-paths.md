# ADR-0002: Resolve tool paths before checking them in `resolve_inside`

- **Date:** 2026-11-04
- **Status:** accepted
- **Code:** `backend/app/core/tools.py`

## Problem

The repo tools `list_files` and `read_file` take a path from the model. A hijacked
model can ask for `../../etc/passwd`, an absolute path, a symlink that points out of
the repo, or `.git/config`. Every one of these must be refused before a tool reads
anything.

## Decision

Refuse absolute paths first. Then call `Path.resolve()` on both the root and the
joined path. `resolve()` follows every symlink and collapses `..`, so the check sees
where the path really points. Refuse the path if the result is not inside the root
(`is_relative_to`), or if any folder in it is named `.git`, compared without regard to
letter case. Turn the `ValueError` from a null byte and the error from a symlink
loop into a `ToolRefused`.

The repo tools apply the same rule. `repo_tools` resolves the root once, and
`list_files` lists only the files that `resolve_inside` allows.

## Rejected

| Option | Why not |
|---|---|
| Search the path text for `..` | Misses symlinks, and wrongly refuses safe paths such as `src/../README.md` |
| Compare paths as strings with `startswith` | A sibling folder such as `repo-evil` passes a prefix check for `repo` |
| Only resolve symlinks, not the root | A root that is itself a symlink makes every path look outside |
| Check only the first folder for `.git` | A nested `vendor/lib/.git/config` would pass |
| Case-sensitive `.git` check | macOS file systems treat `.GIT` as `.git` |

## Consequences

- A path that does not exist yet still resolves, so `read_file` reports "not a file"
  instead of a refusal.
- A symlink that stays inside the repo is allowed.
- `list_files` hides symlinks that lead out of the repo or into `.git/`, so the model
  never sees a name that `read_file` would refuse.
- The tests in `tests/unit/test_resolve_inside.py` cover each rejected option.
