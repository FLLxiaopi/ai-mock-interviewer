"""Optional FastAPI + AsyncIO SSE serving layer for ai-mock-interviewer.

Demonstrates:
- Session lifecycle management with clean MCP subprocess reaping on shutdown.
- SSE streaming with ``generation_id`` fencing and ``request.is_disconnected()`` cancellation.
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

from py_agent_harness import OpenAICompatConfig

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


class CodeSubmitReq(BaseModel):
    code: str = Field(..., min_length=1, max_length=10000)
    explanation: str = Field(default="", max_length=2000)


class _SessionSlot:
    def __init__(self, orchestrator: InterviewOrchestrator) -> None:
        self.orchestrator = orchestrator
        self.generation = 0
        self.active_task: asyncio.Task[Any] | None = None

    def next_generation(self, task: asyncio.Task[Any]) -> int:
        if self.active_task is not None and not self.active_task.done():
            self.active_task.cancel()
        self.generation += 1
        self.active_task = task
        return self.generation


_SESSIONS: dict[str, _SessionSlot] = {}


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    try:
        yield
    finally:
        for slot in list(_SESSIONS.values()):
            await slot.orchestrator.aclose()
        _SESSIONS.clear()


app = FastAPI(title="ai-mock-interviewer API", version="0.1.0", lifespan=lifespan)


def _sse(event: str, data: dict[str, Any]) -> str:
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


def _require_slot(session_id: str) -> _SessionSlot:
    slot = _SESSIONS.get(session_id)
    if slot is None:
        raise HTTPException(status_code=404, detail=f"Unknown interview session '{session_id}'")
    return slot


@app.get("/healthz")
async def healthz() -> dict[str, Any]:
    return {
        "status": "ok",
        "active_sessions": len(_SESSIONS),
        "live_llm_configured": bool(os.environ.get("OPENAI_API_KEY") or os.environ.get("OPENAI_BASE_URL")),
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
    _SESSIONS[session_id] = _SessionSlot(orch)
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
    slot = _require_slot(session_id)
    task = asyncio.create_task(
        slot.orchestrator.submit_design_answer(body.question_index, body.answer_text)
    )
    gen = slot.next_generation(task)

    async def _gen() -> AsyncIterator[str]:
        yield _sse("meta", {"session_id": session_id, "generation_id": gen})
        try:
            while not task.done():
                if await request.is_disconnected():
                    task.cancel()
                    return
                await asyncio.sleep(0.05)
            try:
                reply = await task
            except asyncio.CancelledError:
                if slot.generation != gen:
                    yield _sse("superseded", {"generation_id": gen})
                    return
                raise
            if slot.generation != gen:
                yield _sse("superseded", {"generation_id": gen})
                return
            yield _sse("reply", {"generation_id": gen, "phase": slot.orchestrator.phase.value, "text": reply})
        except asyncio.CancelledError:
            if not task.done():
                task.cancel()
            raise

    return StreamingResponse(_gen(), media_type="text/event-stream")


@app.post("/v1/interviews/{session_id}/code")
async def submit_code(session_id: str, body: CodeSubmitReq) -> dict[str, Any]:
    slot = _require_slot(session_id)
    cv, review = await slot.orchestrator.submit_coding_solution(
        body.code,
        explanation=body.explanation,
    )
    return {"verification": cv.to_dict(), "review": review}


@app.post("/v1/interviews/{session_id}/finalize")
async def finalize_interview(session_id: str, candidate_label: str = "candidate") -> dict[str, Any]:
    slot = _require_slot(session_id)
    report = await slot.orchestrator.finalize_evaluation(candidate_label=candidate_label)
    await slot.orchestrator.aclose()
    _SESSIONS.pop(session_id, None)
    return {
        "recommendation": report.recommendation.value,
        "weighted_score": report.weighted_score,
        "injection_attempts_blocked": report.injection_attempts_blocked,
        "trace_metrics": report.trace_metrics,
        "markdown": report.to_markdown(),
    }
