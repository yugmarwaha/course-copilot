"""Tool-calling turns keep Gemini's thought signature.

Gemini 3 attaches a `thought_signature` to each function-call part and
rejects the next turn with a 400 error unless that part comes back with
the signature unchanged. These tests run the real conversion code in
app/core/llm.py against a fake SDK client, so no Vertex call is made.
"""

from types import SimpleNamespace

from google.genai import types

from app.core.llm import FunctionCall, LlmClient, _to_sdk_contents

SIGNATURE = b"opaque-signature-bytes"


def model_parts(contents):
    return [
        part
        for content in contents
        if content.role == "model"
        for part in content.parts
    ]


def test_outgoing_function_call_keeps_its_thought_signature():
    messages = [
        {"role": "user", "text": "Is P4 on track?"},
        {
            "role": "model",
            "text": "",
            "function_calls": [
                FunctionCall(
                    name="git_log", args={"n": 10}, thought_signature=SIGNATURE
                )
            ],
        },
        {"role": "tool", "name": "git_log", "response": {"result": "..."}},
    ]

    [part] = model_parts(_to_sdk_contents(messages))

    assert part.function_call.name == "git_log"
    assert part.thought_signature == SIGNATURE


def test_function_call_without_a_signature_still_converts():
    messages = [
        {
            "role": "model",
            "text": "",
            "function_calls": [FunctionCall("list_files", {})],
        },
    ]

    [part] = model_parts(_to_sdk_contents(messages))

    assert part.thought_signature is None


class FakeModels:
    def __init__(self, response):
        self.response = response

    def generate_content(self, model, contents, config):
        return self.response


def test_model_turn_keeps_the_signature_of_each_function_call(monkeypatch):
    from app.config import get_settings

    monkeypatch.setattr(get_settings(), "llm_provider", "gemini")
    signed = types.Part(
        function_call=types.FunctionCall(name="git_log", args={"n": 10}),
        thought_signature=SIGNATURE,
    )
    # In a turn with several calls, Gemini signs only the first one.
    unsigned = types.Part(function_call=types.FunctionCall(name="list_files", args={}))
    response = SimpleNamespace(
        candidates=[
            SimpleNamespace(
                content=types.Content(role="model", parts=[signed, unsigned])
            )
        ],
        usage_metadata=SimpleNamespace(
            prompt_token_count=1, candidates_token_count=1, thoughts_token_count=0
        ),
    )
    client = LlmClient()
    client._client = SimpleNamespace(models=FakeModels(response))

    turn = client._call_api_tools("gemini-test", [{"role": "user", "text": "hi"}], [])

    assert [(c.name, c.thought_signature) for c in turn.function_calls] == [
        ("git_log", SIGNATURE),
        ("list_files", None),
    ]


def tool_reply(name):
    return {"role": "tool", "name": name, "response": {"result": name}}


def test_replies_to_one_turns_calls_go_back_in_one_message():
    # Vertex rejects a turn whose replies are split across messages:
    # "the number of function response parts [must equal] the number of
    # function call parts".
    messages = [
        {"role": "user", "text": "Is P4 on track?"},
        {
            "role": "model",
            "text": "",
            "function_calls": [
                FunctionCall("git_log", {}),
                FunctionCall("list_files", {}),
            ],
        },
        tool_reply("git_log"),
        tool_reply("list_files"),
    ]

    contents = _to_sdk_contents(messages)

    assert [c.role for c in contents] == ["user", "model", "user"]
    assert [p.function_response.name for p in contents[2].parts] == [
        "git_log",
        "list_files",
    ]


def test_replies_to_different_turns_stay_separate():
    messages = [
        {"role": "user", "text": "Is P4 on track?"},
        {"role": "model", "text": "", "function_calls": [FunctionCall("git_log", {})]},
        tool_reply("git_log"),
        {
            "role": "model",
            "text": "",
            "function_calls": [FunctionCall("list_files", {})],
        },
        tool_reply("list_files"),
    ]

    contents = _to_sdk_contents(messages)

    assert [c.role for c in contents] == ["user", "model", "user", "model", "user"]
    assert [len(c.parts) for c in contents] == [1, 1, 1, 1, 1]


def test_the_users_own_text_is_never_merged_into_tool_replies():
    messages = [
        {"role": "model", "text": "", "function_calls": [FunctionCall("git_log", {})]},
        tool_reply("git_log"),
        {"role": "user", "text": "Now summarize."},
    ]

    contents = _to_sdk_contents(messages)

    assert [len(c.parts) for c in contents] == [1, 1, 1]
    assert contents[2].parts[0].text == "Now summarize."
