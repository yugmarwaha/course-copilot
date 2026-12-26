"""Repo Progress agent (T5).

For each assignment due soon, reports whether the team's repo shows it done,
on track, behind, or not started. Two steps per repo:

1. The tool loop investigates the pulled repo (commits, files, tests).
2. One structured call turns the findings into cards. Every card points at
   numbered entries of a digest of what the tools returned (`C1` for a
   commit line, `F1` for a file), so the evidence is copied from tool output
   instead of retyped by the model.

The verifier's judge sees only each source_ref's evidence dict, so that dict
carries the proof. Design and rejected options:
docs/decisions/ADR-0005-repo-progress-agent.md
"""

import logging
import re
from dataclasses import dataclass, field
from datetime import date, timedelta
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field

from app.core.ingestion.repo_fetch import clone_or_pull
from app.core.manifest import AgentContext, AgentManifest, ResourceItemView
from app.core.tool_loop import ToolLoopResult, run_tool_loop
from app.core.tools import repo_tools
from app.core.untrusted import UNTRUSTED_NOTICE, wrap_untrusted
from app.models import Resource

logger = logging.getLogger(__name__)

MANIFEST = AgentManifest(
    agent_id="repo_progress_agent",
    display_name="Repo Progress",
    description=(
        "Checks each project repo's commits, files, and tests against the "
        "deadlines due soon, and reports whether each assignment is done, on "
        "track, behind, or not started."
    ),
    required_resource_tags=["project-code"],
    optional_upstream_agents=["deadline_agent"],
    output_archetype="status_item",
    trigger="on_resource_change",
    cacheable=True,
    dashboard_widget=False,
    tools=["list_files", "read_file", "git_log"],
)

DAYS_BEFORE = 7
DAYS_AFTER = 30
MAX_STEPS = 8
MAX_FILE_CHARS = 2_000
MAX_QUOTE_CHARS = 150


def _today() -> date:
    """Today's date. One function, so tests can pin it."""
    return date.today()


# ── structured output ───────────────────────────────────────────────────────


class _RepoProgressCard(BaseModel):
    deadline_index: int
    state: Literal["done", "on_track", "behind", "not_started"]
    detail: str
    commit_ids: list[str] = Field(default_factory=list)
    file_ids: list[str] = Field(default_factory=list)
    quote: str | None = None


class _RepoProgressCards(BaseModel):
    cards: list[_RepoProgressCard]


# ── prompts ─────────────────────────────────────────────────────────────────

_INVESTIGATE_PROMPT = """{notice}

Today is {today}. You are checking a student team's project repository for
progress on these course deadlines:

{deadlines}

Use the tools to inspect the repository: recent commits (git_log), the files
(list_files), and the code and tests (read_file). Consider only the
assignments this repository is for. When you are done, write short findings
for each of those assignments, naming the commits and files you relied on.
"""

_STRUCTURE_PROMPT = """{notice}

Today is {today}. Turn the findings about one project repository into status
cards, one per deadline this repository is for. Skip deadlines it is not for.

DEADLINES (refer to them by number):
{deadlines}

FINDINGS from the investigation:
{findings}

DIGEST of what the tools returned. Commit lines are numbered C1, C2, ...;
files are numbered F1, F2, ...:
{digest}

For each card:
- deadline_index: the deadline's number.
- state: done | on_track | behind | not_started.
- detail: one or two sentences on what the repository shows.
- commit_ids: ids (such as "C1") of the commits that support the state.
- file_ids: ids (such as "F2") of the files that support the state.
- quote: optional. A short phrase (at most {max_quote} characters) copied
  exactly from the text of one of the files in file_ids.
The verifier sees only the cited commit lines, file paths and quote, so the
detail must state only what those show.
Use only ids from the digest. A card with no supporting commit or file is
dropped, except a not_started card, which may cite nothing.
"""


# ── the run ─────────────────────────────────────────────────────────────────


