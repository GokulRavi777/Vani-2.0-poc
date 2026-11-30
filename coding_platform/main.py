"""
Standalone Coding Platform FastAPI + MCP Server (port 8100).
- Stores coding questions (bank + LLM-decided custom questions) with sample tests,
  hidden tests, time limits, and memory limits.
- Exposes MCP tools at `/mcp` for LangChain / LangGraph.
- Serves the Monaco Workspace UI at `/workspace/{challenge_token}` and execution APIs.
"""

import json
import secrets
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from fastapi import Depends, FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse
from pydantic import BaseModel
from sqlalchemy.orm import Session

from coding_platform.database import Base, SessionLocal, engine, get_db
from coding_platform.mcp_server import mcp
from coding_platform.models import CodingQuestion, CodingSession
from coding_platform.sandbox import SUPPORTED_LANGUAGES, generate_starter_code, normalize_language, run_code_tests
from coding_platform.seed import seed_coding_questions
from coding_platform.workspace_ui import render_workspace_html


@asynccontextmanager
async def lifespan(_app: FastAPI):
    Base.metadata.create_all(bind=engine)
    db = SessionLocal()
    try:
        seed_coding_questions(db)
    finally:
        db.close()

    async with mcp.session_manager.run():
        yield


app = FastAPI(
    title="VANI Standalone Coding Platform",
    version="1.0.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Mount MCP Streamable HTTP endpoint at /mcp
app.mount("/mcp", mcp.streamable_http_app())


class CreateQuestionRequest(BaseModel):
    id: Optional[str] = None
    skill: str = "Python"
    sub_skill: Optional[str] = None
    difficulty: str = "medium"
    title: str
    problem_statement: str
    language: str = "python"
    function_name: str
    starter_code: str
    sample_tests: List[Dict[str, Any]]
    hidden_tests: List[Dict[str, Any]] = []
    time_limit_seconds: float = 5.0
    memory_limit_mb: int = 128
    source: str = "bank"


class RunCodePayload(BaseModel):
    code: str
    language: Optional[str] = None


class SubmitCodePayload(BaseModel):
    code: str
    language: Optional[str] = None
    proctoring_events: List[Dict[str, Any]] = []


@app.get("/")
def root():
    return {
        "service": "VANI Standalone Coding Platform",
        "status": "running",
        "endpoints": {
            "health": "/api/health",
            "questions": "/api/questions",
            "docs": "/docs",
            "mcp": "/mcp",
            "workspace": "/workspace/{challenge_token}",
        },
    }


@app.get("/api/health")
def health_check():
    return {"status": "ok", "service": "coding_platform", "mcp_endpoint": "/mcp"}


@app.get("/api/questions")
def list_questions(skill: Optional[str] = None, db: Session = Depends(get_db)):
    q = db.query(CodingQuestion)
    if skill:
        q = q.filter(CodingQuestion.skill.ilike(f"%{skill}%"))
    rows = q.all()
    return {
        "questions": [
            {
                "id": r.id,
                "skill": r.skill,
                "sub_skill": r.sub_skill,
                "difficulty": r.difficulty,
                "title": r.title,
                "language": r.language,
                "time_limit_seconds": r.time_limit_seconds,
                "memory_limit_mb": r.memory_limit_mb,
                "source": r.source,
                "sample_tests_count": len(json.loads(r.sample_tests_json or "[]")),
                "hidden_tests_count": len(json.loads(r.hidden_tests_json or "[]")),
            }
            for r in rows
        ]
    }


@app.post("/api/questions")
def store_question(req: CreateQuestionRequest, db: Session = Depends(get_db)):
    q_id = req.id or f"cq_{secrets.token_hex(6)}"
    existing = db.query(CodingQuestion).filter(CodingQuestion.id == q_id).first()
    if existing:
        raise HTTPException(status_code=409, detail=f"Question '{q_id}' already exists.")

    row = CodingQuestion(
        id=q_id,
        skill=req.skill,
        sub_skill=req.sub_skill,
        difficulty=req.difficulty,
        title=req.title,
        problem_statement=req.problem_statement,
        language=req.language.lower(),
        function_name=req.function_name,
        starter_code=req.starter_code,
        sample_tests_json=json.dumps(req.sample_tests),
        hidden_tests_json=json.dumps(req.hidden_tests),
        time_limit_seconds=req.time_limit_seconds,
        memory_limit_mb=req.memory_limit_mb,
        source=req.source,
    )
    db.add(row)
    db.commit()
    return {"status": "created", "id": row.id, "title": row.title}


@app.get("/workspace/{challenge_token}", response_class=HTMLResponse)
def workspace_page(challenge_token: str):
    return HTMLResponse(content=render_workspace_html(challenge_token))


@app.get("/api/workspace/{challenge_token}")
def get_workspace_data(challenge_token: str, db: Session = Depends(get_db)):
    sess = db.query(CodingSession).filter(CodingSession.challenge_token == challenge_token).first()
    if not sess or not sess.question:
        raise HTTPException(status_code=404, detail="Coding session not found.")

    now = datetime.now(timezone.utc)
    expires_at = sess.expires_at
    if expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=timezone.utc)
    seconds_remaining = max(0.0, (expires_at - now).total_seconds())

    q = sess.question
    # Only return sample_tests; hidden_tests remain strictly server-side
    sample_tests = json.loads(q.sample_tests_json or "[]")
    default_lang = normalize_language(q.language)
    starter_codes = {
        lang: generate_starter_code(
            language=lang,
            function_name=q.function_name,
            sample_tests=sample_tests,
            python_starter=q.starter_code if default_lang == "python" else None,
        )
        for lang in SUPPORTED_LANGUAGES
    }
    if default_lang in starter_codes and q.starter_code:
        starter_codes[default_lang] = q.starter_code

    return {
        "challenge_token": sess.challenge_token,
        "status": sess.status,
        "question_id": q.id,
        "skill": q.skill,
        "title": q.title,
        "problem_statement": q.problem_statement,
        "language": default_lang,
        "supported_languages": SUPPORTED_LANGUAGES,
        "starter_codes": starter_codes,
        "function_name": q.function_name,
        "starter_code": starter_codes[default_lang],
        "sample_tests": sample_tests,
        "time_limit_seconds": q.time_limit_seconds,
        "memory_limit_mb": q.memory_limit_mb,
        "seconds_remaining": seconds_remaining,
    }


