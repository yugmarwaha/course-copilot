---
name: keep-readmes-current
description: When code in a folder changes, update that folder's README.md in the same change
---

# Keep READMEs Current

- When you add, remove, rename, or change the behavior of code in a folder that has a
  `README.md`, update that README in the same task. Check the Flow, Files, Conventions
  and Used by sections.
- If the change affects how other folders use this one, also check the parent folder's
  README and any README that lists this folder under "Used by".
- Only describe what the code actually does. Verify each claim against the code.
- Skip the update only for changes that don't affect anything the README says
  (e.g. a typo fix or an internal rename the README doesn't mention).
- Commit the README update as its own commit right after the code commit
  (see `short-commits.md`).
