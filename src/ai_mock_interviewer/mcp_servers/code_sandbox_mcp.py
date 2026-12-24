"""Stdio JSON-RPC 2.0 MCP server for deterministic AST-guarded Python live-coding verification.

Defense-in-depth execution pipeline:
1. Static ``ast.parse`` check blocks dangerous imports, builtins, and dunder escapes BEFORE spawning.
2. Runs candidate code inside a fresh isolated Python subprocess (``python -I``) with clean env.
3. Replaces ``__builtins__`` with a strict pure-computation allowlist inside the worker.
4. Enforces hard wall-clock timeout to kill infinite loops cleanly without leaking child processes.

Lazily started by ``LazyMCPBroker`` ONLY when an interview enters LIVE_CODING and
reaped automatically after ``idle_ttl_s``.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

from ai_mock_interviewer.security import validate_python_code_ast

BANK_PATH = Path(__file__).resolve().parents[1] / "data" / "question_bank.json"

TOOLS: list[dict[str, Any]] = [
    {
        "name": "verify_python_solution",
        "description": "Validate Python syntax/AST safety and run hidden deterministic unit tests in an isolated subprocess.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "problem_id": {"type": "string"},
                "code": {"type": "string"},
                "timeout_s": {"type": "number", "default": 2.0},
            },
            "required": ["problem_id", "code"],
        },
    }
]

# Executed inside a fresh `python -I` subprocess with restricted pure-computation builtins.
_ISOLATED_RUNNER_SCRIPT = r"""
import json, sys

SAFE_BUILTINS = {
    "abs": abs,
    "all": all,
    "any": any,
    "bool": bool,
    "dict": dict,
    "enumerate": enumerate,
    "filter": filter,
    "float": float,
    "frozenset": frozenset,
    "int": int,
    "isinstance": isinstance,
    "len": len,
    "list": list,
    "map": map,
    "max": max,
    "min": min,
    "range": range,
    "reversed": reversed,
    "round": round,
    "set": set,
    "sorted": sorted,
    "str": str,
    "sum": sum,
    "tuple": tuple,
    "zip": zip,
    "Exception": Exception,
    "ValueError": ValueError,
    "TypeError": TypeError,
    "KeyError": KeyError,
    "IndexError": IndexError,
    "RuntimeError": RuntimeError,
}

payload = json.loads(sys.stdin.read())
code = payload["code"]
fn_name = payload["function_name"]
test_cases = payload["test_cases"]

namespace = {"__builtins__": SAFE_BUILTINS}
try:
    exec(compile(code, "<candidate>", "exec"), namespace, namespace)
except Exception as exc:
    print(json.dumps({
        "passed": False,
        "passed_count": 0,
        "total_count": len(test_cases),
        "failures": [f"Top-level execution error ({type(exc).__name__}): {exc}"],
    }))
    sys.exit(0)

fn = namespace.get(fn_name)
if not callable(fn):
    print(json.dumps({
        "passed": False,
        "passed_count": 0,
        "total_count": len(test_cases),
        "failures": [f"Expected callable function '{fn_name}' was not defined"],
    }))
    sys.exit(0)

passed_count = 0
failures = []
for case in test_cases:
    cname = case["name"]
    try:
        actual = fn(*case["args"])
        if actual == case["expected"]:
            passed_count += 1
        else:
            failures.append(f"{cname}: expected {case['expected']!r}, got {actual!r}")
    except Exception as exc:
        failures.append(f"{cname}: raised {type(exc).__name__}: {exc}")

