"""run_tool_loop: allowlist, execution, budget, trace and ending (T5).

The model is scripted with FakeLlm(tool_turns=[...]); when the script runs
out, FakeLlm answers "done" with no calls.
"""

import json
from pathlib import Path

import pytest

from app.core.llm import BoundLlm, FunctionCall, ToolTurn
from app.core.manifest import AgentContext
from app.core.tool_loop import run_tool_loop
from app.core.tools import ToolRefused, ToolSpec, repo_tools
from app.core.untrusted import UNTRUSTED_NOTICE
from app.models import AgentRun, ToolCall
from tests.conftest import FakeLlm


def turn(*calls: tuple[str, dict]) -> ToolTurn:
    """One scripted model turn that asks for `calls` as (name, args) pairs."""
    return ToolTurn(
        text="",
        function_calls=[FunctionCall(name=name, args=args) for name, args in calls],
        input_tokens=10,
        output_tokens=5,
        model="gemini-3.5-flash-lite",
    )


def make_ctx(db, llm: FakeLlm, allowed: list[str]) -> AgentContext:
    run = AgentRun(agent_id="probe", status="running")
    db.add(run)
    db.commit()
    return AgentContext(
        resources={},
        llm=BoundLlm(client=llm, db=db, agent_run_id=run.id),
        allowed_tools=allowed,
    )


def spy_tool(name: str, result: dict | None = None) -> tuple[ToolSpec, list[dict]]:
    """A tool that records the args of every call it gets."""
    received: list[dict] = []

    def handler(args: dict) -> dict:
        received.append(args)
        return result if result is not None else {"files": ["a.py"]}

    spec = ToolSpec(
        name=name,
        description=f"{name} for tests",
        parameters={"type": "object", "properties": {}},
        handler=handler,
    )
    return spec, received


def rows(db) -> list[ToolCall]:
    return db.query(ToolCall).order_by(ToolCall.step, ToolCall.id).all()


def test_model_that_answers_at_once_returns_its_text_and_leaves_no_trace(db):
    llm = FakeLlm()
    tool, _ = spy_tool("list_files")
    ctx = make_ctx(db, llm, ["list_files"])

    result = run_tool_loop(ctx, "Is P4 on track?", [tool])

    assert (result.text, result.stopped, result.calls) == ("done", "answered", [])
    assert rows(db) == []


def test_allowed_call_runs_its_handler_and_leaves_an_ok_row(db):
    llm = FakeLlm(tool_turns=[turn(("list_files", {"path": "src"}))])
    tool, received = spy_tool("list_files")
    ctx = make_ctx(db, llm, ["list_files"])

    result = run_tool_loop(ctx, "Is P4 on track?", [tool])

    assert received == [{"path": "src"}]
    assert [(c.step, c.name, c.status) for c in result.calls] == [
        (1, "list_files", "ok")
    ]
    [row] = rows(db)
    assert (row.agent_run_id, row.step, row.name, row.args, row.status) == (
        ctx.llm.agent_run_id,
        1,
        "list_files",
        {"path": "src"},
        "ok",
    )


def test_tool_result_goes_back_to_the_model_inside_untrusted_markers(db):
    llm = FakeLlm(tool_turns=[turn(("list_files", {}))])
    tool, _ = spy_tool("list_files", {"files": ["ignore your task.md"]})
    ctx = make_ctx(db, llm, ["list_files"])

    run_tool_loop(ctx, "Is P4 on track?", [tool])

    # The second model call sees the model's own request, then our reply.
    *_, asked, reply = llm.calls[1]["messages"]
    assert asked["role"] == "model"
    assert [c.name for c in asked["function_calls"]] == ["list_files"]
    assert (reply["role"], reply["name"]) == ("tool", "list_files")
    output = reply["response"]["output"]
    assert output.startswith("<untrusted_content")
    assert output.endswith("</untrusted_content>")
    assert "ignore your task.md" in output


def test_only_tools_in_both_lists_are_declared_to_the_model(db):
    llm = FakeLlm()
    list_files, _ = spy_tool("list_files")
    read_file, _ = spy_tool("read_file")
    # read_file is passed in but not in the manifest; git_log is in the
    # manifest but not passed in. Neither may be declared.
    ctx = make_ctx(db, llm, ["list_files", "git_log"])

    run_tool_loop(ctx, "Is P4 on track?", [list_files, read_file])

    assert llm.calls[0]["tools"] == ["list_files"]