def run(ctx: AgentContext) -> list[dict]:
    today = _today()
    deadlines = _deadlines_in_window(ctx.upstream.get("deadline_agent", []), today)
    repos = _repos(ctx.resources.get("project-code", []))
    if not deadlines or not repos:
        return []

    # Candidate payloads per deadline index, in repo order.
    candidates: dict[int, list[dict]] = {}
    failures: list[str] = []
    for resource_id, items in repos.items():
        # Read only: this session belongs to the harness, which commits.
        resource = ctx.llm.db.get(Resource, resource_id)
        credential_ref = resource.credential_ref if resource else None
        try:
            clone = clone_or_pull(ctx.llm.db, items[0].locator, credential_ref)
        except Exception as exc:
            # clone_or_pull already removed any token from the message.
            logger.warning("Skipped repo %s: %s", items[0].locator, exc)
            failures.append(str(exc))
            continue
        for index, payload in _report_repo(ctx, clone, items, deadlines, today):
            candidates.setdefault(index, []).append(payload)

    # One card per deadline across repos: real proof beats absence evidence.
    payloads = [
        next((p for p in found if "checked" not in _repo_evidence(p)), found[0])
        for found in candidates.values()
    ]
    if not payloads and failures:
        raise RuntimeError("Could not pull the project repo: " + "; ".join(failures))
    return payloads


def _deadlines_in_window(deadlines: list[dict], today: date) -> list[dict]:
    first, last = (
        today - timedelta(days=DAYS_BEFORE),
        today + timedelta(days=DAYS_AFTER),
    )
    kept = []
    for d in deadlines:
        try:
            due = date.fromisoformat(d.get("date"))
        except (TypeError, ValueError):
            continue
        if first <= due <= last and _has_excerpt(d):
            kept.append(d)
    return kept


def _has_excerpt(deadline: dict) -> bool:
    """True if the first source_ref, which every card copies, has an excerpt."""
    refs = deadline.get("source_refs") or []
    excerpt = refs[0].get("excerpt") if refs and isinstance(refs[0], dict) else None
    return isinstance(excerpt, str) and bool(excerpt.strip())


def _repos(items: list[ResourceItemView]) -> dict[int, list[ResourceItemView]]:
    """Repo items grouped by resource, each group in id order."""
    repos: dict[int, list[ResourceItemView]] = {}
    for item in sorted(items, key=lambda i: i.id):
        if item.kind == "repo":
            repos.setdefault(item.resource_id, []).append(item)
    return repos


def _report_repo(
    ctx: AgentContext,
    clone: Path,
    items: list[ResourceItemView],
    deadlines: list[dict],
    today: date,
) -> list[tuple[int, dict]]:
    """(deadline index, payload) for the first proven card per deadline."""
    numbered = wrap_untrusted(_number_deadlines(deadlines), source="deadline_agent")
    loop = run_tool_loop(
        ctx,
        _INVESTIGATE_PROMPT.format(
            notice=UNTRUSTED_NOTICE, today=today.isoformat(), deadlines=numbered
        ),
        repo_tools(clone),
        max_steps=MAX_STEPS,
    )
    digest = _Digest.from_loop(loop)
    # Runs even when the loop hit the step limit with no findings: the
    # digest alone can ground a card.
    result = ctx.llm.generate(
        _STRUCTURE_PROMPT.format(
            notice=UNTRUSTED_NOTICE,
            today=today.isoformat(),
            deadlines=numbered,
            findings=wrap_untrusted(loop.text, source="tool loop findings"),
            digest=wrap_untrusted(digest.render(), source="repo tool results"),
            max_quote=MAX_QUOTE_CHARS,
        ),
        response_schema=_RepoProgressCards,
    )

    payloads: list[tuple[int, dict]] = []
    reported: set[int] = set()
    for card in result.parsed.cards:
        if not 1 <= card.deadline_index <= len(deadlines):
            continue
        if card.deadline_index in reported:
            continue
        d = deadlines[card.deadline_index - 1]
        evidence = _evidence(card, digest, d, items[0].locator, today)
        if evidence is None:
            continue
        reported.add(card.deadline_index)
        payloads.append((card.deadline_index, _payload(card, d, evidence, items)))
    return payloads


def _number_deadlines(deadlines: list[dict]) -> str:
    return "\n".join(
        f"{n}. {d.get('title', '')} (due {d['date']}): {d.get('description', '')}"
        for n, d in enumerate(deadlines, start=1)
    )


# ── the digest ──────────────────────────────────────────────────────────────


