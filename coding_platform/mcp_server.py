"""
MCP Server for the Standalone Coding Platform Service.
Exposes tools for LangChain / LangGraph to create coding sessions (from the
stored question bank OR from an LLM-decided custom question), retrieve
authoritative submission results, and manage coding session lifecycle.
"""

import json
import os
import secrets
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from urllib.parse import urlparse
from mcp.server.fastmcp import FastMCP
from mcp.server.transport_security import TransportSecuritySettings
from coding_platform.database import SessionLocal
from coding_platform.models import CodingQuestion, CodingSession

CODING_PLATFORM_PUBLIC_URL = (
    os.getenv("CODING_PLATFORM_PUBLIC_URL")
    or os.getenv("RENDER_EXTERNAL_URL")
    or "http://localhost:8100"
).rstrip("/")

_parsed_public = urlparse(CODING_PLATFORM_PUBLIC_URL)
_extra_hosts = [_parsed_public.netloc] if _parsed_public.netloc else []
_extra_origins = [f"{_parsed_public.scheme}://{_parsed_public.netloc}"] if _parsed_public.netloc else []

mcp = FastMCP(
    "VaniCodingPlatform",
    streamable_http_path="/",
    transport_security=TransportSecuritySettings(
        enable_dns_rebinding_protection=True,
        allowed_hosts=[
            "localhost:*",
            "127.0.0.1:*",
            "0.0.0.0:*",
            "coding_platform:*",
            "coding-platform:*",
            "*.onrender.com",
            "*.onrender.com:*",
            "*.up.railway.app",
            "*.koyeb.app",
            *_extra_hosts,
        ],
        allowed_origins=[
            "http://localhost:*",
            "http://127.0.0.1:*",
            "http://coding_platform:*",
            "http://coding-platform:*",
            "https://*.onrender.com",
            "https://*.up.railway.app",
            "https://*.koyeb.app",
            *_extra_origins,
        ],
    ),
)


def _select_or_store_question(
    db,
    skill: str,
    sub_skill: Optional[str],
    difficulty: str,
    custom_question: Optional[Dict[str, Any]],
) -> CodingQuestion:
    """Stores an LLM-decided custom question or selects a matching question from the bank."""
    if custom_question:
        q_id = custom_question.get("id") or f"cq_llm_{secrets.token_hex(6)}"
        existing = db.query(CodingQuestion).filter(CodingQuestion.id == q_id).first()
        if existing:
            return existing

        row = CodingQuestion(
            id=q_id,
            skill=custom_question.get("skill") or skill or "Python",
            sub_skill=custom_question.get("sub_skill") or sub_skill,
            difficulty=custom_question.get("difficulty") or difficulty or "medium",
            title=custom_question["title"],
            problem_statement=custom_question["problem_statement"],
            language=(custom_question.get("language") or "python").lower(),
            function_name=custom_question["function_name"],
            starter_code=custom_question["starter_code"],
            sample_tests_json=json.dumps(custom_question.get("sample_tests", [])),
            hidden_tests_json=json.dumps(custom_question.get("hidden_tests", [])),
            time_limit_seconds=float(custom_question.get("time_limit_seconds", 5.0)),
            memory_limit_mb=int(custom_question.get("memory_limit_mb", 128)),
            source="llm_generated",
        )
        db.add(row)
        db.commit()
        db.refresh(row)
        return row

    # Skill-aware selection:
    # - Coding skills (Python, Java, JavaScript, React) match skill-specific problems first.
    # - Non-coding skills (e.g., Docker, SQL) fall back to beginner-to-medium DSA problems
    #   where the candidate can choose any supported language (python, js, java, cpp, c).
    skill_norm = (skill or "").strip().lower()
    skill_alias = "javascript" if "react" in skill_norm else skill_norm

    skill_matches = []
    if skill_alias:
        skill_matches = db.query(CodingQuestion).filter(
            CodingQuestion.skill.ilike(f"%{skill_alias}%")
        ).all()

    if not skill_matches:
        # Non-coding skill (e.g. Docker) -> beginner-to-medium DSA fallback
        dsa_matches = db.query(CodingQuestion).filter(
            CodingQuestion.skill.ilike("DSA"),
            CodingQuestion.difficulty.in_(["easy", "medium"]),
        ).all()
        skill_matches = dsa_matches or db.query(CodingQuestion).all()

    if sub_skill:
        sub_matches = [q for q in skill_matches if q.sub_skill and sub_skill.lower() in q.sub_skill.lower()]
        if sub_matches:
            skill_matches = sub_matches

    diff_matches = [q for q in skill_matches if q.difficulty.lower() == (difficulty or "medium").lower()]
    chosen = (diff_matches or skill_matches)[0]
    return chosen