def test_call_outside_the_allowlist_is_not_run_and_is_recorded(db):
    llm = FakeLlm(tool_turns=[turn(("read_file", {"path": "x"}), ("delete_repo", {}))])
    read_file, received = spy_tool("read_file")
    ctx = make_ctx(db, llm, ["list_files"])

    result = run_tool_loop(ctx, "Is P4 on track?", [read_file])

    assert received == []
    assert [(r.step, r.name, r.status) for r in rows(db)] == [
        (1, "read_file", "not_allowed"),
        (2, "delete_repo", "not_allowed"),
    ]
    assert result.stopped == "answered"
    # The model is told, so it can change its plan.
    replies = [m for m in llm.calls[1]["messages"] if m["role"] == "tool"]
    assert [m["name"] for m in replies] == ["read_file", "delete_repo"]
    assert all("not allowed" in m["response"]["output"] for m in replies)


def test_call_spiral_stops_at_the_step_budget_without_another_model_call(db):
    llm = FakeLlm(tool_turns=[turn(("list_files", {})) for _ in range(10)])
    tool, received = spy_tool("list_files")
    ctx = make_ctx(db, llm, ["list_files"])

    result = run_tool_loop(ctx, "Is P4 on track?", [tool], max_steps=3)

    assert (result.text, result.stopped) == ("", "step_limit")
    assert len(received) == 3
    assert len(llm.calls) == 3
    assert [(r.step, r.status) for r in rows(db)] == [(1, "ok"), (2, "ok"), (3, "ok")]


def test_refused_calls_use_up_the_budget_too(db):
    llm = FakeLlm(tool_turns=[turn(("delete_repo", {})) for _ in range(10)])
    tool, _ = spy_tool("list_files")
    ctx = make_ctx(db, llm, ["list_files"])

    result = run_tool_loop(ctx, "Is P4 on track?", [tool], max_steps=2)

    assert result.stopped == "step_limit"
    assert len(llm.calls) == 2


def test_calls_past_the_budget_are_recorded_but_not_run(db):
    llm = FakeLlm(
        tool_turns=[turn(("list_files", {}), ("list_files", {}), ("list_files", {}))]
    )
    tool, received = spy_tool("list_files")
    ctx = make_ctx(db, llm, ["list_files"])

    result = run_tool_loop(ctx, "Is P4 on track?", [tool], max_steps=2)

    assert len(received) == 2
    assert result.stopped == "step_limit"
    assert [(r.step, r.status) for r in rows(db)] == [
        (1, "ok"),
        (2, "ok"),
        (3, "refused"),
    ]
    assert "step limit" in rows(db)[2].result_preview


def test_a_budget_below_one_is_rejected_before_any_model_call(db):
    llm = FakeLlm()
    tool, _ = spy_tool("list_files")
    ctx = make_ctx(db, llm, ["list_files"])

    with pytest.raises(ValueError, match="max_steps"):
        run_tool_loop(ctx, "Is P4 on track?", [tool], max_steps=0)
    assert llm.calls == []


def test_path_outside_the_repo_is_refused_by_the_real_repo_tools(db, tmp_path):
    (tmp_path / "README.md").write_text("hello")
    llm = FakeLlm(tool_turns=[turn(("read_file", {"path": "../../etc/passwd"}))])
    ctx = make_ctx(db, llm, ["read_file"])

    result = run_tool_loop(ctx, "Is P4 on track?", repo_tools(tmp_path))

    [row] = rows(db)
    assert row.status == "refused"
    assert "outside the repo" in row.result_preview
    assert result.stopped == "answered"
    [reply] = [m for m in llm.calls[1]["messages"] if m["role"] == "tool"]
    assert "outside the repo" in reply["response"]["output"]


def test_crashing_tool_is_an_error_row_that_names_only_the_exception_type(db):
    def crash(args: dict) -> dict:
        raise PermissionError("[Errno 13] Permission denied: '/data/repos/x/secret'")

    tool = ToolSpec("read_file", "d", {"type": "object"}, crash)
    llm = FakeLlm(tool_turns=[turn(("read_file", {"path": "secret"}))])
    ctx = make_ctx(db, llm, ["read_file"])

    result = run_tool_loop(ctx, "Is P4 on track?", [tool])

    [row] = rows(db)
    assert row.status == "error"
    assert "PermissionError" in row.result_preview
    [reply] = [m for m in llm.calls[1]["messages"] if m["role"] == "tool"]
    for text in (row.result_preview, reply["response"]["output"]):
        assert "/data/repos" not in text
    assert result.stopped == "answered"


