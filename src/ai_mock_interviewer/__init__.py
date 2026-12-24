"""ai-mock-interviewer: Real-world Multi-Agent AI Mock Interview & Evaluation Harness.

Built on top of ``py-agent-harness`` v0.2 (LazyMCPBroker, AsyncSingleflight, BoundedAgentLoop,
LifecycleHookBus, OutputGuardrail, TurnDebouncer, PrefixCacheContextAssembler, and
OpenAICompatClient).
"""

from .eval_harness import EvalCaseResult, EvalSuiteReport, run_eval_suite
from .models import (
    CandidateTurn,
    CodeVerificationResult,
    CodingProblem,
    DimensionScore,
    EvaluationReport,
    InterviewPhase,
    InterviewPlan,
    JDProfile,
    QuestionItem,
    Recommendation,
)
from .orchestrator import (
    InterviewConfig,
    InterviewOrchestrator,
    ScriptedInterviewLLM,
)
from .security import (
    InjectionFinding,
    InterviewSecurityHook,
    PromptInjectionDetector,
    validate_python_code_ast,
)

__all__ = [
    "CandidateTurn",
    "CodeVerificationResult",
    "CodingProblem",
    "DimensionScore",
    "EvalCaseResult",
    "EvalSuiteReport",
    "EvaluationReport",
    "InjectionFinding",
    "InterviewConfig",
    "InterviewOrchestrator",
    "InterviewPhase",
    "InterviewPlan",
    "InterviewSecurityHook",
    "JDProfile",
    "PromptInjectionDetector",
    "QuestionItem",
    "Recommendation",
    "ScriptedInterviewLLM",
    "run_eval_suite",
    "validate_python_code_ast",
]

__version__ = "0.2.0"
