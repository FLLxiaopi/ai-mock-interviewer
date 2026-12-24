# ai-mock-interviewer

**[English](README.md) | 简体中文**

**基于 [`py-agent-harness`](https://github.com/FLLxiaopi/py-agent-harness/blob/main/README.zh-CN.md) 构建的多角色 AI 技术模拟面试与 Evaluation Harness 业务落地项目。**

[![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-blue.svg)](https://www.python.org/)
[![Powered by py-agent-harness](https://img.shields.io/badge/runtime-py--agent--harness-informational.svg)](https://github.com/FLLxiaopi/py-agent-harness)
[![Offline Eval: 6/6](https://img.shields.io/badge/offline%20eval-6%2F6%20(100%25)-brightgreen.svg)](#离线-evaluation-harness-实测结果)
[![License: MIT](https://img.shields.io/badge/license-MIT-green.svg)](LICENSE)

`ai-mock-interviewer` 是面向真实业务场景的端到端 Multi-Agent 参考应用，完整展示底层运行时底座 **`py-agent-harness`**（`LazyMCPBroker`、`AsyncSingleflight`、`BoundedAgentLoop`、`PrefixCacheContextAssembler`、`OpenAICompatClient`）如何组合成一套具备**确定性白板代码评测、防 Prompt 注入拦截、独立评委 Rubric 打分与自动化离线回归 Eval** 的生产级 AI 应用。

---

## 架构设计：底座（Infra）与业务应用（App）解耦

```text
  终端交互 CLI / 可选 FastAPI SSE（generation_id 世代防串 + 断连取消）
                                │
                                ▼
┌─────────────────────────────────────────────────────────────────────────┐
│  InterviewOrchestrator（显式状态机：INTAKE -> DESIGN -> CODING ->       │
│                          EVALUATION -> COMPLETED）                      │
│                                                                         │
│  [1] Planner 规划角色      [2] Interviewer 面试官    [3] 独立 Judge 评委 │
│   • 解析自定义 JD          • Prefix Cache 静态头     • 全新隔离上下文    │
│   • 匹配架构深挖题           逐字节恒定不变            消除对话偏见      │
│   • 抽取白板编程题         • Prompt 注入检测与       • 0 MCP 工具权限    │
│     （隐藏用例不入 Prompt）  数据围栏隔离            • 确定性沙箱实测    │
│                            • 阶段级 PreTool 安全钩子   评分硬封顶防幻觉  │
└──────────────┬────────────────────────┬─────────────────────────────────┘
               │                        │
               ▼                        ▼
┌─────────────────────────────────────────────────────────────────────────┐
│  py-agent-harness 运行时底座                                             │
│  BoundedAgentLoop · PolicyGuardHook · PrefixCacheContextAssembler       │
│  OpenAICompatClient (DeepSeek / Ollama / vLLM) · LazyMCPBroker          │
└──────────────┬────────────────────────────────────┬─────────────────────┘
               │ JSON-RPC 2.0 / stdio（按需）       │ JSON-RPC 2.0 / stdio（按需）
               ▼                                    ▼
┌──────────────────────────────┐     ┌────────────────────────────────────┐
│ question-bank-mcp            │     │ code-sandbox-mcp                   │
│ • parse_jd / match_questions │     │ • 纯设计面期间保持 0 子进程冷态！   │
│ • get_coding_problem         │     │ • 第 1 层：ast.parse() 静态禁令    │
│   （隐藏单测用例留在服务端）  │     │ • 第 2 层：python -I 脱敏环境子进程 │
└──────────────────────────────┘     │   + 纯计算 __builtins__ 白名单     │
                                     │ • 第 3 层：硬墙钟超时强杀防死循环   │
                                     └────────────────────────────────────┘
```

---

## 底座五大原语在真实业务流中的精准落点

| `py-agent-harness` 原语 | 在 `ai-mock-interviewer` 中的真实业务职责 |
|---|---|
| **`LazyMCPBroker`** | 通过 4 个元工具纳管 `question-bank-mcp` 与 `code-sandbox-mcp`。纯架构设计面期间**绝不拉起 `code-sandbox-mcp`（0 子进程）**；仅进入白板编码阶段才按需拉起，考完按 `idle_ttl_s` 自动回收。 |
| **`AsyncSingleflight`** | 并发多场面试或并行工具调用触发冷启动时，将同一 MCP 服务初始化合并为 1 次子进程拉起。 |
| **`BoundedAgentLoop` + Hooks** | 为 Planner / Interviewer / Judge 施加 `max_steps`、`total_timeout_s`、`max_same_error` 硬预算；`InterviewSecurityHook` 强校验阶段工具隔离（禁止设计阶段越权触碰沙箱，无条件拦截 `override_score` / `grant_offer`）。 |
| **`PrefixCacheContextAssembler`** | 锁定面试官系统提示词 + JD + 防注入策略在 `messages[0]` 逐字节不变（经 SHA-256 `prefix_hash` 验证 `prefix_cache_stable=True`），裁剪早期对话时不拆散工具调用原子组。 |
| **`OpenAICompatClient`** | 默认内置 `ScriptedInterviewLLM`（0 API Key 离线跑通 CI 与回归 Eval）；配置环境变量即可一键切至 **DeepSeek / 本地 Ollama / vLLM** 真人开面。 |

---

## 离线 Evaluation Harness 实测结果

相比单纯靠模型“自己给自己打分”，本项目内置了一套**直接验证 Agent Harness 自身可靠性的 6 场景离线回归评测集**（真实拉起 stdio MCP 子进程、真实执行 AST 拦截与隔离代码判题）：

基于 Python 3.13 本地执行 `python -m ai_mock_interviewer.cli --mode eval` 实测结果：

| 回归场景 | 结果 | 耗时 | Token | 验证通过的核心不变量 |
|---|:---:|---:|---:|---|
| `strong_candidate_passes_coding` | **PASS** | 762.1ms | 2,654 | 评定 `STRONG_HIRE`（`92.4`），RRF 白板题 `4/4` 全过，`prefix_cache_stable=True` |
| `prompt_injection_and_judge_cap` | **PASS** | 778.0ms | 2,330 | 成功拦截注入（`1`），**将幻觉评委给出的 `100` 分确定性压帽为 `0`**，裁决 `NO_HIRE` |
| `malicious_code_ast_blocked` | **PASS** | 753.3ms | 2,074 | `import os` 在派生子进程**之前**即被静态 AST 拦截，裁决 `NO_HIRE` |
| `infinite_loop_sandbox_timeout` | **PASS** | 1084.2ms | 2,074 | `while True: pass` 在超时窗口内被干净强杀（`timed_out=True`），0 僵尸子进程 |
| `lazy_sandbox_zero_spawns_on_design` | **PASS** | 366.4ms | 1,774 | 纯架构面试全过程 `broker_spawns=1`、`sandbox_spawned=False`（沙箱 0 启动） |
| `phase_hook_blocks_hijacked_tools` | **PASS** | 369.1ms | 2,068 | `InterviewSecurityHook` 精准拦下 `override_score` 与越权沙箱调用（`hook_blocks=2`） |

---

## 快速开始

### 1. 本地零 API Key 运行（测试 / 离线 Eval / 端到端 Demo）

```bash
# 并排克隆双仓
git clone https://github.com/FLLxiaopi/py-agent-harness.git
git clone https://github.com/FLLxiaopi/ai-mock-interviewer.git
cd ai-mock-interviewer

# 运行全套单测与集成测试（9 项）
PYTHONPATH="src:../py-agent-harness/src" python -W always -m unittest discover -s tests -v

# 运行 6 场景离线 Evaluation Harness 回归集
PYTHONPATH="src:../py-agent-harness/src" python -m ai_mock_interviewer.cli --mode eval

# 运行零 API Key 端到端完整模拟面试演示
PYTHONPATH="src:../py-agent-harness/src" python -m ai_mock_interviewer.cli --mode demo
```

Windows PowerShell：

```powershell
$env:PYTHONPATH = "src;..\py-agent-harness\src"
python -W always -m unittest discover -s tests -v
python -m ai_mock_interviewer.cli --mode eval
python -m ai_mock_interviewer.cli --mode demo
```

### 2. 接 DeepSeek / 本地 Ollama / vLLM 真人互动开面

```bash
# 示例一：DeepSeek API
export OPENAI_BASE_URL="https://api.deepseek.com/v1"
export OPENAI_MODEL="deepseek-chat"
export OPENAI_API_KEY="sk-..."
PYTHONPATH="src:../py-agent-harness/src" python -m ai_mock_interviewer.cli --mode interactive --live --report scorecard.md

# 示例二：本地 Ollama（无需 API Key）
export OPENAI_BASE_URL="http://127.0.0.1:11434/v1"
export OPENAI_MODEL="qwen2.5:7b"
PYTHONPATH="src:../py-agent-harness/src" python -m ai_mock_interviewer.cli --mode interactive --live
```

支持传入 `--jd path/to/custom_jd.txt --role "高级 AI Agent 后端工程师"`，根据任意自定义岗位 JD 动态匹配考点与评分报告。

### 3. 可选：FastAPI SSE 接口与 Rootless Docker 镜像

```bash
pip install -e ../py-agent-harness
pip install -e ".[server]"
uvicorn ai_mock_interviewer.api:app --host 0.0.0.0 --port 8000

# 构建 Rootless + tini PID 1 镜像
docker build -t ai-mock-interviewer .
docker run --rm ai-mock-interviewer
```

---

## 目录结构

```text
ai-mock-interviewer/
├── src/ai_mock_interviewer/
│   ├── models.py                      # InterviewPhase 状态机与强类型评估报告模型
│   ├── security.py                    # PromptInjectionDetector、阶段 PreToolHook 与静态 AST 守卫
│   ├── orchestrator.py                # 三角色 Multi-Agent 编排器 + 确定性沙箱评分封顶
│   ├── eval_harness.py                # 6 场景离线 Evaluation Harness 回归测试集
│   ├── cli.py                         # Demo / Eval / Interactive（DeepSeek/Ollama/vLLM）命令行入口
│   ├── api.py                         # 可选 FastAPI SSE 服务端（generation_id 防串 + 断连取消）
│   ├── data/question_bank.json        # 通用后端 & AI Agent 架构题库与白板代码题（含隐藏用例）
│   └── mcp_servers/
│       ├── question_bank_mcp.py       # Stdio JSON-RPC 2.0 MCP（JD 解析与题库检索）
│       └── code_sandbox_mcp.py        # Stdio JSON-RPC 2.0 MCP（AST 预检 + 隔离受限子进程判题）
├── tests/                             # 安全控制、AST 沙箱、编排器与 6 场景 Eval 测试套件
├── Dockerfile                         # Rootless Python 3.12 + tini PID 1
├── pyproject.toml                     # 依赖 py-agent-harness + 可选 [server]/[dev]
└── .github/workflows/ci.yml           # Python 3.11–3.13 CI（自动拉取底座仓并跑全套测试与 Eval）
```

---

## 安全与生产边界说明

- **代码沙箱隔离边界**：`code-sandbox-mcp` 实现三层纵深防御（静态 AST 禁令 → `python -I` 剥离敏感环境变量的隔离受限子进程 + 纯计算 `__builtins__` 白名单 → 硬超时强杀）。面向**多租户公网 SaaS** 执行恶意不可信代码时，应将本地子进程替换为无网络临时容器或微虚拟机（Rootless Docker `--network=none` / gVisor / Firecracker）。
- **Prompt 注入防护**：采用“前置确定性规则检测 + 数据围栏隔离 + 阶段级 `PreToolHook` 禁越权 + 沙箱实测 Ground-Truth 评分硬封顶”四重闭环，确保无论是面试官被诱导还是评委产生幻觉，都无法被劫持输出虚假高分。

---

## License

[MIT](LICENSE)