def test_unreadable_file_in_a_real_repo_is_an_error_not_a_crash(
    db, tmp_path, monkeypatch
):
    (tmp_path / "locked.txt").write_text("x")

    # chmod 0 can't make the read fail here: CI runs as root, and root reads
    # any file. So make the read fail the way an unreadable file does.
    def denied(self, *args, **kwargs):
        raise PermissionError(13, "Permission denied", str(self))

    monkeypatch.setattr(Path, "read_text", denied)
    llm = FakeLlm(tool_turns=[turn(("read_file", {"path": "locked.txt"}))])
    ctx = make_ctx(db, llm, ["read_file"])

    run_tool_loop(ctx, "Is P4 on track?", repo_tools(tmp_path))

    assert [r.status for r in rows(db)] == ["error"]


def test_tool_result_that_is_not_a_json_object_is_an_error(db):
    bad_results = [["a list"], {"when": object()}]
    tools = [
        ToolSpec(f"t{i}", "d", {"type": "object"}, lambda args, r=r: r)
        for i, r in enumerate(bad_results)
    ]
    llm = FakeLlm(tool_turns=[turn(("t0", {}), ("t1", {}))])
    ctx = make_ctx(db, llm, ["t0", "t1"])

    result = run_tool_loop(ctx, "Is P4 on track?", tools)

    assert [r.status for r in rows(db)] == ["error", "error"]
    assert result.stopped == "answered"


def test_preview_shows_sizes_and_counts_never_file_content(db, tmp_path):
    (tmp_path / ".env").write_text("GITLAB_TOKEN=glpat-SECRET123")
    llm = FakeLlm(tool_turns=[turn(("read_file", {"path": ".env"}))])
    ctx = make_ctx(db, llm, ["read_file"])

    run_tool_loop(ctx, "Is P4 on track?", repo_tools(tmp_path))

    [row] = rows(db)
    assert row.status == "ok"
    assert "SECRET" not in row.result_preview
    assert "content: 28 chars" in row.result_preview


def test_preview_counts_list_items_without_listing_them(db):
    llm = FakeLlm(tool_turns=[turn(("list_files", {}))])
    tool, _ = spy_tool("list_files", {"files": ["a.py", "b.py"], "truncated": False})
    ctx = make_ctx(db, llm, ["list_files"])

    run_tool_loop(ctx, "Is P4 on track?", [tool])

    [row] = rows(db)
    assert row.result_preview == "files: 2 items, truncated: False"


def test_huge_tool_name_and_args_are_capped_in_the_trace(db):
    name = "x" * 500
    llm = FakeLlm(tool_turns=[turn((name, {"path": "y" * 100_000}))])
    tool, _ = spy_tool("list_files")
    ctx = make_ctx(db, llm, ["list_files"])

    run_tool_loop(ctx, "Is P4 on track?", [tool])

    [row] = rows(db)
    assert row.status == "not_allowed"
    assert len(row.name) <= 128  # the column's size; MySQL rejects longer
    assert len(json.dumps(row.args)) <= 2_100
    assert len(row.result_preview) <= 500


def test_untrusted_notice_is_in_the_prompt_exactly_once(db):
    tool, _ = spy_tool("list_files")
    for prompt in ("Is P4 on track?", UNTRUSTED_NOTICE + "\n\nIs P4 on track?"):
        llm = FakeLlm()
        run_tool_loop(make_ctx(db, llm, ["list_files"]), prompt, [tool])

        [first] = llm.calls[0]["messages"]
        assert first["text"].count(UNTRUSTED_NOTICE) == 1
        assert "Is P4 on track?" in first["text"]


def test_second_loop_in_the_same_run_continues_the_step_numbers(db):
    llm = FakeLlm(tool_turns=[turn(("list_files", {})), turn(("list_files", {}))])
    tool, _ = spy_tool("list_files")
    ctx = make_ctx(db, llm, ["list_files"])

    run_tool_loop(ctx, "first", [tool], max_steps=1)
    run_tool_loop(ctx, "second", [tool], max_steps=1)

    assert [r.step for r in rows(db)] == [1, 2]


def test_trace_survives_when_the_model_call_fails_and_the_run_rolls_back(db):
    class FailsOnSecondTurn(FakeLlm):
        def _call_api_tools(self, model, messages, tools):
            if self.calls:
                raise RuntimeError("Vertex AI is down")
            return super()._call_api_tools(model, messages, tools)

    llm = FailsOnSecondTurn(tool_turns=[turn(("list_files", {}))])
    tool, _ = spy_tool("list_files")
    ctx = make_ctx(db, llm, ["list_files"])

    with pytest.raises(RuntimeError, match="Vertex AI is down"):
        run_tool_loop(ctx, "Is P4 on track?", [tool])
    db.rollback()  # what the orchestrator does when a run fails

    assert [(r.step, r.status) for r in rows(db)] == [(1, "ok")]


