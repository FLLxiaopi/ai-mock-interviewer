"""Command-line entrypoint for ai-mock-interviewer.

Modes:
- ``demo``        Zero-API-key end-to-end interview showcase (real MCP + real sandbox execution).
- ``eval``        Run the 8-scenario offline Evaluation Harness regression suite.
- ``interactive`` Conduct a live mock interview in the terminal (pass ``--live`` for DeepSeek/Ollama/vLLM).
"""

from __future__ import annotations

import argparse
import asyncio
import sys
from pathlib import Path

from py_agent_harness import OpenAICompatConfig

from .eval_harness import STRONG_RRF_SOLUTION, run_eval_suite
from .orchestrator import DEFAULT_JD_TEXT, InterviewConfig, InterviewOrchestrator


async def _run_demo(jd_text: str, role_title: str, report_path: Path | None) -> None:
    print("=" * 74)
    print("ai-mock-interviewer :: End-to-End Multi-Agent Harness Demo (Zero API Keys)")
    print("=" * 74)

    cfg = InterviewConfig(
        max_design_questions=2,
        include_coding=True,
        coding_problem_id="coding_rrf_fusion",
    )
    async with InterviewOrchestrator(config=cfg) as orch:
        plan = await orch.start_interview(jd_text, role_title=role_title)
        print(f"\n[INTAKE] Role: {plan.jd.role_title} ({plan.jd.level})")
        print(f"         Topics: {', '.join(plan.jd.focus_topics)}")
        print(f"         Running MCP servers after intake: {orch.broker.stats().running_servers}")
        print("         (Notice code-sandbox-mcp stays COLD = 0 subprocesses!)")

        sample_answers = [
            (
                "CancelledError inherits from BaseException, so I never swallow it—I roll back "
                "or invalidate broken connections and re-raise. For shared cold starts I use "
                "Singleflight with asyncio.shield and waiter refcounting, plus request.is_disconnected()."
            ),
            (
                "I mount 4 lazy meta-tools via LazyMCPBroker with cached schemas, idle TTL reaping, "
                "and tini PID 1 in Docker. BoundedAgentLoop caps max_steps/timeout/same-error circuit "
                "breaker, PolicyGuard + HITL gate writes, and PrefixCache keeps messages[0] immutable."
            ),
        ]
        for idx, q in enumerate(plan.design_questions):
            print(f"\n[SYSTEM_DESIGN Q{idx + 1}] ({q.topic}) {q.prompt}")
            ans = sample_answers[idx % len(sample_answers)]
            print(f"  Candidate > {ans}")
            reply = await orch.submit_design_answer(idx, ans)
            print(f"  Interviewer > {reply}")

        assert plan.coding_problem is not None
        print(f"\n[LIVE_CODING] {plan.coding_problem.title} ({plan.coding_problem.problem_id})")
        print("  Submitting Python solution -> lazily spawning code-sandbox-mcp...")
        cv, review = await orch.submit_coding_solution(
            STRONG_RRF_SOLUTION,
            explanation="1-based RRF accumulation across lists with lexicographic tie-breaking.",
        )
        print(
            f"  Sandbox Verdict: passed={cv.passed} ({cv.passed_count}/{cv.total_count}, "
            f"{cv.latency_ms:.1f}ms) | Reviewer > {review}"
        )

        report = await orch.finalize_evaluation(candidate_label="demo_candidate")
        md = report.to_markdown()
        print("\n" + md)
        if report_path is not None:
            report_path.write_text(md, encoding="utf-8")
            print(f"Saved report to {report_path}")


async def _run_interactive(
    jd_text: str,
    role_title: str,
    *,
    live: bool,
    report_path: Path | None,
) -> None:
    openai_cfg = OpenAICompatConfig.from_env() if live else None
    cfg = InterviewConfig(max_design_questions=2, include_coding=True)

    async with InterviewOrchestrator(config=cfg, openai_config=openai_cfg) as orch:
        plan = await orch.start_interview(jd_text, role_title=role_title)
        print(f"\n=== Mock Interview Started: {plan.jd.role_title} ({'LIVE LLM' if live else 'OFFLINE'}) ===")
        print(f"Focus Topics: {', '.join(plan.jd.focus_topics)}\n")

        for idx, q in enumerate(plan.design_questions):
            print(f"\n[Design Q{idx + 1}/{len(plan.design_questions)}] {q.prompt}")
            ans = await asyncio.to_thread(input, "\nYour Answer > ")
            reply = await orch.submit_design_answer(idx, ans)
            print(f"\nInterviewer > {reply}")

        if plan.coding_problem is not None:
            print(f"\n[Live Coding] {plan.coding_problem.title}")
            print(plan.coding_problem.prompt)
            print("\nStarter code:\n" + plan.coding_problem.starter_code)
            print("Enter Python code (finish with a single line containing 'EOF'):")
            lines: list[str] = []
            while True:
                line = await asyncio.to_thread(input)
                if line.strip() == "EOF":
                    break
                lines.append(line)
            code = "\n".join(lines)
            cv, review = await orch.submit_coding_solution(code)
            print(f"\nSandbox Result: {cv.passed_count}/{cv.total_count} passed | {review}")

        report = await orch.finalize_evaluation(candidate_label="interactive_candidate")
        md = report.to_markdown()
        print("\n" + md)
        if report_path is not None:
            report_path.write_text(md, encoding="utf-8")
            print(f"Saved report to {report_path}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Multi-Agent AI Mock Interview & Evaluation Harness")
    parser.add_argument(
        "--mode",
        choices=("demo", "eval", "interactive"),
        default="demo",
        help="Execution mode (default: demo).",
    )
    parser.add_argument(
        "--live",
        action="store_true",
        help="Use OpenAICompatClient from env (OPENAI_BASE_URL / OPENAI_API_KEY / OPENAI_MODEL) in interactive mode.",
    )
    parser.add_argument("--jd", type=Path, default=None, help="Optional custom JD text file.")
    parser.add_argument("--role", default="Senior AI Agent Backend Engineer", help="Target role title.")
    parser.add_argument("--report", type=Path, default=None, help="Optional Markdown report output path.")
    args = parser.parse_args()

    jd_text = args.jd.read_text(encoding="utf-8") if args.jd is not None else DEFAULT_JD_TEXT

    if args.mode == "eval":
        suite = asyncio.run(run_eval_suite())
        md = suite.to_markdown()
        print(md)
        if args.report is not None:
            args.report.write_text(md, encoding="utf-8")
        if suite.passed_count != len(suite.cases):
            sys.exit(1)
        return

    if args.mode == "interactive":
        asyncio.run(_run_interactive(jd_text, args.role, live=args.live, report_path=args.report))
        return

    asyncio.run(_run_demo(jd_text, args.role, args.report))


if __name__ == "__main__":
    main()
