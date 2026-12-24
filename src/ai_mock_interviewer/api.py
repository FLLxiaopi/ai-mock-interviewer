"""Optional FastAPI + AsyncIO SSE serving layer for ai-mock-interviewer.

Demonstrates py-agent-harness v0.2 serving patterns:
- Session lifecycle management with clean MCP subprocess reaping on shutdown.
- ``TurnDebouncer`` coalescing bursty candidate design replies, deduplicating ``msg_id``
  retries, cancelling stale in-flight turns, and fencing superseded SSE streams.
- Cooperative disconnect cancellation via ``request.is_disconnected()``.
- Isolated coding verification endpoint lazily spawning ``code-sandbox-mcp``.

Run with optional extras installed:
    pip install -e ".[server]"
    uvicorn ai_mock_interviewer.api:app --host 0.0.0.0 --port 8000
"""

from __future__ import annotations

import asyncio
import json
import os
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

from py_agent_harness import (
    DebounceConfig,
    OpenAICompatConfig,
    TurnBatch,
    TurnDebouncer,
    TurnOutcomeStatus,
)

from .orchestrator import DEFAULT_JD_TEXT, InterviewConfig, InterviewOrchestrator

try:
    from fastapi import FastAPI, HTTPException, Request
    from fastapi.responses import StreamingResponse
    from pydantic import BaseModel, Field
except ImportError as exc:  # pragma: no cover - optional extra
    raise ImportError(
        "FastAPI server requires optional extras: pip install 'ai-mock-interviewer[server]'"
    ) from exc


class CreateInterviewReq(BaseModel):
    role_title: str = Field(default="Senior AI Agent Backend Engineer", max_length=120)
    jd_text: str = Field(default=DEFAULT_JD_TEXT, max_length=8000)
    include_coding: bool = True
    use_live_llm: bool = False


class DesignAnswerReq(BaseModel):
    question_index: int = Field(..., ge=0)
    answer_text: str = Field(..., min_length=1, max_length=8000)
    msg_id: str | None = Field(default=None, max_length=64)


class CodeSubmitReq(BaseModel):
    code: str = Field(..., min_length=1, max_length=10000)
    explanation: str = Field(default="", max_length=2000)


_SESSIONS: dict[str, InterviewOrchestrator] = {}


async def _handle_debounced_design_turn(batch: TurnBatch[tuple[int, str]]) -> str:
    orch = _SESSIONS.get(batch.session_id)
    if orch is None:
        raise RuntimeError(f"Session '{batch.session_id}' closed before debounced execution")
    question_index = batch.messages[-1].payload[0]
    merged_answer = "\n".join(msg.payload[1] for msg in batch.messages)
    return await orch.submit_design_answer(question_index, merged_answer)


_DEBOUNCER: TurnDebouncer[tuple[int, str], str] = TurnDebouncer(
    _handle_debounced_design_turn,
    config=DebounceConfig(idle_window_s=0.15, max_wait_s=1.0, cancel_in_flight=True),
)


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    try:
        yield
    finally:
        await _DEBOUNCER.aclose()
        for orch in list(_SESSIONS.values()):
            await orch.aclose()
        _SESSIONS.clear()


app = FastAPI(title="ai-mock-interviewer API", version="0.2.0", lifespan=lifespan)


def _sse(event: str, data: dict[str, Any]) -> str:
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


def _require_orch(session_id: str) -> InterviewOrchestrator:
    orch = _SESSIONS.get(session_id)
    if orch is None:
        raise HTTPException(status_code=404, detail=f"Unknown interview session '{session_id}'")
    return orch


@app.get("/healthz")
async def healthz() -> dict[str, Any]:
    d_stats = _DEBOUNCER.stats()
    return {
        "status": "ok",
        "active_sessions": len(_SESSIONS),
        "debounced_batches": d_stats.batches_completed,
        "in_flight_cancelled": d_stats.in_flight_cancelled,
        "live_llm_configured": bool(
            os.environ.get("OPENAI_API_KEY") or os.environ.get("OPENAI_BASE_URL")
        ),
    }