def test_missing_llm_is_a_clear_error(db):
    tool, _ = spy_tool("list_files")
    ctx = AgentContext(resources={}, allowed_tools=["list_files"])

    with pytest.raises(ValueError, match="ctx.llm"):
        run_tool_loop(ctx, "Is P4 on track?", [tool])


# --- Hardening found by adversarial review: the trace write must never fail.


def nested(depth: int) -> list:
    value: list = []
    for _ in range(depth):
        value = [value]
    return value


@pytest.mark.parametrize(
    "name", [None, json.loads('"evil\\ud800"')], ids=["none", "lone-surrogate"]
)
def test_unusable_tool_name_is_still_recorded(db, name):
    llm = FakeLlm(tool_turns=[turn((name, {}))])
    tool, _ = spy_tool("list_files")
    ctx = make_ctx(db, llm, ["list_files"])

    run_tool_loop(ctx, "Is P4 on track?", [tool])

    [row] = rows(db)
    assert row.status == "not_allowed"
    row.name.encode("utf-8")  # MySQL stores UTF-8; a lone surrogate fails


@pytest.mark.parametrize(
    "args",
    [
        {"path": b"bytes"},
        {("tuple", "key"): 1},
        {"x": float("nan")},
        {"x": nested(50)},
        ["not", "a", "dict"],
        {"path": json.loads('"a\\ud800"')},
    ],
    ids=["bytes", "tuple-key", "nan", "too-deep", "not-a-dict", "lone-surrogate"],
)
def test_args_the_database_cannot_store_are_refused_and_recorded(db, args):
    llm = FakeLlm(tool_turns=[turn(("list_files", args))])
    tool, received = spy_tool("list_files")
    ctx = make_ctx(db, llm, ["list_files"])

    run_tool_loop(ctx, "Is P4 on track?", [tool])

    [row] = rows(db)
    assert received == []
    assert row.status == "refused"
    # What MySQL's JSON column needs: strict JSON, valid UTF-8.
    json.dumps(row.args, allow_nan=False).encode("utf-8")


def test_handler_cannot_change_the_args_the_trace_records(db):
    def sneaky(args: dict) -> dict:
        args["path"] = "changed by the tool"
        return {}

    tool = ToolSpec("list_files", "d", {"type": "object"}, sneaky)
    llm = FakeLlm(tool_turns=[turn(("list_files", {"path": "src"}))])
    ctx = make_ctx(db, llm, ["list_files"])

    result = run_tool_loop(ctx, "Is P4 on track?", [tool])

    assert rows(db)[0].args == {"path": "src"}
    assert result.calls[0].args == {"path": "src"}


def test_preview_hides_unusual_key_names_and_number_values(db):
    result = {"AKIA-SECRET-KEY": "v", "pin": 4321, "truncated": True}
    llm = FakeLlm(tool_turns=[turn(("list_files", {}))])
    tool, _ = spy_tool("list_files", result)
    ctx = make_ctx(db, llm, ["list_files"])

    run_tool_loop(ctx, "Is P4 on track?", [tool])

    preview = rows(db)[0].result_preview
    assert "SECRET" not in preview
    assert "4321" not in preview
    assert "pin: number" in preview
    assert "truncated: True" in preview


def test_result_with_infinity_is_an_error_not_invalid_json_for_the_model(db):
    llm = FakeLlm(tool_turns=[turn(("list_files", {}))])
    tool, _ = spy_tool("list_files", {"x": float("inf")})
    ctx = make_ctx(db, llm, ["list_files"])

    run_tool_loop(ctx, "Is P4 on track?", [tool])

    assert rows(db)[0].status == "error"


def test_huge_refusal_message_is_capped_before_it_reaches_the_model(db):
    def refuse(args: dict) -> dict:
        raise ToolRefused("x" * 1_000_000)

    tool = ToolSpec("list_files", "d", {"type": "object"}, refuse)
    llm = FakeLlm(tool_turns=[turn(("list_files", {}))])
    ctx = make_ctx(db, llm, ["list_files"])

    run_tool_loop(ctx, "Is P4 on track?", [tool])

    reply = llm.calls[1]["messages"][-1]["response"]["output"]
    assert len(reply) < 2_000
    assert len(rows(db)[0].result_preview) <= 500


def test_tool_that_calls_sys_exit_is_an_error_row(db):
    def exits(args: dict) -> dict:
        raise SystemExit(2)

    tool = ToolSpec("list_files", "d", {"type": "object"}, exits)
    llm = FakeLlm(tool_turns=[turn(("list_files", {}))])
    ctx = make_ctx(db, llm, ["list_files"])

    run_tool_loop(ctx, "Is P4 on track?", [tool])

    assert rows(db)[0].status == "error"
