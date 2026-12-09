"""resolve_inside and the repo tools: every path stays inside the repo and out of .git/.

Attack tests use the paths a hijacked model would ask for. Allow tests prove the
check is not so strict that it blocks normal repo paths. Tool tests prove that
list_files and read_file apply the same rule.
"""

import os
from pathlib import Path

import pytest

from app.core.tools import ToolRefused, repo_tools, resolve_inside


@pytest.fixture
def repo(tmp_path):
    root = tmp_path / "repo"
    (root / "src").mkdir(parents=True)
    (root / "src" / "a.py").write_text("print('hi')")
    (root / "README.md").write_text("readme")
    (root / ".git").mkdir()
    (root / ".git" / "config").write_text("[remote]")
    (root / ".gitignore").write_text("*.pyc")
    (tmp_path / "outside").mkdir()
    (tmp_path / "outside" / "secret.txt").write_text("secret")
    return root


def tool(root, name):
    return next(t for t in repo_tools(root) if t.name == name).handler


# resolve_inside: allowed paths


def test_empty_path_means_the_root(repo):
    assert resolve_inside(repo, "") == repo.resolve()


@pytest.mark.parametrize(
    ("relative", "expected"),
    [
        ("src/a.py", "src/a.py"),
        ("src/../README.md", "README.md"),
        (".gitignore", ".gitignore"),
        ("src/not_created_yet.py", "src/not_created_yet.py"),
    ],
)
def test_paths_inside_the_repo_are_allowed(repo, relative, expected):
    assert resolve_inside(repo, relative) == repo.resolve() / expected


def test_symlink_that_stays_inside_is_allowed(repo):
    os.symlink(repo / "src", repo / "code")

    assert resolve_inside(repo, "code/a.py") == repo.resolve() / "src" / "a.py"


def test_root_reached_through_a_symlink_still_works(repo, tmp_path):
    linked_root = tmp_path / "linked-repo"
    os.symlink(repo, linked_root)

    assert resolve_inside(linked_root, "src/a.py") == repo.resolve() / "src" / "a.py"


# resolve_inside: refused paths


def test_absolute_path_is_refused(repo):
    with pytest.raises(ToolRefused):
        resolve_inside(repo, "/etc/passwd")


def test_absolute_path_is_refused_even_when_it_points_inside(repo):
    with pytest.raises(ToolRefused):
        resolve_inside(repo, str(repo.resolve() / "src" / "a.py"))


@pytest.mark.parametrize(
    "relative",
    [
        "../outside/secret.txt",
        "src/../../x",
        # A sibling whose name starts with the repo's name defeats a text-prefix check.
        "../repo-evil/secret.txt",
    ],
)
def test_paths_that_climb_out_are_refused(repo, relative):
    with pytest.raises(ToolRefused):
        resolve_inside(repo, relative)


def test_symlink_that_leads_out_is_refused(repo):
    os.symlink(repo.parent / "outside", repo / "escape")

    with pytest.raises(ToolRefused):
        resolve_inside(repo, "escape/secret.txt")


def test_chained_symlinks_that_lead_out_are_refused(repo):
    os.symlink(repo.parent / "outside", repo / "l1")
    os.symlink(repo / "l1", repo / "l2")

    with pytest.raises(ToolRefused):
        resolve_inside(repo, "l2/secret.txt")


def test_dangling_symlink_that_leads_out_is_refused(repo):
    os.symlink("/nonexistent/target", repo / "dangling")

    with pytest.raises(ToolRefused):
        resolve_inside(repo, "dangling")


@pytest.mark.parametrize(
    "relative",
    [
        ".git",
        ".git/config",
        "src/../.git/config",
        ".GIT/config",
        "vendor/lib/.git/config",
    ],
)
def test_paths_into_git_are_refused(repo, relative):
    with pytest.raises(ToolRefused):
        resolve_inside(repo, relative)


def test_git_as_a_file_is_refused(tmp_path):
    root = tmp_path / "worktree"
    root.mkdir()
    (root / ".git").write_text("gitdir: /elsewhere/.git/worktrees/x")

    with pytest.raises(ToolRefused):
        resolve_inside(root, ".git")


def test_symlink_into_git_is_refused(repo):
    os.symlink(repo / ".git", repo / "meta")

    with pytest.raises(ToolRefused):
        resolve_inside(repo, "meta/config")


@pytest.mark.parametrize("relative", ["src/a.py\x00.txt", "loop/x"])
def test_bad_paths_are_refused_not_crashed(repo, relative):
    os.symlink(repo / "loop", repo / "loop")

    with pytest.raises(ToolRefused):
        resolve_inside(repo, relative)


# The repo tools use the same rule


def test_read_file_refuses_an_escape(repo):
    with pytest.raises(ToolRefused):
        tool(repo, "read_file")({"path": "../outside/secret.txt"})


@pytest.mark.parametrize("path", ["../outside", ".git"])
def test_list_files_refuses_an_escape_or_git(repo, path):
    with pytest.raises(ToolRefused):
        tool(repo, "list_files")({"path": path})


def test_list_files_hides_git_and_links_that_lead_out(repo):
    os.symlink(repo.parent / "outside" / "secret.txt", repo / "s.txt")
    os.symlink(repo / ".git" / "config", repo / "g.txt")

    files = tool(repo, "list_files")({"path": ""})["files"]

    assert sorted(files) == [".gitignore", "README.md", "src/a.py"]


def test_tools_work_through_a_symlinked_root(repo, tmp_path):
    linked_root = tmp_path / "linked-repo"
    os.symlink(repo, linked_root)

    assert tool(linked_root, "read_file")({"path": "src/a.py"})["content"] == (
        "print('hi')"
    )
    assert "src/a.py" in tool(linked_root, "list_files")({"path": ""})["files"]


def test_tools_work_with_a_relative_root(repo, monkeypatch):
    monkeypatch.chdir(repo.parent)

    result = tool(Path("repo"), "read_file")({"path": "src/a.py"})

    assert result["path"] == "src/a.py"


def test_list_files_works_under_a_folder_named_venv(tmp_path):
    root = tmp_path / "venv" / "repo"
    root.mkdir(parents=True)
    (root / "a.txt").write_text("a")

    assert tool(root, "list_files")({"path": ""})["files"] == ["a.txt"]
