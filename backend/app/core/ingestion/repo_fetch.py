"""GitLab repo fetching — public repos work as-is; private repos use SecretStore.

A repo resource with no `credential_ref` is treated as public and cloned
anonymously. A private repo carries a `credential_ref`, and that path gets
a PAT from `SecretStore.get`, which raises SecretStoreError with a fix-it
message when no token is saved. The rest of the pipeline (walking
files, per-file classification) is shared by both paths.

SECURITY: the token never goes in the clone URL. Git saves the remote URL
in the clone's .git/config, so a token there would sit on disk in plaintext.
It is passed to each git process as an HTTP header through environment
config instead (not argv, so it doesn't show in a process listing). Never
persist, print, or log the token.
"""

import base64
import os
import shutil
import subprocess
from pathlib import Path
from urllib.parse import urlparse

from sqlalchemy.orm import Session

from app.config import get_settings
from app.core.secret_store import SecretStore

# Files worth extracting text from when walking a repo.
DOC_SUFFIXES = {".md", ".txt", ".markdown", ".rst", ".pdf"}
SKIP_DIRS = {".git", "node_modules", "__pycache__", "dist", ".venv", "venv"}


def _git_env(token: str | None) -> dict[str, str]:
    """Environment for a git process, carrying the PAT as an auth header.

    GitLab accepts HTTP Basic auth with user `oauth2` and the PAT as the
    password. GIT_CONFIG_* applies the header to this one process only;
    nothing is written to the clone's .git/config.
    """
    env = dict(os.environ)
    # Never wait for a typed password: no one is there to type it, and the job
    # would hang. git fails at once instead, and clone_or_pull explains why.
    env["GIT_TERMINAL_PROMPT"] = "0"
    if token:
        basic = base64.b64encode(f"oauth2:{token}".encode()).decode()
        env.update(
            {
                "GIT_CONFIG_COUNT": "1",
                "GIT_CONFIG_KEY_0": "http.extraHeader",
                "GIT_CONFIG_VALUE_0": f"Authorization: Basic {basic}",
            }
        )
    return env


def local_clone_path(repo_url: str) -> Path:
    """Where clone_or_pull() keeps the local clone of `repo_url`."""
    return Path(get_settings().repo_clone_dir) / _slug(repo_url)


def clone_or_pull(db: Session, repo_url: str, credential_ref: str | None) -> Path:
    """Clone the repo (or pull if already cloned); returns the local path.

    `credential_ref=None` means a public repo — cloned anonymously, no
    SecretStore involved. Private repositories use the stored credential.
    """
    token = SecretStore(db).get(credential_ref) if credential_ref else None
    dest = local_clone_path(repo_url)
    course_id = db.info.get("course_id", 1)
    if course_id != 1:
        dest = dest.parent / f"course-{course_id}" / dest.name
    # Remembered so a timed-out clone (not a pull) can be cleaned up below.
    cloning = not (dest / ".git").exists()
    if (dest / ".git").exists():
        command = ["git", "-C", str(dest), "pull", "--ff-only"]
    else:
        dest.parent.mkdir(parents=True, exist_ok=True)
        command = ["git", "clone", repo_url, str(dest)]
    timeout = get_settings().git_timeout_seconds
    try:
        result = subprocess.run(
            command,
            capture_output=True,
            text=True,
            env=_git_env(token),
            timeout=timeout,
        )
    except subprocess.TimeoutExpired:
        if cloning:
            # A killed clone can leave a partial dest/.git, and the next call
            # would then pull that broken clone. Remove it so re-ingesting
            # clones fresh. A timed-out pull keeps the existing clone.
            shutil.rmtree(dest, ignore_errors=True)
        # Build the message from the URL alone: the exception's own text
        # and output are never surfaced, so the token cannot leak.
        raise RuntimeError(
            f"git took longer than {timeout} seconds for {repo_url} and was "
            "stopped. Check that the GitLab host is reachable, then re-ingest "
            "this repo. For a very large repo, raise GIT_TIMEOUT_SECONDS."
        ) from None
    if result.returncode != 0:
        # stderr may echo the remote URL — scrub before surfacing.
        message = result.stderr.replace(token, "***") if token else result.stderr
        if _is_auth_failure(message):
            raise RuntimeError(_auth_failure_hint(repo_url, has_token=bool(token)))
        raise RuntimeError(f"git failed for {repo_url}: {message}")
    return dest


# What git prints when the server refuses the login or git would need to ask.
_AUTH_FAILURE_MARKERS = (
    "authentication failed",
    "could not read username",
    "terminal prompts disabled",
    "http basic: access denied",
    "the requested url returned error: 401",
    "the requested url returned error: 403",
)


def _is_auth_failure(stderr: str) -> bool:
    lowered = stderr.lower()
    return any(marker in lowered for marker in _AUTH_FAILURE_MARKERS)


def _auth_failure_hint(repo_url: str, has_token: bool) -> str:
    """A fix-it message for a refused login. It never contains the token."""
    if has_token:
        return (
            f"GitLab rejected the saved token for {repo_url}. It may be wrong, "
            "expired, or missing the read_repository scope. Replace it on the "
            "Resources page, then re-ingest this repo."
        )
    return (
        f"{repo_url} needs a login. If it is private, add it again with "
        "Private repo checked and save a GitLab token on the Resources page."
    )


def _slug(repo_url: str) -> str:
    return urlparse(repo_url).path.strip("/").replace("/", "__").removesuffix(".git")


def walk_repo(repo_path: Path) -> list[dict]:
    """List the repo's taggable sub-items.

    Doc-like files get their text extracted for LLM classification; other
    files are listed with empty content and can be classified
    deterministically (in a project repo they default to `project-code`).
    """
    from app.core.ingestion.extract import MAX_CONTENT_CHARS, extract_file

    items: list[dict] = []
    for path in sorted(repo_path.rglob("*")):
        if not path.is_file():
            continue
        if any(part in SKIP_DIRS for part in path.parts):
            continue
        rel = str(path.relative_to(repo_path))
        entry = {"path": rel, "title": path.name, "content": ""}
        if path.suffix.lower() in DOC_SUFFIXES:
            try:
                entry["content"] = extract_file(str(path))[:MAX_CONTENT_CHARS]
            except Exception:
                pass
        items.append(entry)
    return items


def repo_git_evidence(repo_path: Path) -> dict:
    """Structured git metadata for `project-code` items (the evidence
    source_refs carry instead of a prose excerpt)."""

    def _git(*args: str) -> str:
        out = subprocess.run(
            ["git", "-C", str(repo_path), *args], capture_output=True, text=True
        )
        return out.stdout.strip()

    return {
        "head_sha": _git("rev-parse", "HEAD"),
        "head_date": _git("log", "-1", "--format=%cI"),
        "commit_count": _git("rev-list", "--count", "HEAD"),
        "recent_commits": _git("log", "-5", "--format=%h %cI %s").splitlines(),
    }