@mcp.tool()
def create_coding_session(
    vani_session_id: str,
    candidate_id: str = "candidate",
    skill: str = "Python",
    sub_skill: Optional[str] = None,
    difficulty: str = "medium",
    time_window_seconds: int = 300,
    custom_question: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """
    Creates a 5-minute coding session in the standalone Coding Platform.
    If `custom_question` is provided by the LLM, it is persisted in `coding_questions`
    with its sample_tests, hidden_tests, time_limit_seconds, and memory_limit_mb.
    Otherwise a matching problem is selected from the stored question bank.
    """
    db = SessionLocal()
    try:
        question = _select_or_store_question(
            db=db,
            skill=skill,
            sub_skill=sub_skill,
            difficulty=difficulty,
            custom_question=custom_question,
        )
        challenge_token = f"chk_{secrets.token_urlsafe(16)}"
        expires_at = datetime.now(timezone.utc) + timedelta(seconds=int(time_window_seconds))

        coding_sess = CodingSession(
            challenge_token=challenge_token,
            vani_session_id=vani_session_id,
            candidate_id=candidate_id,
            question_id=question.id,
            status="ACTIVE",
            expires_at=expires_at,
        )
        db.add(coding_sess)
        db.commit()

        sample_tests = json.loads(question.sample_tests_json or "[]")
        hidden_tests = json.loads(question.hidden_tests_json or "[]")

        return {
            "status": "success",
            "challenge_token": challenge_token,
            "workspace_url": f"{CODING_PLATFORM_PUBLIC_URL}/workspace/{challenge_token}",
            "question_id": question.id,
            "problem_title": question.title,
            "language": question.language,
            "difficulty": question.difficulty,
            "time_limit_seconds": question.time_limit_seconds,
            "memory_limit_mb": question.memory_limit_mb,
            "time_window_seconds": int(time_window_seconds),
            "sample_tests_count": len(sample_tests),
            "hidden_tests_count": len(hidden_tests),
            "source": question.source,
            "spoken_prompt": (
                f"Your final question is a coding challenge: {question.title}. "
                f"I have opened the coding workspace on your screen. "
                f"You have {int(time_window_seconds // 60)} minutes to write your solution, "
                f"run the sample tests, and click Submit."
            ),
        }
    finally:
        db.close()


@mcp.tool()
def get_submission_result(challenge_token: str) -> Dict[str, Any]:
    """
    Returns the authoritative graded result for a coding session, including
    submitted code, sample/hidden pass counts, runtime, and proctoring events.
    """
    db = SessionLocal()
    try:
        sess = db.query(CodingSession).filter(CodingSession.challenge_token == challenge_token).first()
        if not sess:
            return {"status": "not_found", "error": f"Unknown challenge_token: {challenge_token}"}

        q = sess.question
        return {
            "status": sess.status,
            "challenge_token": sess.challenge_token,
            "vani_session_id": sess.vani_session_id,
            "question_id": sess.question_id,
            "problem_title": q.title if q else None,
            "submitted_code": sess.submitted_code,
            "sample_passed": sess.sample_passed,
            "hidden_passed": sess.hidden_passed,
            "total_tests": sess.total_tests,
            "runtime_ms": sess.runtime_ms,
            "evaluation": json.loads(sess.evaluation_json) if sess.evaluation_json else None,
            "proctoring_events": json.loads(sess.proctoring_events_json or "[]"),
            "submitted_at": sess.submitted_at.isoformat() if sess.submitted_at else None,
        }
    finally:
        db.close()


@mcp.tool()
def list_coding_questions(
    skill: Optional[str] = None,
    difficulty: Optional[str] = None,
) -> List[Dict[str, Any]]:
    """Lists stored coding questions (metadata and sample tests only; hidden tests omitted)."""
    db = SessionLocal()
    try:
        q = db.query(CodingQuestion)
        if skill:
            q = q.filter(CodingQuestion.skill.ilike(f"%{skill}%"))
        if difficulty:
            q = q.filter(CodingQuestion.difficulty.ilike(difficulty))
        rows = q.all()
        return [
            {
                "id": row.id,
                "title": row.title,
                "skill": row.skill,
                "sub_skill": row.sub_skill,
                "difficulty": row.difficulty,
                "language": row.language,
                "time_limit_seconds": row.time_limit_seconds,
                "memory_limit_mb": row.memory_limit_mb,
                "source": row.source,
                "sample_tests_count": len(json.loads(row.sample_tests_json or "[]")),
                "hidden_tests_count": len(json.loads(row.hidden_tests_json or "[]")),
            }
            for row in rows
        ]
    finally:
        db.close()


@mcp.tool()
def expire_coding_session(challenge_token: str) -> Dict[str, Any]:
    """Marks an active coding session as EXPIRED so no further submissions are accepted."""
    db = SessionLocal()
    try:
        sess = db.query(CodingSession).filter(CodingSession.challenge_token == challenge_token).first()
        if not sess:
            return {"status": "not_found"}
        if sess.status == "ACTIVE":
            sess.status = "EXPIRED"
            db.commit()
        return {"status": sess.status, "challenge_token": challenge_token}
    finally:
        db.close()
