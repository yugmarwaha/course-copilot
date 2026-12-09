---
name: commit-approval
description: Never commit without the user's explicit approval, unless they explicitly turn on auto-commit
---

# Commit Approval

- Do not run `git commit` until the user approves that commit. Approving one commit does not
  approve the next one.
- Auto-commit applies only when the user explicitly says so, for example "auto commit this".
  It covers only the files or task they name, and it ends when that task is done.
- Before you ask, show the files you plan to commit and the commit message.
- If you are not sure you have approval, ask.