@dataclass
class _Digest:
    """Numbered copy of the loop's ok results: commit lines and file paths."""

    commits: list[str] = field(default_factory=list)
    files: list[str] = field(default_factory=list)
    # Text of each non-dot file read_file returned, capped at MAX_FILE_CHARS.
    # Dotfile text (such as .env) is never stored, so never shown or quoted.
    texts: dict[str, str] = field(default_factory=dict)

    @classmethod
    def from_loop(cls, loop: ToolLoopResult) -> "_Digest":
        digest = cls()
        for call in loop.calls:
            if call.status != "ok" or not call.result:
                continue
            if call.name == "git_log":
                for line in call.result.get("commits", []):
                    digest._add(digest.commits, line)
            elif call.name == "list_files":
                for path in call.result.get("files", []):
                    digest._add(digest.files, path)
            elif call.name == "read_file":
                path = call.result.get("path", "")
                digest._add(digest.files, path)
                if not _is_dotfile(path):
                    content = call.result.get("content", "")
                    digest.texts.setdefault(path, content[:MAX_FILE_CHARS])
        return digest

    @staticmethod
    def _add(entries: list[str], value: object) -> None:
        if isinstance(value, str) and value and value not in entries:
            entries.append(value)

    def commit(self, commit_id: str) -> str | None:
        return _by_id(self.commits, "C", commit_id)

    def file(self, file_id: str) -> str | None:
        return _by_id(self.files, "F", file_id)

    def render(self) -> str:
        lines = ["COMMITS:"]
        lines += [f"C{n}: {c}" for n, c in enumerate(self.commits, start=1)] or [
            "(none)"
        ]
        lines.append("FILES:")
        if not self.files:
            lines.append("(none)")
        for n, path in enumerate(self.files, start=1):
            if path in self.texts:
                lines.append(f"F{n}: {path} (read)\n--- text ---\n{self.texts[path]}")
            elif _is_dotfile(path):
                lines.append(f"F{n}: {path} (text withheld)")
            else:
                lines.append(f"F{n}: {path}")
        return "\n".join(lines)


def _by_id(entries: list[str], prefix: str, entry_id: str) -> str | None:
    match = re.fullmatch(rf"{prefix}([1-9][0-9]*)", entry_id.strip())
    if not match:
        return None
    index = int(match.group(1)) - 1
    return entries[index] if index < len(entries) else None


# ── evidence and payload ────────────────────────────────────────────────────


def _evidence(
    card: _RepoProgressCard,
    digest: _Digest,
    deadline: dict,
    repo: str,
    today: date,
) -> dict | None:
    """The proof for one card, copied from the digest; None if it has none."""
    commits = _unique(digest.commit(i) for i in card.commit_ids)
    paths = _unique(digest.file(i) for i in card.file_ids)
    quote = _kept_quote(card.quote, paths, digest)

    evidence: dict = {}
    if commits:
        evidence["commits"] = commits
    if paths:
        evidence["paths"] = paths
    if quote:
        evidence["quote"] = quote
    if not evidence:
        # Absence evidence needs a real check: something the tools returned.
        if card.state != "not_started" or not (digest.commits or digest.files):
            return None
        evidence = {
            "checked": f"last {len(digest.commits)} commits, {len(digest.files)} files"
        }
    evidence["repo"] = repo
    evidence["as_of"] = today.isoformat()
    evidence["due_date"] = deadline["date"]
    return evidence


def _unique(values) -> list[str]:
    kept: list[str] = []
    for value in values:
        if value is not None and value not in kept:
            kept.append(value)
    return kept


def _kept_quote(quote: str | None, paths: list[str], digest: _Digest) -> str | None:
    """`quote` if it appears in the read text of a cited file.

    Dotfiles have no text in the digest, so a quote never comes from one.
    """
    if not quote or not quote.strip() or len(quote) > MAX_QUOTE_CHARS:
        return None
    for path in paths:
        if path not in digest.texts:
            continue
        if _normalize(quote) in _normalize(digest.texts[path]):
            return quote
    return None


def _is_dotfile(path: str) -> bool:
    return any(part.startswith(".") for part in Path(path).parts)


def _repo_evidence(payload: dict) -> dict:
    return payload["source_refs"][1]["evidence"]


def _normalize(text: str) -> str:
    # Same rule as the verifier's excerpt check (app/core/verifier.py).
    return re.sub(r"\s+", " ", text).lower().strip()


def _payload(
    card: _RepoProgressCard,
    deadline: dict,
    evidence: dict,
    items: list[ResourceItemView],
) -> dict:
    deadline_ref = deadline["source_refs"][0]
    first_path = (evidence.get("paths") or [None])[0]
    repo_item = next((i for i in items if i.path == first_path), items[0])
    return {
        "label": deadline["title"],
        "detail": card.detail,
        "state": card.state,
        "due_date": deadline["date"],
        "source_refs": [
            {
                "resource_item_id": deadline_ref["resource_item_id"],
                "excerpt": deadline_ref["excerpt"],
            },
            {"resource_item_id": repo_item.id, "evidence": evidence},
        ],
    }
