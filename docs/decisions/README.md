# Design decisions

One short file per decision: what problem we had, what we chose, what we
rejected and why. Read these before changing the code they describe.

## How to add one

1. Name the file `ADR-NNNN-short-topic.md`, taking one more than the highest
   number below.
2. Fill in Date, Status, Code, then the four sections: Problem, Decision,
   Rejected, Consequences. Keep it under a page.
3. Add a row to the index below.
4. If a decision is replaced, set the old one's Status to
   `superseded by ADR-NNNN` instead of deleting it.

## Index

| # | Decision |
|---|---|
| [ADR-0001](ADR-0001-neutralize-fake-untrusted-markers.md) | Neutralize fake markers in `wrap_untrusted` |
| [ADR-0002](ADR-0002-resolve-then-check-paths.md) | Resolve tool paths before checking them in `resolve_inside` |
| [ADR-0003](ADR-0003-secret-store-fernet-key-file.md) | Encrypt the GitLab token with Fernet and keep the key in its own volume |
| [ADR-0004](ADR-0004-tool-loop.md) | Contain the tool loop and keep its trace safe to store and show |
| [ADR-0005](ADR-0005-repo-progress-agent.md) | Ground Repo Progress status in what the tools returned |
| [ADR-0006](ADR-0006-mcp-server.md) | Serve only verified agent output over MCP, cleaned at one exit |
| [ADR-0007](ADR-0007-upstream-dependencies.md) | Run upstream agents first, in order, and make staleness travel down the chain |
| [ADR-0008](ADR-0008-quiz-agent.md) | Parse and resolve the quiz request inside the agent, and score on the server |
| [ADR-0009](ADR-0009-cheat-sheet.md) | Pick the exam from the verified timeline and keep the pinned sheet in the browser |
| [ADR-0010](ADR-0010-course-workspaces.md) | Resolve one course per HTTP request, background job or MCP session |
