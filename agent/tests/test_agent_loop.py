"""Tests for the agent loop, using a fake Claude client.

The fake returns scripted responses, so these tests check OUR code (tool
dispatch, limits, validation, scrubbing) without an API key or any cost.
They say nothing about how well Claude diagnoses crashes; that's what the
eval in agent/eval is for.
"""

import json
from types import SimpleNamespace as NS

import pytest

from crash_agent import agent, guardrails

GOOD_ANSWER = {"category": "missing_dll", "diagnosis": "d3dcompiler_47.dll is missing.",
               "confidence": "high", "suggested_fix": "Run 'winetricks d3dcompiler_47'.",
               "tools_used": ["match_known_patterns"]}


def tool_call(name, tool_input=None, call_id="t1"):
    return NS(stop_reason="tool_use", usage=_usage(),
              content=[NS(type="tool_use", id=call_id, name=name, input=tool_input or {})])


def final(answer):
    text = answer if isinstance(answer, str) else json.dumps(answer)
    return NS(stop_reason="end_turn", usage=_usage(), content=[NS(type="text", text=text)])


def _usage(i=1000, o=200):
    return NS(input_tokens=i, output_tokens=o,
              cache_read_input_tokens=0, cache_creation_input_tokens=0)


class FakeClient:
    """Mimics client.with_options(...).beta.messages.create(...)."""

    def __init__(self, responses):
        self.responses = list(responses)
        self.requests = []
        self.beta = NS(messages=NS(create=self._create))

    def with_options(self, **_):
        return self

    def _create(self, **kwargs):
        # Copy messages: the loop keeps appending to the same list.
        self.requests.append({**kwargs, "messages": list(kwargs["messages"])})
        return self.responses.pop(0)


LOG = ("/Users/kalia/Games/game.exe\n"
       "err:module:import_dll Library d3dcompiler_47.dll (needed by game.exe) not found")


def test_happy_path_calls_a_tool_then_answers():
    client = FakeClient([tool_call("match_known_patterns"), final(GOOD_ANSWER)])
    result = agent.diagnose(LOG, client=client)

    assert result.ok, result.error
    assert result.diagnosis["category"] == "missing_dll"
    assert result.steps == 1
    assert result.tools_called == ["match_known_patterns"]
    assert result.input_tokens == 2000 and result.output_tokens == 400

    # The second request carries the tool result, matched by id.
    tool_msg = client.requests[1]["messages"][-1]
    assert tool_msg["role"] == "user"
    block = tool_msg["content"][0]
    assert block["tool_use_id"] == "t1" and not block["is_error"]
    assert json.loads(block["content"])["pattern"] == "missing_dll"


def test_log_is_scrubbed_before_it_is_sent():
    client = FakeClient([final({**GOOD_ANSWER, "tools_used": []})])
    agent.diagnose(LOG, game="Game by kalia@example.com", client=client)
    sent = client.requests[0]["messages"][0]["content"]
    assert "kalia" not in sent
    assert "/Users/~/Games" in sent


def test_several_tool_calls_in_one_turn_go_back_in_one_message():
    turn = NS(stop_reason="tool_use", usage=_usage(), content=[
        NS(type="tool_use", id="a", name="match_known_patterns", input={}),
        NS(type="tool_use", id="b", name="search_fix_notes",
           input={"error_keyword": "d3dcompiler_47"}),
    ])
    answer = {**GOOD_ANSWER, "tools_used": ["match_known_patterns", "search_fix_notes"]}
    client = FakeClient([turn, final(answer)])
    result = agent.diagnose(LOG, client=client)
    assert result.ok
    results = client.requests[1]["messages"][-1]["content"]
    assert [r["tool_use_id"] for r in results] == ["a", "b"]


def test_step_cap_forces_an_answer_on_the_last_call():
    limits = guardrails.RunLimits(max_steps=2)
    client = FakeClient([tool_call("match_known_patterns", call_id="1"),
                         tool_call("match_known_patterns", call_id="2"),
                         final(GOOD_ANSWER)])
    result = agent.diagnose(LOG, client=client, limits=limits)
    assert result.ok and result.steps == 2
    choices = [r["tool_choice"]["type"] for r in client.requests]
    assert choices == ["auto", "auto", "none"]


def test_token_limit_stops_the_run():
    limits = guardrails.RunLimits(max_tokens=1000)
    client = FakeClient([tool_call("match_known_patterns"), final(GOOD_ANSWER)])
    result = agent.diagnose(LOG, client=client, limits=limits)
    assert not result.ok
    assert "token limit" in result.error
    assert len(client.requests) == 1  # stopped before the second call


def test_invalid_final_answer_is_rejected():
    client = FakeClient([final({**GOOD_ANSWER, "confidence": "certain", "tools_used": []})])
    result = agent.diagnose(LOG, client=client)
    assert not result.ok and "invalid answer" in result.error


def test_answer_claiming_unused_tools_is_rejected():
    client = FakeClient([final(GOOD_ANSWER)])  # claims match_known_patterns, never called
    result = agent.diagnose(LOG, client=client)
    assert not result.ok and "never ran" in result.error


def test_refusal_is_reported_not_raised():
    client = FakeClient([NS(stop_reason="refusal", usage=_usage(), content=[])])
    result = agent.diagnose(LOG, client=client)
    assert not result.ok and result.error == "stopped: refusal"


def test_bad_tool_input_goes_back_to_claude_as_an_error():
    client = FakeClient([tool_call("get_game_preset", {}), final({**GOOD_ANSWER,
                         "tools_used": ["get_game_preset"]})])
    result = agent.diagnose(LOG, client=client)
    assert result.ok
    block = client.requests[1]["messages"][-1]["content"][0]
    assert block["is_error"] is True


def test_request_uses_the_schema_and_no_key_in_code():
    client = FakeClient([final({**GOOD_ANSWER, "tools_used": []})])
    agent.diagnose(LOG, client=client, model="claude-haiku-5-5")
    req = client.requests[0]
    assert req["model"] == "claude-haiku-5-5"
    assert req["output_config"]["format"]["schema"] == guardrails.OUTPUT_SCHEMA
    assert "api_key" not in req


def test_missing_api_key_is_a_clear_error(monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    result = agent.diagnose(LOG)
    assert not result.ok and "ANTHROPIC_API_KEY" in result.error
