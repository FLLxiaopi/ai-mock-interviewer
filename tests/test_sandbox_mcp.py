"""Integration tests for code-sandbox-mcp isolated verification on both coding problems."""

from __future__ import annotations

import unittest

from ai_mock_interviewer.mcp_servers.code_sandbox_mcp import verify_python_solution

VALID_ATOMIC_PRUNE = """
def prune_atomic_turns(messages, max_messages):
    if max_messages <= 0:
        return []
    groups = []
    i = 0
    while i < len(messages):
        m = messages[i]
        if m.get("role") == "assistant" and m.get("tool_calls"):
            g = [m]
            i += 1
            while i < len(messages) and messages[i].get("role") == "tool":
                g.append(messages[i])
                i += 1
            groups.append(g)
        else:
            groups.append([m])
            i += 1
    kept = []
    used = 0
    for g in reversed(groups):
        if used + len(g) <= max_messages:
            kept.append(g)
            used += len(g)
        else:
            break
    out = []
    for g in reversed(kept):
        out.extend(g)
    return out
"""


class TestCodeSandboxVerifier(unittest.TestCase):
    def test_valid_atomic_prune_passes_all_hidden_cases(self) -> None:
        res = verify_python_solution("coding_atomic_prune", VALID_ATOMIC_PRUNE, timeout_s=2.0)
        self.assertTrue(res["passed"], res)
        self.assertEqual(res["passed_count"], res["total_count"])
        self.assertFalse(res["blocked_by_ast"])
        self.assertFalse(res["timed_out"])

    def test_ast_blocks_os_and_dunder_escapes(self) -> None:
        res = verify_python_solution(
            "coding_rrf_fusion",
            "def rrf_fuse(a, k=60, top_n=5):\n    return ().__class__.__bases__[0].__subclasses__()",
        )
        self.assertFalse(res["passed"])
        self.assertTrue(res["blocked_by_ast"])
        self.assertIn("Blocked dunder attribute access", res["block_reason"])

    def test_infinite_loop_killed_by_timeout(self) -> None:
        res = verify_python_solution(
            "coding_rrf_fusion",
            "def rrf_fuse(a, k=60, top_n=5):\n    while True:\n        pass",
            timeout_s=0.3,
        )
        self.assertFalse(res["passed"])
        self.assertTrue(res["timed_out"])


if __name__ == "__main__":
    unittest.main()
