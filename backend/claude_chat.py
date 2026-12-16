"""
claude_chat.py — backend port of streamlit_app/claude_client.py's shared
Anthropic client + tool-calling loop, for Phase 4 feature #6 (AI
Assistant). Logic is unchanged from the Streamlit version -- a loop that
keeps calling the model, executing any tool_use blocks, and feeding
tool_result blocks back until Claude returns a final text turn.

Duplicated rather than imported, same reasoning as vlm_client.py: this
backend must stay runnable without a Streamlit dependency.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

import anthropic
from dotenv import load_dotenv

load_dotenv(Path(__file__).parent.parent / ".env")

MODEL = "claude-sonnet-5"


def get_client() -> anthropic.Anthropic:
    api_key = os.environ.get("ANTHROPIC_API_KEY")
    workspace_id = os.environ.get("ANTHROPIC_WORKSPACE_ID")
    headers = {"anthropic-workspace-id": workspace_id} if workspace_id else None
    return anthropic.Anthropic(api_key=api_key, default_headers=headers)


def run_tool_loop(
    client: anthropic.Anthropic, *, system: str, tools: list, tool_functions: dict,
    messages: list, max_rounds: int = 6, max_tokens: int = 1024,
    client_tool_names: frozenset[str] = frozenset(),
) -> tuple[str, list, list]:
    """Runs a tool-calling loop until Claude stops asking for tools (or
    max_rounds is hit). Returns (final_text, tool_log, actions).

    client_tool_names marks tools that can't be executed here -- a UI
    action (panning a map, flipping a filter) only makes sense in the
    browser. For those, instead of calling a python function, the call
    is recorded in `actions` (for the frontend to carry out) and a
    synthetic ack is fed back as the tool_result so the loop continues
    and Claude still produces a confirming final text."""
    tool_log: list = []
    actions: list = []
    for _ in range(max_rounds):
        response = client.messages.create(
            model=MODEL, max_tokens=max_tokens, system=system,
            tools=tools, messages=messages,
        )
        if response.stop_reason != "tool_use":
            final_text = "".join(b.text for b in response.content if b.type == "text")
            return final_text, tool_log, actions

        messages.append({"role": "assistant", "content": response.content})
        tool_results = []
        for block in response.content:
            if block.type != "tool_use":
                continue
            if block.name in client_tool_names:
                actions.append({"type": block.name, **block.input})
                result = {"status": "queued for the dashboard UI"}
            else:
                func = tool_functions.get(block.name)
                try:
                    result = func(**block.input) if func else {"error": f"Unknown tool {block.name}"}
                except Exception as exc:
                    result = {"error": str(exc)}
            tool_log.append({"tool": block.name, "input": block.input, "result": result})
            tool_results.append({
                "type": "tool_result", "tool_use_id": block.id,
                "content": json.dumps(result),
            })
        messages.append({"role": "user", "content": tool_results})

    return "I wasn't able to finish looking that up -- try rephrasing your question.", tool_log, actions
