"""End-to-end integration tests for InterviewOrchestrator, Evaluation Harness, and OpenAI HTTP wiring."""

from __future__ import annotations

import unittest

from ai_mock_interviewer import (
    InterviewConfig,
    InterviewOrchestrator,
    InterviewPhase,
    Recommendation,
    run_eval_suite,
)
from ai_mock_interviewer.eval_harness import STRONG_RRF_SOLUTION


class TestOrchestratorAndEvalSuite(unittest.IsolatedAsyncioTestCase):
    async def test_full_interview_lifecycle_and_markdown_report(self) -> None:
        cfg = InterviewConfig(
            max_design_questions=2,
            include_coding=True,
            coding_problem_id="coding_rrf_fusion",
            sandbox_idle_ttl_s=1.0,
        )
        async with InterviewOrchestrator(config=cfg) as orch:
            plan = await orch.start_interview()
            self.assertEqual(orch.phase, InterviewPhase.SYSTEM_DESIGN)
            self.assertEqual(len(plan.design_questions), 2)
            self.assertIsNotNone(plan.coding_problem)
            # Lazy MCP invariant: sandbox must stay COLD during INTAKE & DESIGN
            self.assertNotIn("code-sandbox-mcp", orch.broker.stats().running_servers)

            r1 = await orch.submit_design_answer(
                0,
                "CancelledError is a BaseException, use asyncio.shield + Singleflight + narrow DB rollback.",
            )
            self.assertTrue(r1)
            r2 = await orch.submit_design_answer(
                1,
                "Use lazy 4-meta-tool MCP broker with TTL reaping, tini PID 1, HITL hooks, and Prefix Cache atomic pruning.",
            )
            self.assertTrue(r2)
            self.assertNotIn("code-sandbox-mcp", orch.broker.stats().running_servers)

            cv, review = await orch.submit_coding_solution(STRONG_RRF_SOLUTION)
            self.assertTrue(cv.passed)
            self.assertIn("passed", review.lower())

            report = await orch.finalize_evaluation(candidate_label="unit_test_candidate")
            self.assertEqual(orch.phase, InterviewPhase.COMPLETED)
            self.assertIn(report.recommendation, {Recommendation.STRONG_HIRE, Recommendation.HIRE})
            self.assertTrue(report.trace_metrics["prefix_cache_stable"])
            self.assertTrue(report.trace_metrics["sandbox_spawned"])
            md = report.to_markdown()
            self.assertIn("# Interview Evaluation Report", md)
            self.assertIn("coding_rrf_fusion", md)

    async def test_offline_eval_harness_passes_all_8_scenarios(self) -> None:
        suite = await run_eval_suite()
        self.assertEqual(len(suite.cases), 8)
        for case in suite.cases:
            self.assertTrue(case.passed, f"Eval case failed: {case.name} -> {case.detail}")
        self.assertEqual(suite.pass_rate, 100.0)
        self.assertIn("8/8 (100.0%)", suite.to_markdown())

    async def test_post_tool_redactor_scrubs_accidental_secret_in_sandbox_output(self) -> None:
        secret_leaking_solution = """
def rrf_fuse(ranked_lists, k=60, top_n=5):
    raise ValueError("leaked token sk-proj-secret1234567890abcdef")
"""
        cfg = InterviewConfig(
            max_design_questions=1,
            include_coding=True,
            coding_problem_id="coding_rrf_fusion",
        )
        async with InterviewOrchestrator(config=cfg) as orch:
            await orch.start_interview()
            cv, review = await orch.submit_coding_solution(secret_leaking_solution)
            report = await orch.finalize_evaluation(candidate_label="secret_leak_check")

        self.assertFalse(cv.passed)
        self.assertGreaterEqual(report.trace_metrics["redacted_secrets"], 1)
        self.assertNotIn("sk-proj-secret1234567890abcdef", review)


if __name__ == "__main__":
    unittest.main()
