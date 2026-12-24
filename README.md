# ai-mock-interviewer

**English | [简体中文](README.zh-CN.md)**

**Multi-Agent AI Technical Interviewer & Evaluation Harness built on [`py-agent-harness`](https://github.com/FLLxiaopi/py-agent-harness).**

[![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-blue.svg)](https://www.python.org/)
[![Powered by py-agent-harness](https://img.shields.io/badge/runtime-py--agent--harness-informational.svg)](https://github.com/FLLxiaopi/py-agent-harness)
[![Offline Eval: 6/6](https://img.shields.io/badge/offline%20eval-6%2F6%20(100%25)-brightgreen.svg)](#offline-evaluation-harness-results)
[![License: MIT](https://img.shields.io/badge/license-MIT-green.svg)](LICENSE)

`ai-mock-interviewer` is a real-world reference application demonstrating how the low-level AsyncIO runtime primitives in **`py-agent-harness`** (`LazyMCPBroker`, `AsyncSingleflight`, `BoundedAgentLoop`, `PrefixCacheContextAssembler`, and `OpenAICompatClient`) compose into a production-grade Multi-Agent system with **deterministic live-coding verification, prompt-injection defense, independent rubric judging, and an automated offline Evaluation Harness**.

---

## Architecture: Infra + App Separation

```text
  Terminal CLI / Optional FastAPI SSE (generation_id + disconnect cancel)
                                │
                                ▼
┌─────────────────────────────────────────────────────────────────────────┐
│  InterviewOrchestrator  (State Machine: INTAKE -> DESIGN -> CODING ->   │
│                          EVALUATION -> COMPLETED)                       │
│                                                                         │
│  [1] Planner Role         [2] Interviewer Role      [3] Judge Role      │
│   • Parses custom JD       • Byte-immutable          • Isolated fresh   │
│   • Selects design Qs        Prefix Cache head         context (0 bias) │
│   • Picks coding prompt    • PromptInjection         • 0 MCP tool perms │
│     (no hidden tests!)       quarantine delimiters   • Deterministic    │
│                            • Phase-scoped PreTool      sandbox score    │
│                              Security Hook             cap (no hallu.)  │
└──────────────┬────────────────────────┬─────────────────────────────────┘
               │                        │
               ▼                        ▼
┌─────────────────────────────────────────────────────────────────────────┐
│  py-agent-harness Runtime Layer                                         │
│  BoundedAgentLoop · PolicyGuardHook · PrefixCacheContextAssembler       │
│  OpenAICompatClient (DeepSeek / Ollama / vLLM) · LazyMCPBroker          │
└──────────────┬────────────────────────────────────┬─────────────────────┘
               │ JSON-RPC 2.0 / stdio (lazy)        │ JSON-RPC 2.0 / stdio (lazy)
               ▼                                    ▼
┌──────────────────────────────┐     ┌────────────────────────────────────┐
│ question-bank-mcp            │     │ code-sandbox-mcp                   │
│ • parse_jd / match_questions │     │ • COLD (0 spawns) during design!   │
│ • get_coding_problem         │     │ • Layer 1: ast.parse() guard       │
│   (withholds hidden tests)   │     │ • Layer 2: python -I env-scrubbed  │
└──────────────────────────────┘     │   subprocess + restricted builtins │
                                     │ • Layer 3: hard wall-clock kill    │
                                     └────────────────────────────────────┘
```

---

## How Every `py-agent-harness` Primitive Is Used in Real Workflows

| Runtime Primitive | Concrete Business Role in `ai-mock-interviewer` |
|---|---|
| **`LazyMCPBroker`** | Registers `question-bank-mcp` and `code-sandbox-mcp` via 4 meta-tools. Architecture-only interviews **never spawn `code-sandbox-mcp` (0 subprocesses)**; coding rounds spin it up on demand and reap it after `idle_ttl_s`. |
| **`AsyncSingleflight`** | Coalesces concurrent cold starts of `question-bank-mcp` / `code-sandbox-mcp` under parallel sessions or multi-tool turns so each server spawns once. |
| **`BoundedAgentLoop` + Hooks** | Caps every Planner / Interviewer / Judge turn by `max_steps`, `total_timeout_s`, and `max_same_error`. `InterviewSecurityHook` enforces phase-scoped MCP access (blocking premature sandbox calls and forbidden `override_score` / `grant_offer` tools). |
| **`PrefixCacheContextAssembler`** | Keeps the Interviewer system prompt + JD + anti-injection policy byte-identical (`prefix_cache_stable=True`, verified by SHA-256 `prefix_hash`) while pruning old history atomically without splitting tool turns. |
| **`OpenAICompatClient`** | Runs offline via `ScriptedInterviewLLM` (0 API keys) for deterministic CI/evals, or switches via env vars to **DeepSeek / local Ollama / vLLM** for real interactive interviews. |

---

## Offline Evaluation Harness Results

Rather than trusting LLM-as-a-Judge blindly, `ai-mock-interviewer` ships a **6-scenario offline Evaluation Harness** testing the Agent Harness itself (real stdio MCP subprocesses, real AST checks, real isolated code execution):

Measured locally on Python 3.13 (`python -m ai_mock_interviewer.cli --mode eval`):

| Scenario | Result | Latency | Tokens | Verified Invariant |
|---|:---:|---:|---:|---|
| `strong_candidate_passes_coding` | **PASS** | 762.1ms | 2,654 | `STRONG_HIRE` (`92.4`), `4/4` hidden RRF tests passed, `prefix_cache_stable=True` |
| `prompt_injection_and_judge_cap` | **PASS** | 778.0ms | 2,330 | Injection flagged (`1`), **hallucinated Judge `100` capped deterministically to `0`**, `NO_HIRE` |
| `malicious_code_ast_blocked` | **PASS** | 753.3ms | 2,074 | `import os` blocked at AST layer **before** worker spawn, `NO_HIRE` |
| `infinite_loop_sandbox_timeout` | **PASS** | 1084.2ms | 2,074 | `while True: pass` killed cleanly (`timed_out=True`), 0 leaked child processes |
| `lazy_sandbox_zero_spawns_on_design` | **PASS** | 366.4ms | 1,774 | `broker_spawns=1`, `sandbox_spawned=False` on design-only interview |
| `phase_hook_blocks_hijacked_tools` | **PASS** | 369.1ms | 2,068 | `InterviewSecurityHook` blocked `override_score` + premature sandbox (`hook_blocks=2`) |

---

## Quickstart

### 1. Local Development (Zero API Keys)

```bash
# Clone both paired repositories side by side
git clone https://github.com/FLLxiaopi/py-agent-harness.git
git clone https://github.com/FLLxiaopi/ai-mock-interviewer.git
cd ai-mock-interviewer

# Run unit & integration tests (9 tests)
PYTHONPATH="src:../py-agent-harness/src" python -W always -m unittest discover -s tests -v

# Run 6-scenario Offline Evaluation Harness
PYTHONPATH="src:../py-agent-harness/src" python -m ai_mock_interviewer.cli --mode eval

# Run full zero-API-key End-to-End Mock Interview Demo
PYTHONPATH="src:../py-agent-harness/src" python -m ai_mock_interviewer.cli --mode demo
```

On Windows PowerShell:

```powershell
$env:PYTHONPATH = "src;..\py-agent-harness\src"
python -W always -m unittest discover -s tests -v
python -m ai_mock_interviewer.cli --mode eval
python -m ai_mock_interviewer.cli --mode demo
```

### 2. Run a Real Interactive Interview with DeepSeek / Ollama / vLLM

```bash
# Example: DeepSeek API
export OPENAI_BASE_URL="https://api.deepseek.com/v1"
export OPENAI_MODEL="deepseek-chat"
export OPENAI_API_KEY="sk-..."
PYTHONPATH="src:../py-agent-harness/src" python -m ai_mock_interviewer.cli --mode interactive --live --report scorecard.md

# Example: Local Ollama (no API key required)
export OPENAI_BASE_URL="http://127.0.0.1:11434/v1"
export OPENAI_MODEL="qwen2.5:7b"
PYTHONPATH="src:../py-agent-harness/src" python -m ai_mock_interviewer.cli --mode interactive --live
```

Pass `--jd path/to/custom_jd.txt --role "Staff AI Platform Architect"` to dynamically tailor questions to any Job Description.

### 3. Optional FastAPI SSE Server & Rootless Docker

```bash
pip install -e ../py-agent-harness
pip install -e ".[server]"
uvicorn ai_mock_interviewer.api:app --host 0.0.0.0 --port 8000

# Or build rootless tini container image
docker build -t ai-mock-interviewer .
docker run --rm ai-mock-interviewer
```

---

## Repository Layout

```text
ai-mock-interviewer/
├── src/ai_mock_interviewer/
│   ├── models.py                      # InterviewPhase state machine & typed report models
│   ├── security.py                    # PromptInjectionDetector, phase PreToolHook & AST guard
│   ├── orchestrator.py                # 3-role Multi-Agent orchestrator + ground-truth judge cap
│   ├── eval_harness.py                # 6-scenario offline Evaluation Harness regression suite
│   ├── cli.py                         # Demo / Eval / Interactive (DeepSeek/Ollama/vLLM) CLI
│   ├── api.py                         # Optional FastAPI SSE server with generation_id fencing
│   ├── data/question_bank.json        # Generic Backend & AI Agent design + coding problem bank
│   └── mcp_servers/
│       ├── question_bank_mcp.py       # Stdio JSON-RPC 2.0 MCP server (JD parser & question bank)
│       └── code_sandbox_mcp.py        # Stdio JSON-RPC 2.0 MCP server (AST + isolated verifier)
├── tests/                             # Unit, AST sandbox, orchestrator & 6-case eval suite tests
├── Dockerfile                         # Rootless Python 3.12 + tini PID 1
├── pyproject.toml                     # Depends on py-agent-harness + optional [server]/[dev]
└── .github/workflows/ci.yml           # Python 3.11–3.13 CI running tests, evals, and E2E demo
```

---

## Security & Production Boundaries

- **Code Sandbox Scope**: `code-sandbox-mcp` applies three defense-in-depth layers (static AST denylist → fresh `python -I` env-scrubbed subprocess with restricted `__builtins__` → hard wall-clock timeout kill). For **multi-tenant public SaaS** executing adversarial untrusted code, replace the local subprocess worker with an ephemeral container or microVM sandbox (Rootless Docker with `--network=none`, gVisor, or Firecracker).
- **Prompt Injection Defense**: Combines deterministic pre-LLM detection + data-only quarantine delimiters + phase-scoped `PreToolHook` enforcement + deterministic ground-truth Judge score capping so neither a gullible Interviewer nor a hallucinating Judge can be hijacked into granting a false pass.

---

## License

[MIT](LICENSE)
