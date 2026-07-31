"""
Gemma client wrapper for Ollama / OpenRouter API calls.
"""
from __future__ import annotations

import os
import json
import asyncio
from pathlib import Path
from typing import Any

try:
    from dotenv import load_dotenv as _ld
    _ld(Path(__file__).parent.parent / ".env")
except ImportError:
    pass

import httpx

OLLAMA_API_KEY = os.getenv("OLLAMA_API_KEY", "")
OLLAMA_BASE_URL = os.getenv("OLLAMA_BASE_URL", "https://api.ollama.com")
MODEL = os.getenv("GEMMA_MODEL", "gemma4:31b")


def _to_ollama_tools(tool_schemas: list[dict]) -> list[dict]:
    """Convert {function: {name, description, parameters}} to Ollama/OpenAI tool format."""
    out = []
    for t in tool_schemas:
        fn = t.get("function", t)
        out.append({
            "type": "function",
            "function": {
                "name": fn["name"],
                "description": fn.get("description", ""),
                "parameters": fn.get("parameters", {"type": "object", "properties": {}}),
            },
        })
    return out


def _extract_json_from_content(content: str) -> dict | None:
    """Try to parse JSON from content, handling ```json ... ``` fences."""
    text = content.strip()
    # Strip markdown code fences: ```json ... ``` or ``` ... ```
    if text.startswith("```"):
        lines = text.splitlines()
        # Drop first line (```json or ```) and last ``` line
        inner = "\n".join(
            l for l in lines[1:]
            if l.strip() != "```"
        ).strip()
        text = inner
    if text.startswith("{"):
        try:
            return json.loads(text)
        except json.JSONDecodeError:
            pass
    return None


def _parse_response(data: dict) -> dict:
    """Extract {content, tool_calls, parsed_json?} from an Ollama /api/chat response."""
    msg = data.get("message", {})
    content = msg.get("content", "") or ""
    raw_tool_calls = msg.get("tool_calls") or []

    tool_calls = []
    for tc in raw_tool_calls:
        fn = tc.get("function", {})
        args = fn.get("arguments", {})
        if isinstance(args, str):
            try:
                args = json.loads(args)
            except json.JSONDecodeError:
                args = {}
        tool_calls.append({"name": fn.get("name", ""), "arguments": args})

    # Belt-and-suspenders: JSON fallback (handles both bare JSON and ```json fences)
    if not tool_calls:
        parsed = _extract_json_from_content(content)
        if parsed is not None:
            return {"content": content, "tool_calls": [], "parsed_json": parsed}

    return {"content": content, "tool_calls": tool_calls}


async def call_gemma(
    system_prompt: str,
    user_text: str,
    tool_schemas: list[dict] | None = None,
    *,
    temperature: float = 0.2,
) -> dict:
    """
    Call Gemma 4 (31b) via Ollama Cloud.
    Returns {content, tool_calls: [{name, arguments}], parsed_json?}.
    Raises RuntimeError on HTTP errors.
    """
    if not OLLAMA_API_KEY:
        raise RuntimeError("OLLAMA_API_KEY is not set in .env")

    messages: list[dict] = [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": user_text},
    ]

    body: dict[str, Any] = {
        "model": MODEL,
        "messages": messages,
        "stream": False,
        "options": {"temperature": temperature},
    }

    if tool_schemas:
        body["tools"] = _to_ollama_tools(tool_schemas)

    url = f"{OLLAMA_BASE_URL}/api/chat"
    headers = {
        "Authorization": f"Bearer {OLLAMA_API_KEY}",
        "Content-Type": "application/json",
    }

    async with httpx.AsyncClient(timeout=120) as client:
        resp = await client.post(url, json=body, headers=headers)
        if resp.status_code != 200:
            raise RuntimeError(
                f"Ollama API error {resp.status_code}: {resp.text[:500]}"
            )
        return _parse_response(resp.json())