@app.post("/api/workspace/{challenge_token}/run")
def run_sample_tests(challenge_token: str, req: RunCodePayload, db: Session = Depends(get_db)):
    sess = db.query(CodingSession).filter(CodingSession.challenge_token == challenge_token).first()
    if not sess or not sess.question:
        raise HTTPException(status_code=404, detail="Coding session not found.")
    if sess.status == "EXPIRED":
        raise HTTPException(status_code=400, detail="Coding session has expired.")

    q = sess.question
    lang = normalize_language(req.language or q.language)
    sample_tests = json.loads(q.sample_tests_json or "[]")
    return run_code_tests(
        code=req.code,
        language=lang,
        function_name=q.function_name,
        test_cases=sample_tests,
        timeout_seconds=q.time_limit_seconds,
        memory_limit_mb=q.memory_limit_mb,
    )


@app.post("/api/workspace/{challenge_token}/submit")
def submit_solution(challenge_token: str, req: SubmitCodePayload, db: Session = Depends(get_db)):
    sess = db.query(CodingSession).filter(CodingSession.challenge_token == challenge_token).first()
    if not sess or not sess.question:
        raise HTTPException(status_code=404, detail="Coding session not found.")
    if sess.status == "EXPIRED":
        raise HTTPException(status_code=400, detail="Coding session has expired.")

    q = sess.question
    lang = normalize_language(req.language or q.language)
    sample_tests = json.loads(q.sample_tests_json or "[]")
    hidden_tests = json.loads(q.hidden_tests_json or "[]")

    sample_res = run_code_tests(
        code=req.code,
        language=lang,
        function_name=q.function_name,
        test_cases=sample_tests,
        timeout_seconds=q.time_limit_seconds,
        memory_limit_mb=q.memory_limit_mb,
    )
    hidden_res = run_code_tests(
        code=req.code,
        language=lang,
        function_name=q.function_name,
        test_cases=hidden_tests,
        timeout_seconds=q.time_limit_seconds,
        memory_limit_mb=q.memory_limit_mb,
    ) if hidden_tests else {"passed": 0, "total": 0, "all_passed": True, "runtime_ms": 0.0}

    total_passed = sample_res["passed"] + hidden_res["passed"]
    total_tests = sample_res["total"] + hidden_res["total"]
    combined_runtime = round(sample_res.get("runtime_ms", 0.0) + hidden_res.get("runtime_ms", 0.0), 2)

    evaluation = {
        "question_id": q.id,
        "problem_title": q.title,
        "passed": total_passed,
        "total": total_tests,
        "all_passed": total_passed == total_tests and total_tests > 0,
        "sample_passed": sample_res["passed"],
        "sample_total": sample_res["total"],
        "hidden_passed": hidden_res["passed"],
        "hidden_total": hidden_res["total"],
        "runtime_ms": combined_runtime,
        "time_limit_seconds": q.time_limit_seconds,
        "memory_limit_mb": q.memory_limit_mb,
        "sandbox_mode": sample_res.get("sandbox_mode"),
        "error": sample_res.get("error") or hidden_res.get("error"),
    }

    sess.status = "SUBMITTED"
    sess.submitted_code = req.code
    sess.sample_passed = sample_res["passed"]
    sess.hidden_passed = hidden_res["passed"]
    sess.total_tests = total_tests
    sess.runtime_ms = combined_runtime
    sess.evaluation_json = json.dumps(evaluation)
    sess.proctoring_events_json = json.dumps(req.proctoring_events or [])
    sess.submitted_at = datetime.now(timezone.utc)
    db.commit()

    return {
        "status": "SUBMITTED",
        "challenge_token": sess.challenge_token,
        "sandbox_result": {
            **sample_res,
            "passed": total_passed,
            "total": total_tests,
            "all_passed": evaluation["all_passed"],
            "hidden_passed": hidden_res["passed"],
            "hidden_total": hidden_res["total"],
        },
        "evaluation": evaluation,
    }
