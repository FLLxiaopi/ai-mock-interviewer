"""Stdio JSON-RPC 2.0 MCP server for JD parsing and backend/AI-Agent question bank retrieval.

Run via:
    python -m ai_mock_interviewer.mcp_servers.question_bank_mcp

Intentionally omits hidden unit-test cases when returning coding problems so neither
the interviewer LLM nor candidate prompt ever receives answer keys.
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path
from typing import Any

BANK_PATH = Path(__file__).resolve().parents[1] / "data" / "question_bank.json"

TOOLS: list[dict[str, Any]] = [
    {
        "name": "parse_jd",
        "description": "Extract structured focus topics, seniority level, and required skills from raw JD text.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "jd_text": {"type": "string", "description": "Raw Job Description text"},
                "role_title": {"type": "string", "default": "Senior AI Agent Backend Engineer"},
            },
            "required": ["jd_text"],
        },
    },
    {
        "name": "match_questions",
        "description": "Select architecture deep-dive questions matching target JD focus topics.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "topics": {"type": "array", "items": {"type": "string"}},
                "limit": {"type": "integer", "default": 2},
            },
        },
    },
    {
        "name": "get_coding_problem",
        "description": "Fetch a live-coding problem prompt and starter code (hidden tests stay in sandbox).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "problem_id": {"type": "string", "description": "Optional problem_id; defaults to first match"},
                "tag": {"type": "string", "description": "Optional tag filter such as rag or agent_harness"},
            },
        },
    },
]

_TOPIC_KEYWORDS: dict[str, tuple[str, ...]] = {
    "asyncio": ("asyncio", "fastapi", "async", "concurrency", "sse", "streaming", "并发", "异步"),
    "agent_harness": ("harness", "mcp", "tool", "hitl", "sandbox", "guardrail", "权限", "隔离"),
    "rag_context": ("rag", "context", "prefix cache", "rrf", "retrieval", "长上下文", "记忆"),
    "observability_eval": ("eval", "observability", "trace", "metrics", "benchmark", "评测", "可观测"),
}


def _load_bank() -> dict[str, Any]:
    return json.loads(BANK_PATH.read_text(encoding="utf-8"))


def _parse_jd(jd_text: str, role_title: str) -> dict[str, Any]:
    lower = jd_text.lower()
    matched_topics = [
        topic
        for topic, kws in _TOPIC_KEYWORDS.items()
        if any(kw in lower for kw in kws)
    ]
    if not matched_topics:
        matched_topics = ["asyncio", "agent_harness"]

    must_haves = []
    for skill in ("Python", "FastAPI", "AsyncIO", "MCP", "Agent Harness", "Docker", "Redis", "RAG"):
        if skill.lower() in lower:
            must_haves.append(skill)
    if not must_haves:
        must_haves = ["Python", "AsyncIO", "Agent Harness"]

    level = "staff" if re.search(r"architect|staff|架构师|首席", lower) else "senior"
    return {
        "role_title": role_title,
        "level": level,
        "must_haves": must_haves,
        "bonus_skills": ["GitHub Open Source", "Evaluation Harness", "Prefix Cache"],
        "focus_topics": matched_topics,
    }


def _match_questions(topics: list[str], limit: int) -> list[dict[str, Any]]:
    bank = _load_bank()
    questions = bank.get("questions", [])
    topic_set = {t.lower() for t in topics}
    prioritized = [q for q in questions if q["topic"].lower() in topic_set]
    remainder = [q for q in questions if q["topic"].lower() not in topic_set]
    return (prioritized + remainder)[: max(1, min(limit, len(questions)))]


def _get_coding_problem(problem_id: str | None, tag: str | None) -> dict[str, Any]:
    bank = _load_bank()
    problems = bank.get("coding_problems", [])
    selected = None
    if problem_id:
        for p in problems:
            if p["problem_id"] == problem_id:
                selected = p
                break
    elif tag:
        for p in problems:
            if tag.lower() in [t.lower() for t in p.get("tags", [])]:
                selected = p
                break
    if selected is None:
        selected = problems[0]

    # Deliberately exclude test_cases from public response
    return {
        "problem_id": selected["problem_id"],
        "title": selected["title"],
        "difficulty": selected["difficulty"],
        "function_name": selected["function_name"],
        "prompt": selected["prompt"],
        "starter_code": selected["starter_code"],
        "tags": selected.get("tags", []),
    }


def _respond(msg_id: Any, *, result: Any = None, error: dict[str, Any] | None = None) -> None:
    payload: dict[str, Any] = {"jsonrpc": "2.0", "id": msg_id}
    if error is not None:
        payload["error"] = error
    else:
        payload["result"] = result
    sys.stdout.write(json.dumps(payload, ensure_ascii=False, separators=(",", ":")) + "\n")
    sys.stdout.flush()


def _call_tool(name: str, args: dict[str, Any]) -> dict[str, Any]:
    if name == "parse_jd":
        out = _parse_jd(
            str(args.get("jd_text", "")),
            str(args.get("role_title") or "Senior AI Agent Backend Engineer"),
        )
    elif name == "match_questions":
        out = _match_questions(
            list(args.get("topics") or []),
            int(args.get("limit", 2)),
        )
    elif name == "get_coding_problem":
        out = _get_coding_problem(
            args.get("problem_id"),
            args.get("tag"),
        )
    else:
        raise KeyError(f"unknown tool: {name}")
    return {"content": [{"type": "text", "text": json.dumps(out, ensure_ascii=False)}]}


def main() -> None:
    for raw_line in sys.stdin:
        line = raw_line.strip()
        if not line:
            continue
        try:
            req = json.loads(line)
        except json.JSONDecodeError:
            continue
        msg_id = req.get("id")
        if msg_id is None:
            continue
        method = req.get("method")
        params = req.get("params") or {}
        try:
            if method == "initialize":
                _respond(
                    msg_id,
                    result={
                        "protocolVersion": "2024-11-05",
                        "capabilities": {"tools": {}},
                        "serverInfo": {"name": "question-bank-mcp", "version": "0.1.0"},
                    },
                )
            elif method == "tools/list":
                _respond(msg_id, result={"tools": TOOLS})
            elif method == "tools/call":
                res = _call_tool(str(params.get("name", "")), dict(params.get("arguments") or {}))
                _respond(msg_id, result=res)
            else:
                _respond(msg_id, error={"code": -32601, "message": f"Method not found: {method}"})
        except Exception as exc:
            _respond(msg_id, error={"code": -32000, "message": str(exc)})


if __name__ == "__main__":
    main()