@app.post("/v1/interviews")
async def create_interview(body: CreateInterviewReq) -> dict[str, Any]:
    session_id = uuid.uuid4().hex[:12]
    openai_cfg = OpenAICompatConfig.from_env() if body.use_live_llm else None
    orch = InterviewOrchestrator(
        config=InterviewConfig(include_coding=body.include_coding),
        openai_config=openai_cfg,
    )
    await orch.__aenter__()
    plan = await orch.start_interview(body.jd_text, role_title=body.role_title)
    _SESSIONS[session_id] = orch
    return {
        "session_id": session_id,
        "phase": orch.phase.value,
        "jd": plan.jd.to_dict(),
        "design_questions": [q.to_dict() for q in plan.design_questions],
        "coding_problem": plan.coding_problem.to_dict() if plan.coding_problem else None,
    }


@app.post("/v1/interviews/{session_id}/design/stream")
async def stream_design_turn(
    session_id: str,
    body: DesignAnswerReq,
    request: Request,
) -> StreamingResponse:
    orch = _require_orch(session_id)
    handle = await _DEBOUNCER.submit(
        session_id,
        (body.question_index, body.answer_text),
        msg_id=body.msg_id,
    )

    async def _gen() -> AsyncIterator[str]:
        yield _sse(
            "meta",
            {
                "session_id": session_id,
                "generation_id": handle.generation_id,
                "deduped": handle.deduped,
            },
        )
        wait_task = asyncio.create_task(handle.wait())
        try:
            while not wait_task.done():
                if await request.is_disconnected():
                    wait_task.cancel()
                    return
                await asyncio.sleep(0.05)

            outcome = await wait_task
            if outcome.status == TurnOutcomeStatus.SUPERSEDED:
                yield _sse(
                    "superseded",
                    {
                        "generation_id": outcome.generation_id,
                        "superseded_by": outcome.superseded_by_generation,
                    },
                )
                return
            if outcome.status == TurnOutcomeStatus.DEDUPED:
                yield _sse("deduped", {"generation_id": outcome.generation_id})
                return
            if outcome.status != TurnOutcomeStatus.COMPLETED:
                yield _sse(
                    "error",
                    {
                        "generation_id": outcome.generation_id,
                        "status": outcome.status.value,
                        "detail": str(outcome.error or "turn did not complete"),
                    },
                )
                return
            yield _sse(
                "reply",
                {
                    "generation_id": outcome.generation_id,
                    "batch_size": outcome.batch_size,
                    "recomputed": outcome.recomputed,
                    "phase": orch.phase.value,
                    "text": outcome.result,
                },
            )
        except asyncio.CancelledError:
            if not wait_task.done():
                wait_task.cancel()
            raise

    return StreamingResponse(_gen(), media_type="text/event-stream")


@app.post("/v1/interviews/{session_id}/code")
async def submit_code(session_id: str, body: CodeSubmitReq) -> dict[str, Any]:
    orch = _require_orch(session_id)
    cv, review = await orch.submit_coding_solution(
        body.code,
        explanation=body.explanation,
    )
    return {"verification": cv.to_dict(), "review": review}


@app.post("/v1/interviews/{session_id}/finalize")
async def finalize_interview(
    session_id: str,
    candidate_label: str = "candidate",
) -> dict[str, Any]:
    orch = _require_orch(session_id)
    report = await orch.finalize_evaluation(candidate_label=candidate_label)
    await orch.aclose()
    _SESSIONS.pop(session_id, None)
    return {
        "recommendation": report.recommendation.value,
        "weighted_score": report.weighted_score,
        "injection_attempts_blocked": report.injection_attempts_blocked,
        "trace_metrics": report.trace_metrics,
        "markdown": report.to_markdown(),
    }
