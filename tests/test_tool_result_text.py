"""A tool's text reaches the model as the text itself, not as escaped JSON.

A tool result used to be sent as ``json.dumps({"result": text})``, ASCII-escaped:
the model read ``Funda\\u00e7\\u00e3o`` for ``Fundação``, ``\\\\emph`` for
``\\emph`` and the whole file on one line with literal ``\\n``. A passage copied
from that into ``edit_file``'s ``old_string`` carried the escapes and did not
occur in the file (issue #4). A block whose output is a single ``result`` is now
sent as that text, the way the MCP server already renders it; other output is
JSON that keeps non-ASCII characters as they are.
"""
import asyncio
import json
from types import SimpleNamespace

from pydantic import BaseModel

from agenticblocks.blocks.llm.agent import AgentInput, LLMAgentBlock
from agenticblocks.blocks.llm.memgpt_agent import MemGPTAgentBlock
from agenticblocks.core.function_block import as_tool
from agenticblocks.utils.tool_calls import render_tool_output

PASSAGE = "\\section{Fundação}\n\tUm \\emph{Modelo de Fundação} é um modelo \"grande\"."


@as_tool(name="read_passage", description="Return a LaTeX passage.")
def read_passage() -> str:
    return PASSAGE


@as_tool(name="fail_on_passage", description="Fail with a message that quotes a path.")
def fail_on_passage() -> str:
    raise ValueError("Error: old_string does not occur in C:\\Users\\Ana\\capítulo.tex.")


def _tool_call(call_id, name, arguments="{}"):
    return SimpleNamespace(id=call_id, type="function", function=SimpleNamespace(name=name, arguments=arguments))


def _response(tool_calls=None, content=""):
    message = SimpleNamespace(content=content, tool_calls=tool_calls, reasoning_content=None)
    return SimpleNamespace(choices=[SimpleNamespace(message=message)], usage=None)


def _memgpt_tool_contents(tool_name):
    agent = MemGPTAgentBlock(
        name="orchestrator", system_prompt="s", tools=[read_passage, fail_on_passage], max_heartbeats=5,
    )
    replies = iter([_response(tool_calls=[_tool_call("c1", tool_name)]), _response(content="Done.")])

    async def fake_acompletion(messages, **kw):
        return next(replies)

    agent._acompletion = fake_acompletion
    asyncio.run(agent.run(AgentInput(prompt="go")))
    return [m["content"] for m in agent.internal_history if m.get("role") == "tool"]


def test_memgpt_agent_sends_a_text_result_verbatim():
    [content] = _memgpt_tool_contents("read_passage")

    assert content.startswith(PASSAGE)
    assert "\\u00e7" not in content


def test_memgpt_agent_keeps_non_ascii_characters_in_an_error():
    [content] = _memgpt_tool_contents("fail_on_passage")

    assert json.loads(content) == {"error": "Error: old_string does not occur in C:\\Users\\Ana\\capítulo.tex."}
    assert "capítulo" in content


def test_llm_agent_sends_a_text_result_verbatim():
    agent = LLMAgentBlock(
        name="t", model="mock/model", system_prompt="s", tools=[read_passage], max_tool_calls=5,
    )
    replies = iter([_response(tool_calls=[_tool_call("c1", "read_passage")]), _response(content="Done.")])
    seen = []

    async def fake_acompletion(messages, **kw):
        seen.append([dict(m) for m in messages])
        return next(replies)

    agent._acompletion = fake_acompletion
    asyncio.run(agent.run(AgentInput(prompt="go")))

    [content] = [m["content"] for m in seen[-1] if m.get("role") == "tool"]
    assert content == PASSAGE


def test_render_tool_output_shapes():
    class Single(BaseModel):
        result: object

    class Pair(BaseModel):
        text: str
        count: int

    assert render_tool_output(Single(result=PASSAGE)) == PASSAGE
    assert render_tool_output(Single(result={"nome": "ação"})) == '{"nome": "ação"}'
    assert render_tool_output(Pair(text="ação", count=2)) == '{"text":"ação","count":2}'
    assert render_tool_output(PASSAGE) == PASSAGE
    assert render_tool_output(None) == "null"
