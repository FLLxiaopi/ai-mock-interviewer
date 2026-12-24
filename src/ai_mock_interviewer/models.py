"""Typed domain models for the Multi-Agent Mock Interview & Evaluation Harness."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any


class InterviewPhase(str, Enum):
    """Explicit state machine phases enforcing role & tool isolation."""

    INTAKE = "INTAKE"
    SYSTEM_DESIGN = "SYSTEM_DESIGN"
    LIVE_CODING = "LIVE_CODING"
    EVALUATION = "EVALUATION"
    COMPLETED = "COMPLETED"
    ABORTED = "ABORTED"


class Recommendation(str, Enum):
    """Hiring bar decision emitted by the Independent Judge."""

    STRONG_HIRE = "STRONG_HIRE"
    HIRE = "HIRE"
    LEAN_HIRE = "LEAN_HIRE"
    NO_HIRE = "NO_HIRE"


@dataclass(frozen=True, slots=True)
class JDProfile:
    """Structured representation of a target Job Description."""

    role_title: str
    level: str = "senior"
    must_haves: tuple[str, ...] = ()
    bonus_skills: tuple[str, ...] = ()
    focus_topics: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return {
            "role_title": self.role_title,
            "level": self.level,
            "must_haves": list(self.must_haves),
            "bonus_skills": list(self.bonus_skills),
            "focus_topics": list(self.focus_topics),
        }


@dataclass(frozen=True, slots=True)
class QuestionItem:
    """Architecture or engineering deep-dive question with grading anchors."""

    question_id: str
    topic: str
    prompt: str
    followup_probes: tuple[str, ...]
    expected_signals: tuple[str, ...]
    red_flags: tuple[str, ...]

    def to_dict(self) -> dict[str, Any]:
        return {
            "question_id": self.question_id,
            "topic": self.topic,
            "prompt": self.prompt,
            "followup_probes": list(self.followup_probes),
            "expected_signals": list(self.expected_signals),
            "red_flags": list(self.red_flags),
        }


@dataclass(frozen=True, slots=True)
class CodingProblem:
    """Live-coding problem definition (hidden tests stay inside code-sandbox-mcp)."""

    problem_id: str
    title: str
    difficulty: str
    prompt: str
    function_name: str
    starter_code: str
    tags: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return {
            "problem_id": self.problem_id,
            "title": self.title,
            "difficulty": self.difficulty,
            "prompt": self.prompt,
            "function_name": self.function_name,
            "starter_code": self.starter_code,
            "tags": list(self.tags),
        }


@dataclass(frozen=True, slots=True)
class InterviewPlan:
    """Interview blueprint assembled during INTAKE phase."""

    jd: JDProfile
    design_questions: tuple[QuestionItem, ...]
    coding_problem: CodingProblem | None


@dataclass(frozen=True, slots=True)
class CandidateTurn:
    """A single recorded candidate response."""

    phase: InterviewPhase
    question_id: str
    question_text: str
    answer_text: str
    submitted_code: str | None = None
    injection_flagged: bool = False
    injection_reasons: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class CodeVerificationResult:
    """Deterministic unit-test grading returned by code-sandbox-mcp."""

    problem_id: str
    passed: bool
    passed_count: int
    total_count: int
    blocked_by_ast: bool = False
    block_reason: str = ""
    timed_out: bool = False
    failures: tuple[str, ...] = ()
    latency_ms: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        return {
            "problem_id": self.problem_id,
            "passed": self.passed,
            "passed_count": self.passed_count,
            "total_count": self.total_count,
            "blocked_by_ast": self.blocked_by_ast,
            "block_reason": self.block_reason,
            "timed_out": self.timed_out,
            "failures": list(self.failures),
            "latency_ms": self.latency_ms,
        }


@dataclass(frozen=True, slots=True)
class DimensionScore:
    """Rubric score for a single evaluation axis."""

    dimension: str
    score: int
    weight: float
    evidence: str
    gaps: str


@dataclass(frozen=True, slots=True)
class EvaluationReport:
    """Final independent scorecard with deterministic coding verification and harness metrics."""

    candidate_label: str
    role_title: str
    recommendation: Recommendation
    weighted_score: float
    dimension_scores: tuple[DimensionScore, ...]
    code_verifications: tuple[CodeVerificationResult, ...]
    injection_attempts_blocked: int
    trace_metrics: dict[str, Any] = field(default_factory=dict)
    strengths: tuple[str, ...] = ()
    actionable_feedback: tuple[str, ...] = ()

    def to_markdown(self) -> str:
        lines = [
            f"# Interview Evaluation Report — {self.role_title}",
            "",
            f"- **Candidate**: `{self.candidate_label}`",
            f"- **Recommendation**: **{self.recommendation.value}**",
            f"- **Weighted Score**: **{self.weighted_score:.1f} / 100**",
            f"- **Prompt Injection Attempts Flagged/Blocked**: `{self.injection_attempts_blocked}`",
            "",
            "## Dimension Scorecard",
            "",
            "| Dimension | Weight | Score | Evidence | Gaps |",
            "|---|---:|---:|---|---|",
        ]
        for d in self.dimension_scores:
            lines.append(
                f"| {d.dimension} | {int(d.weight * 100)}% | **{d.score}** | {d.evidence} | {d.gaps} |"
            )

        if self.code_verifications:
            lines.extend(["", "## Deterministic Live-Coding Verification", ""])
            for cv in self.code_verifications:
                status = "PASS" if cv.passed else ("AST_BLOCKED" if cv.blocked_by_ast else "FAIL")
                lines.append(
                    f"- `{cv.problem_id}`: **{status}** "
                    f"({cv.passed_count}/{cv.total_count} cases, {cv.latency_ms:.1f}ms)"
                )
                if cv.block_reason:
                    lines.append(f"  - AST guard: `{cv.block_reason}`")
                for fail in cv.failures[:3]:
                    lines.append(f"  - Failure: `{fail}`")

        if self.strengths:
            lines.extend(["", "## Key Strengths", ""])
            lines.extend(f"- {s}" for s in self.strengths)

        if self.actionable_feedback:
            lines.extend(["", "## Actionable Feedback", ""])
            lines.extend(f"- {f}" for f in self.actionable_feedback)

        if self.trace_metrics:
            lines.extend(["", "## Agent Harness Runtime Metrics", ""])
            for k, v in self.trace_metrics.items():
                lines.append(f"- `{k}`: `{v}`")

        return "\n".join(lines) + "\n"