print(json.dumps({
    "passed": passed_count == len(test_cases),
    "passed_count": passed_count,
    "total_count": len(test_cases),
    "failures": failures,
}))
"""


def _load_problem(problem_id: str) -> dict[str, Any]:
    bank = json.loads(BANK_PATH.read_text(encoding="utf-8"))
    for item in bank.get("coding_problems", []):
        if item["problem_id"] == problem_id:
            return item
    raise KeyError(f"Unknown coding problem_id '{problem_id}'")


def _minimal_sandbox_env() -> dict[str, str]:
    """Strip all application secrets/API keys, preserving only bare OS runtime variables."""
    env = {"PYTHONIOENCODING": "utf-8"}
    if sys.platform == "win32":
        for key in ("SYSTEMROOT", "WINDIR", "COMSPEC", "PATH"):
            val = os.environ.get(key)
            if val:
                env[key] = val
    else:
        env["PATH"] = "/usr/bin:/bin"
    return env


def verify_python_solution(problem_id: str, code: str, timeout_s: float = 2.0) -> dict[str, Any]:
    """Run static AST screening followed by timeout-bounded isolated subprocess test verification."""
    t0 = time.perf_counter()
    problem = _load_problem(problem_id)
    test_cases = problem["test_cases"]
    total = len(test_cases)

    safe, reason = validate_python_code_ast(code)
    if not safe:
        return {
            "problem_id": problem_id,
            "passed": False,
            "passed_count": 0,
            "total_count": total,
            "blocked_by_ast": True,
            "block_reason": reason,
            "timed_out": False,
            "failures": [f"AST_BLOCKED: {reason}"],
            "latency_ms": round((time.perf_counter() - t0) * 1000.0, 2),
        }

    clamped_timeout = min(max(0.2, float(timeout_s)), 5.0)
    stdin_payload = json.dumps(
        {
            "code": code,
            "function_name": problem["function_name"],
            "test_cases": test_cases,
        },
        ensure_ascii=False,
    )

    try:
        completed = subprocess.run(
            [sys.executable, "-I", "-c", _ISOLATED_RUNNER_SCRIPT],
            input=stdin_payload,
            capture_output=True,
            text=True,
            timeout=clamped_timeout,
            env=_minimal_sandbox_env(),
            check=False,
        )
    except subprocess.TimeoutExpired:
        return {
            "problem_id": problem_id,
            "passed": False,
            "passed_count": 0,
            "total_count": total,
            "blocked_by_ast": False,
            "block_reason": "",
            "timed_out": True,
            "failures": [f"Execution timed out after {clamped_timeout:.2f}s (possible infinite loop)"],
            "latency_ms": round((time.perf_counter() - t0) * 1000.0, 2),
        }

    latency_ms = round((time.perf_counter() - t0) * 1000.0, 2)
    raw_out = (completed.stdout or "").strip()
    try:
        parsed = json.loads(raw_out.splitlines()[-1]) if raw_out else {}
    except json.JSONDecodeError:
        err_snip = (completed.stderr or raw_out)[:300]
        return {
            "problem_id": problem_id,
            "passed": False,
            "passed_count": 0,
            "total_count": total,
            "blocked_by_ast": False,
            "block_reason": "",
            "timed_out": False,
            "failures": [f"Sandbox worker returned invalid output: {err_snip}"],
            "latency_ms": latency_ms,
        }

    return {
        "problem_id": problem_id,
        "passed": bool(parsed.get("passed", False)),
        "passed_count": int(parsed.get("passed_count", 0)),
        "total_count": int(parsed.get("total_count", total)),
        "blocked_by_ast": False,
        "block_reason": "",
        "timed_out": False,
        "failures": list(parsed.get("failures", [])),
        "latency_ms": latency_ms,
    }


def _respond(msg_id: Any, *, result: Any = None, error: dict[str, Any] | None = None) -> None:
    payload: dict[str, Any] = {"jsonrpc": "2.0", "id": msg_id}
    if error is not None:
        payload["error"] = error
    else:
        payload["result"] = result
    sys.stdout.write(json.dumps(payload, ensure_ascii=False, separators=(",", ":")) + "\n")
    sys.stdout.flush()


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
                        "serverInfo": {"name": "code-sandbox-mcp", "version": "0.1.0"},
                    },
                )
            elif method == "tools/list":
                _respond(msg_id, result={"tools": TOOLS})
            elif method == "tools/call":
                tname = str(params.get("name", ""))
                targs = dict(params.get("arguments") or {})
                if tname != "verify_python_solution":
                    raise KeyError(f"unknown tool: {tname}")
                out = verify_python_solution(
                    str(targs["problem_id"]),
                    str(targs["code"]),
                    float(targs.get("timeout_s", 2.0)),
                )
                _respond(
                    msg_id,
                    result={"content": [{"type": "text", "text": json.dumps(out, ensure_ascii=False)}]},
                )
            else:
                _respond(msg_id, error={"code": -32601, "message": f"Method not found: {method}"})
        except Exception as exc:
            _respond(msg_id, error={"code": -32000, "message": str(exc)})


if __name__ == "__main__":
    main()
