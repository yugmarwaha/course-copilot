"""Exercise the real OpenAI SDK without sending requests over the network."""

import json

import httpx
import pytest
from openai import OpenAI
from pydantic import SecretStr

from app.config import Settings
from app.core import llm
from app.core.ingestion.classifier import Classification
from app.models import LlmCall


@pytest.fixture
def provider(monkeypatch):
    settings = Settings(
        _env_file=None,
        llm_provider="openai",
        llm_base_url="",
        llm_model="",
        openai_api_key="test-only",
        llm_model_generation="",
        llm_model_classification="",
    )
    monkeypatch.setattr(llm, "get_settings", lambda: settings)
    return settings


@pytest.fixture
def api(provider, monkeypatch):
    requests, answers = [], []

    def respond(request):
        assert request.headers["authorization"] == "Bearer test-only"
        assert request.url.path == "/v1/chat/completions"
        requests.append(json.loads(request.content))
        answer = answers.pop(0)
        if isinstance(answer, int):
            return httpx.Response(answer, json={"error": {"message": "test-only"}})
        return httpx.Response(
            200,
            json={
                "id": "test",
                "object": "chat.completion",
                "created": 1,
                "model": "gpt-4.1-mini",
                "choices": [
                    {
                        "index": 0,
                        "finish_reason": "tool_calls"
                        if "tool_calls" in answer
                        else "stop",
                        "message": {"role": "assistant", **answer},
                    }
                ],
                "usage": {
                    "prompt_tokens": 1000,
                    "completion_tokens": 500,
                    "total_tokens": 1500,
                },
            },
        )

    with httpx.Client(transport=httpx.MockTransport(respond)) as http:
        monkeypatch.setattr(
            "openai.OpenAI",
            lambda **kwargs: OpenAI(
                **kwargs, http_client=http, base_url="https://example.test/v1"
            ),
        )
        yield llm.LlmClient(), requests, answers


def test_provider_selection(provider):
    assert provider.model_for("generation") == "gpt-4.1-mini"
    provider.llm_provider = "gemini"
    assert not provider.use_openai
    assert provider.model_for("generation").startswith("gemini-")
    provider.llm_provider = "openai"
    provider.llm_base_url = "http://mock-llm:9000"
    assert not provider.use_openai
    provider.llm_model_generation = "custom"
    assert provider.model_for("generation") == "custom"


def test_structured_result_and_cost(api, db):
    client, requests, answers = api
    answers.append(
        {
            "content": json.dumps(
                dict(
                    tags=["reading"],
                    lecture_number=None,
                    date=None,
                    reasoning="article",
                )
            )
        }
    )
    result = client.generate(db, "classification", "classify", Classification)
    assert result.parsed.tags[0].value == "reading"
    assert requests[0]["response_format"]["json_schema"]["strict"]
    assert requests[0]["store"] is False
    row = db.query(LlmCall).one()
    assert row.model == "gpt-4.1-mini"
    assert float(row.cost_usd) == pytest.approx(0.0012)


def test_tool_roundtrip(api, db):
    client, requests, answers = api
    tools = [
        {"name": "read_file", "description": "read", "parameters": {"type": "object"}}
    ]
    messages = [{"role": "user", "text": "inspect"}]
    answers.append(
        {
            "content": None,
            "tool_calls": [
                {
                    "id": name,
                    "type": "function",
                    "function": {
                        "name": "read_file",
                        "arguments": json.dumps({"path": name}),
                    },
                }
                for name in ("first", "second")
            ],
        }
    )
    turn = client.generate_with_tools(db, "generation", messages, tools)
    assert turn.function_calls[1].args == {"path": "second"}
    messages.append(
        {"role": "model", "text": "", "function_calls": turn.function_calls}
    )
    for n in range(2):
        messages.append({"role": "tool", "name": "read_file", "response": {"value": n}})
    answers.append({"content": "done"})
    assert client.generate_with_tools(db, "generation", messages, tools).text == "done"
    assert requests[0]["tools"][0]["function"] == tools[0]
    history = requests[-1]["messages"]
    assert [r["tool_call_id"] for r in history[2:]] == ["first", "second"]
    assert history[1]["tool_calls"][1]["id"] == "second"


def test_missing_key(provider, db):
    provider.openai_api_key = SecretStr("")
    with pytest.raises(RuntimeError, match="OPENAI_API_KEY"):
        llm.LlmClient().generate(db, "generation", "hello")


def test_error_does_not_expose_credentials(api, db):
    client, _, answers = api
    answers.append(401)
    with pytest.raises(RuntimeError, match="401") as error:
        client.generate(db, "generation", "hello")
    assert "test-only" not in str(error.value)


def test_plain_text_and_refusal(api, db):
    client, _, answers = api
    answers.extend([{"content": "text"}, {"content": None, "refusal": "declined"}])
    assert client.generate(db, "generation", "hello").text == "text"
    with pytest.raises(RuntimeError, match="declined"):
        client.generate(db, "generation", "hello")
