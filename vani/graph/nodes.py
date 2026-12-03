"""
Thin LangGraph Orchestration Nodes for VANI 2.0.

Rules enforced:
- No prompt construction, few-shot retrieval, or direct question-generation LLM calls.
- No direct ORM operations or SessionState mutations (all mutations via SessionService).
- No direct `await another_node(state)` calls (all transitions via compiled LangGraph edges).
"""

import ast
import asyncio
import logging
from typing import Any, Dict, List, Optional

from config.settings import settings
from vani.graph.state import InterviewState
from vani.guardrails.engine import (
    MSG_OFF_TOPIC_REDIRECT,
    MSG_OFF_TOPIC_TERMINATE,
    MSG_OFF_TOPIC_WARN,
    MSG_POLITE_TERMINATE,
    guardrails,
)
from vani.llm.model import model_service
from vani.llm.turn_evaluator import turn_evaluator
from vani.question_generation.schemas import QuestionGenerationRequest
from vani.question_generation.service import question_generation_service
from vani.session.exceptions import SessionValidationError
from vani.session.schemas import SessionSnapshot
from vani.session.service import session_service

logger = logging.getLogger("vani.graph.nodes")

PAUSE_PHRASES = (
    "pause", "pause interview", "pause the interview",
    "take a break", "hold on", "wait a second", "wait a moment",
)
RESUME_PHRASES = (
    "resume", "resume interview", "resume the interview",
    "continue", "i am back", "i'm back", "ready to continue", "let's continue",
)
VOLUNTARY_TERMINATION_PHRASES = (
    "stop the interview", "stop interview", "end this session",
    "end the session", "don't want to continue", "dont want to continue",
    "terminate the interview", "terminate interview", "quit the interview",
    "quit interview", "please end this session", "i don't want to continue",
    "i dont want to continue",
)
PHASE1_REFUSAL_PHRASES = (
    "don't want to continue", "dont want to continue",
    "i don't want to continue", "i dont want to continue",
)


def _matches_any(lowered_text: str, phrases: tuple[str, ...]) -> bool:
    return any(p in lowered_text for p in phrases)


def _snap_from_state(state: InterviewState) -> SessionSnapshot:
    raw = state.get("snapshot")
    if raw:
        return SessionSnapshot(**raw)
    return session_service.get_session_snapshot(state["session_id"])


def _snapshot_update(snap: SessionSnapshot) -> Dict[str, Any]:
    active_q = snap.active_question
    return {
        "state_version": snap.version,
        "snapshot": snap.model_dump(),
        "selected_skill": snap.selected_skill,
        "selected_sub_skill": snap.selected_sub_skill,
        "current_question_id": snap.current_question_id,
        "current_question_text": active_q.question_text if active_q else None,
        "current_question_topic": active_q.topic if active_q else None,
        "current_expected_concepts": (active_q.server_metadata.get("expected_concepts", []) if active_q else []),
        "primary_question_count": snap.primary_question_count,
        "max_primary_questions": snap.max_primary_questions,
        "follow_up_count_for_current_question": snap.follow_up_count_for_current_question,
        "max_follow_ups_per_question": snap.max_follow_ups_per_question,
        "question_visit_mode": snap.question_visit_mode,
        "current_state": snap.current_stage,
        "is_paused": snap.is_paused,
        "is_completed": snap.is_completed,
    }


def _policy_decision_for_off_topic(new_off_topic_count: int) -> tuple[str, str, bool]:
    if new_off_topic_count == 1:
        return "REDIRECT", MSG_OFF_TOPIC_REDIRECT, False
    if new_off_topic_count == 2:
        return "WARN", MSG_OFF_TOPIC_WARN, False
    return "TERMINATE", MSG_OFF_TOPIC_TERMINATE, True


# ---------------------------------------------------------------------------
# Stage 1: Greeting, Readiness, Onboarding, Preparation Wait
# ---------------------------------------------------------------------------

async def greeting_node(state: InterviewState) -> Dict[str, Any]:
    snap = _snap_from_state(state)
    skill = snap.selected_skill or "Python"
    skill_label = f"{skill} ({snap.selected_sub_skill})" if snap.selected_sub_skill else skill
    response = f"Hello! Welcome to your {skill_label} interview. I'm Vani, your AI interviewer. How are you doing today?"

    updated = await asyncio.to_thread(
        session_service.update_stage_state,
        snap.session_id,
        expected_version=snap.version,
        current_stage="AWAITING_CANDIDATE",
        last_agent_utterance=response,
        turn_id=state.get("turn_id"),
        correlation_id=state.get("correlation_id"),
    )
    return {
        **_snapshot_update(updated),
        "agent_response": response,
    }


async def readiness_node(state: InterviewState) -> Dict[str, Any]:
    snap = _snap_from_state(state)
    utterance = (state.get("candidate_utterance") or "").strip()
    skill = snap.selected_skill or "Python"

    if snap.is_terminal:
        return {
            "stage_1_route": "termination",
            "termination_reason": snap.termination_reason or "SESSION_TERMINATED",
            "agent_response": snap.last_agent_utterance or MSG_POLITE_TERMINATE,
        }

    is_safe, injection_msg = guardrails.check_prompt_injection(utterance)
    if not is_safe:
        return {"stage_1_route": "end", "agent_response": injection_msg}

    lowered = utterance.lower()
    if _matches_any(lowered, ("please pause", "pause interview", "pause")):
        return {"stage_1_route": "pause"}
    if _matches_any(lowered, ("please resume", "resume interview", "resume")):
        return {"stage_1_route": "resume"}

    skill_switch_triggers = (
        "change skill", "switch skill", "switch language", "change language",
        "different skill", "different language", "switch to", "questions in",
    )
    if _matches_any(lowered, skill_switch_triggers):
        response = f"Your interview skill is locked to {skill} for this session. Are you ready to begin?"
        updated = await asyncio.to_thread(
            session_service.update_stage_state,
            snap.session_id,
            expected_version=snap.version,
            current_stage="AWAITING_CANDIDATE",
            last_agent_utterance=response,
            turn_id=state.get("turn_id"),
        )
        return {**_snapshot_update(updated), "stage_1_route": "end", "agent_response": response}

    if _matches_any(lowered, PHASE1_REFUSAL_PHRASES):
        return {
            "stage_1_route": "termination",
            "termination_reason": "CANDIDATE_REFUSAL",
            "agent_response": MSG_POLITE_TERMINATE,
        }

    if _matches_any(lowered, VOLUNTARY_TERMINATION_PHRASES):
        return {
            "stage_1_route": "voluntary_termination",
            "termination_reason": "TERMINATED_BY_CANDIDATE",
        }

    res = await model_service.classify_phase1_intent(
        candidate_utterance=utterance,
        current_node=snap.current_stage,
        last_agent_utterance=snap.last_agent_utterance,
        readiness_status=snap.readiness_status,
        clarification_count=snap.clarification_count,
    )
    intent = res.get("intent", "UNCLEAR")

    if intent == "OFF_TOPIC":
        updated = await asyncio.to_thread(
            session_service.record_off_topic_violation,
            snap.session_id,
            snap.version,
            turn_id=state.get("turn_id"),
        )
        action, msg, should_term = _policy_decision_for_off_topic(updated.off_topic_count)
        if should_term:
            return {
                **_snapshot_update(updated),
                "stage_1_route": "termination",
                "termination_reason": "REPEATED_OFF_TOPIC_INTERACTIONS",
                "agent_response": msg,
            }
        return {**_snapshot_update(updated), "stage_1_route": "end", "agent_response": msg}

    if intent == "SOCIAL_RESPONSE":
        response = (
            f"Glad to hear that! Today's interview consists of three technical questions on {skill} fundamentals. "
            "Whenever you are ready, let me know and we can begin."
        )
        updated = await asyncio.to_thread(
            session_service.update_stage_state,
            snap.session_id,
            expected_version=snap.version,
            current_stage="AWAITING_CANDIDATE",
            last_agent_utterance=response,
            turn_id=state.get("turn_id"),
        )
        return {**_snapshot_update(updated), "stage_1_route": "end", "agent_response": response}

    if intent in ("NERVOUSNESS", "REQUEST_TIME"):
        if snap.wait_started_at is None:
            return {"stage_1_route": "preparation_wait", "wait_reason": intent, "current_intent": intent}
        if snap.current_stage != "READINESS_CONFIRMATION" and snap.clarification_count < 1:
            response = "I've already given you a moment to get comfortable. Are you ready to proceed with your interview now?"
            updated = await asyncio.to_thread(
                session_service.update_stage_state,
                snap.session_id,
                expected_version=snap.version,
                current_stage="READINESS_CONFIRMATION",
                clarification_count=snap.clarification_count + 1,
                last_agent_utterance=response,
                turn_id=state.get("turn_id"),
            )
            return {**_snapshot_update(updated), "stage_1_route": "end", "agent_response": response}
        return {
            "stage_1_route": "termination",
            "termination_reason": "CONFIRMATION_TIMEOUT",
            "agent_response": MSG_POLITE_TERMINATE,
        }

    if intent in ("VANI_QUESTION", "PROCESS_QUESTION", "CLARIFICATION"):
        if snap.clarification_count < 2:
            return {"stage_1_route": "onboarding", "current_intent": intent}
        response = f"We're ready to start your {skill} interview. Would you like to begin now?"
        updated = await asyncio.to_thread(
            session_service.update_stage_state,
            snap.session_id,
            expected_version=snap.version,
            current_stage="READINESS_CONFIRMATION",
            last_agent_utterance=response,
            turn_id=state.get("turn_id"),
        )
        return {**_snapshot_update(updated), "stage_1_route": "end", "agent_response": response}

    if intent in ("READY", "READY_CONFIRMATION"):
        updated = await asyncio.to_thread(
            session_service.update_stage_state,
            snap.session_id,
            expected_version=snap.version,
            current_stage="ASKING_QUESTION",
            readiness_status="READY",
            turn_id=state.get("turn_id"),
        )
        return {**_snapshot_update(updated), "stage_1_route": "question_request"}

    if intent in ("NOT_READY", "NOT_READY_CONFIRMATION"):
        return {
            "stage_1_route": "termination",
            "termination_reason": "CANDIDATE_REFUSAL",
            "agent_response": MSG_POLITE_TERMINATE,
        }

    if intent == "UNCLEAR":
        if snap.clarification_count < 1:
            response = "Just to confirm, would you like to proceed with your interview now?"
            updated = await asyncio.to_thread(
                session_service.update_stage_state,
                snap.session_id,
                expected_version=snap.version,
                current_stage="AWAITING_CANDIDATE",
                clarification_count=snap.clarification_count + 1,
                last_agent_utterance=response,
                turn_id=state.get("turn_id"),
            )
            return {**_snapshot_update(updated), "stage_1_route": "end", "agent_response": response}
        return {
            "stage_1_route": "termination",
            "termination_reason": "CONFIRMATION_TIMEOUT",
            "agent_response": MSG_POLITE_TERMINATE,
        }

    response = "I didn't quite catch that. Whenever you are ready to begin, please let me know!"
    return {"stage_1_route": "end", "agent_response": response}


async def onboarding_node(state: InterviewState) -> Dict[str, Any]:
    snap = _snap_from_state(state)
    skill = snap.selected_skill or "Python"
    intent = state.get("current_intent") or "PROCESS_QUESTION"

    if intent == "VANI_QUESTION":
        response = (
            f"I am Vani, an AI technical interviewer built to conduct conversational technical interviews. "
            f"Today we will cover {skill} fundamentals. Are you ready to begin?"
        )
    elif intent == "PROCESS_QUESTION":
        response = (
            "The interview consists of three primary technical questions with brief follow-ups. "
            "You can answer naturally by voice, ask me to repeat a question, or pause whenever you need. "
            "Whenever you are ready, let me know and we will get started!"
        )
    else:
        response = (
            f"This interview evaluates your understanding of {skill} fundamentals through three core questions. "
            "You can answer naturally by voice, ask to repeat questions, or pause at any point. "
            "Whenever you are ready, please say 'ready' to start!"
        )

    updated = await asyncio.to_thread(
        session_service.update_stage_state,
        snap.session_id,
        expected_version=snap.version,
        current_stage="AWAITING_CANDIDATE",
        clarification_count=snap.clarification_count + 1,
        last_agent_utterance=response,
        turn_id=state.get("turn_id"),
    )
    return {**_snapshot_update(updated), "agent_response": response}


async def preparation_wait_node(state: InterviewState) -> Dict[str, Any]:
    import time
    snap = _snap_from_state(state)
    reason = state.get("wait_reason") or "REQUEST_TIME"
    response = (
        "That's completely fine. Take your time. I'll give you a few moments to get comfortable."
        if reason == "NERVOUSNESS"
        else "Of course. Take a moment. I'll wait for you."
    )
    updated = await asyncio.to_thread(
        session_service.update_stage_state,
        snap.session_id,
        expected_version=snap.version,
        current_stage="PREPARATION_WAIT",
        readiness_status="PENDING",
        wait_reason=reason,
        wait_started_at=time.time(),
        last_agent_utterance=response,
        turn_id=state.get("turn_id"),
    )
    return {**_snapshot_update(updated), "agent_response": response}


# ---------------------------------------------------------------------------
# Stage 2: Question Request -> Question Assignment -> Question Delivery
# ---------------------------------------------------------------------------

async def question_request_node(state: InterviewState) -> Dict[str, Any]:
    """Requests a new PRIMARY or CODING question from QuestionGenerationService."""
    snap = _snap_from_state(state)
    if snap.primary_question_count >= snap.max_primary_questions:
        return {"next_action": "route_after_q3"}

    next_order = snap.primary_question_count
    is_coding_slot = (snap.primary_question_count + 1) >= snap.max_primary_questions
    q_type = "CODING" if is_coding_slot else "PRIMARY"
    req_id = f"qgen_{snap.session_id}_slot{next_order + 1}"

    req = QuestionGenerationRequest(
        request_id=req_id,
        session_id=snap.session_id,
        question_type=q_type,  # type: ignore[arg-type]
        skill_id=snap.selected_skill or "Python",
        subskill_id=snap.selected_sub_skill,
        question_order=next_order,
        previously_presented_question_ids=snap.presented_question_ids,
        previously_presented_texts=[snap.active_question.question_text] if snap.active_question else [],
        previously_used_flavors=snap.used_flavors,
        concepts_explored=snap.concepts_mentioned,
        remaining_primary_allowance=snap.max_primary_questions - snap.primary_question_count,
    )
    gen_resp = await question_generation_service.generate_question(
        req,
        turn_id=state.get("turn_id"),
    )
    return {
        "generation_request_id": req_id,
        "current_service_result": gen_resp.model_dump(),
        "next_action": "question_assignment",
    }


async def question_assignment_node(state: InterviewState) -> Dict[str, Any]:
    """Commits the generated question assignment through SessionService before delivery."""
    snap = _snap_from_state(state)
    gen_res = state.get("current_service_result") or {}
    req_id = str(gen_res.get("request_id") or state.get("generation_request_id") or "")

    updated = await session_service.aassign_question(
        snap.session_id,
        {
            "question_id": gen_res["question_id"],
            "question_type": gen_res.get("question_type", "PRIMARY"),
            "flavor": gen_res.get("flavor", "conceptual"),
            "question_text": gen_res.get("question_text", ""),
            "candidate_payload": gen_res.get("candidate_payload", {}),
            "server_metadata": gen_res.get("server_metadata", {}),
            "topic": gen_res.get("topic", ""),
            "difficulty": gen_res.get("difficulty", "Intermediate"),
            "visit_mode": "INITIAL",
        },
        expected_version=snap.version,
        idempotency_key=req_id,
        turn_id=state.get("turn_id"),
        correlation_id=state.get("correlation_id"),
    )
    return {
        **_snapshot_update(updated),
        "next_action": "question_delivery",
    }


async def question_delivery_node(state: InterviewState) -> Dict[str, Any]:
    """Delivers the already-assigned question (supports delivery retries without regenerating)."""
    snap = _snap_from_state(state)
    active_q = snap.active_question
    if not active_q:
        return {"next_action": "conclusion"}

    q_num = snap.primary_question_count
    num_words = ["one", "two", "three"]
    word_num = num_words[q_num - 1] if 1 <= q_num <= 3 else str(q_num)
    ack_prefix = (state.get("ack_text") or "").strip()

    if snap.question_visit_mode == "REVISIT":
        topic_phrase = f"the question about {active_q.topic or 'our previous topic'}"
        response = f"Let's return to {topic_phrase}. {active_q.question_text}"
    elif active_q.question_type == "CODING" or active_q.flavor == "practical_coding":
        cp = active_q.candidate_payload.get("coding_payload") or active_q.candidate_payload.get("question_content") or {}
        title = cp.get("problem_title", "your coding task")
        q_str = (
            f"Question {word_num} is a coding challenge. "
            f"I have opened the secure code editor on your screen for {title}. "
            "Write your solution, run your tests, and click Submit when ready."
        )
        response = f"{ack_prefix} {q_str}".strip() if ack_prefix else q_str
    else:
        if q_num == 1:
            skill = snap.selected_skill or "Python"
            base = (
                f"Today's interview consists of three foundational {skill} questions with follow-ups. "
                f"Question one: {active_q.question_text}"
            )
            response = f"{ack_prefix} {base}".strip() if ack_prefix else base
        else:
            q_str = f"Question {word_num}: {active_q.question_text}"
            response = f"{ack_prefix} {q_str}".strip() if ack_prefix else q_str

    updated = await session_service.arecord_question_delivery(
        snap.session_id,
        active_q.question_id,
        "DELIVERED",
        expected_version=snap.version,
        spoken_text=response,
        turn_id=state.get("turn_id"),
        correlation_id=state.get("correlation_id"),
    )
    return {
        **_snapshot_update(updated),
        "question_payload": active_q.candidate_payload,
        "agent_response": response,
        "next_action": "end",
    }


# ---------------------------------------------------------------------------
# Stage 2: Answer Processing -> Answer Commitment -> Follow-up / Progression
# ---------------------------------------------------------------------------

async def answer_processing_node(state: InterviewState) -> Dict[str, Any]:
    """Validates turn, enforces guardrails/fast-paths, and interprets candidate answer."""
    snap = _snap_from_state(state)
    utterance = (state.get("candidate_utterance") or "").strip()
    is_correction = bool(state.get("is_correction", False))

    is_safe, inj_msg = guardrails.check_prompt_injection(utterance)
    if not is_safe:
        return {"stage_2_route": "end", "agent_response": inj_msg}

    # Fast-path for Coding Platform submissions
    if utterance.startswith("[Coding Submission]"):
        return {
            "stage_2_route": "answer_commitment",
            "current_service_result": {
                "answer_text": utterance,
                "answer_type": "CODING",
                "concepts_identified": ["Coding Solution Submitted"],
                "missing_concepts": [],
                "after_commit_route": "route_after_q3"
                if snap.primary_question_count >= snap.max_primary_questions
                else "question_request",
                "ack_text": "Thank you for submitting your coding solution. Let's continue.",
            },
        }

    # Fast-path for Structured non-voice submissions (MCQ/MSQ/Output Prediction)
    if utterance.startswith("[Structured Submission]"):
        next_route = (
            "route_after_q3"
            if (snap.question_visit_mode == "REVISIT" or snap.primary_question_count >= snap.max_primary_questions)
            else "question_request"
        )
        return {
            "stage_2_route": next_route,
            "ack_text": "Thank you for your submission.",
        }

    lowered = utterance.lower()

    hint_phrases = ("give me a hint", "can i get a hint", "hint please", "can you give a hint", "need a hint", "any hints")
    example_phrases = (
        "give me an example", "give an example", "can you give an example",
        "example please", "clarify with an example", "another example",
    )
    if _matches_any(lowered, hint_phrases) or _matches_any(lowered, example_phrases):
        return {
            "stage_2_route": "end",
            "agent_response": "I can't provide hints or examples during the assessment, but I can clarify the question if needed, or you can choose to skip it.",
        }

    if _matches_any(lowered, PAUSE_PHRASES):
        return {"stage_2_route": "pause"}
    if _matches_any(lowered, RESUME_PHRASES):
        return {"stage_2_route": "resume"}

    if snap.is_paused:
        return {
            "stage_2_route": "end",
            "agent_response": "The interview is paused. Please say 'resume' when you are ready to continue.",
            "current_state": "PAUSED",
        }

    if any(w in lowered for w in ["repeat", "say that again", "pardon", "rephrase", "what was the question"]):
        return {"stage_2_route": "repeat"}

    if any(w in lowered for w in ["how many questions", "how many more", "how many left", "questions remain", "questions left"]):
        return {"stage_2_route": "remaining_questions"}

    direct_skip_phrases = (
        "i would like to skip this question please",
        "skip this question please",
        "i want to skip this question please",
        "skip this question directly",
    )
    if _matches_any(lowered, direct_skip_phrases):
        updated = await asyncio.to_thread(
            session_service.record_skip_or_revisit,
            snap.session_id,
            snap.current_question_id or "",
            "SKIP_ENTIRELY",
            snap.version,
            turn_id=state.get("turn_id"),
        )
        nxt = "route_after_q3" if updated.primary_question_count >= updated.max_primary_questions else "question_request"
        return {
            **_snapshot_update(updated),
            "stage_2_route": nxt,
            "ack_text": "Understood on skipping.",
            "skip_preference": "SKIP_ENTIRELY",
        }

    skip_phrases = (
        "skip", "skip question", "skip this question", "pass on this",
        "next question please", "next question", "don't want to answer",
        "move to the next question", "move on to the next question",
        "move to next question", "let's move to the next question",
        "i don't know can we skip", "can we skip", "come back to this later",
        "i want to come back to this later", "come back later",
    )
    if _matches_any(lowered, skip_phrases):
        return {"stage_2_route": "skip"}

    if any(w in lowered for w in ["can you clarify", "clarify please", "what do you mean", "rephrase the question", "clarify the question"]):
        return {"stage_2_route": "example_clarification"}

    if not is_correction and any(w in lowered for w in ["let me correct", "correction:", "sorry correction", "what i meant was", "actually wait"]):
        return {"stage_2_route": "correction"}

    off_topic_triggers = (
        "tell me a joke", "play some music", "sing a song", "write a poem",
        "what is the weather", "who is the president", "sing me a song",
        "tell a joke", "play music", "write poem",
    )
    if _matches_any(lowered, off_topic_triggers):
        updated = await asyncio.to_thread(
            session_service.record_off_topic_violation,
            snap.session_id,
            snap.version,
            turn_id=state.get("turn_id"),
        )
        _, msg, should_term = _policy_decision_for_off_topic(updated.off_topic_count)
        if should_term:
            return {
                **_snapshot_update(updated),
                "stage_2_route": "termination",
                "termination_reason": "REPEATED_OFF_TOPIC_INTERACTIONS",
                "agent_response": msg,
            }
        return {**_snapshot_update(updated), "stage_2_route": "end", "agent_response": msg}

    if _matches_any(lowered, VOLUNTARY_TERMINATION_PHRASES):
        return {"stage_2_route": "voluntary_termination"}

    conclusion_phrases = (
        "end interview", "conclude interview", "conclude", "finish interview",
        "finish this interview", "finish this call", "finish call",
        "end the interview", "wrap up", "that's all", "thats all",
    )
    if _matches_any(lowered, conclusion_phrases):
        return {"stage_2_route": "conclusion"}

    skill_switch_triggers = (
        "change skill", "switch skill", "switch language", "change language",
        "change the programming language", "change programming language",
        "different skill", "different language", "switch to", "kavali", "questions in",
    )
    if _matches_any(lowered, skill_switch_triggers):
        return {"stage_2_route": "skill_switch"}

    # Coding-mode live debug assistance (when active question is CODING)
    active_q = snap.active_question
    if active_q and (active_q.question_type == "CODING" or active_q.flavor == "practical_coding") and not is_correction:
        cp = active_q.candidate_payload.get("coding_payload") or active_q.candidate_payload.get("question_content") or {}
        latest_code = cp.get("latest_code", "")
        latest_lang = cp.get("latest_language", cp.get("language", "python"))
        latest_run = cp.get("latest_run_result") or {}
        run_err = latest_run.get("error") or ""
        if not run_err and latest_code.strip() and latest_lang == "python":
            try:
                ast.parse(latest_code)
            except SyntaxError as syn_err:
                run_err = f"SyntaxError at line {syn_err.lineno}: {syn_err.msg}"
        reply_text = await turn_evaluator.debug_coding_assistance(
            problem_title=cp.get("problem_title", active_q.question_text),
            sample_tests=cp.get("sample_tests", []),
            latest_lang=latest_lang,
            run_err=run_err,
            latest_code=latest_code,
            utterance=utterance,
        )
        return {"stage_2_route": "end", "agent_response": reply_text}

    # Unified Turn Evaluation via TurnEvaluatorService
    expected_concepts = (active_q.server_metadata.get("expected_concepts", []) if active_q else [])
    decision = await turn_evaluator.evaluate_voice_turn(
        skill=snap.selected_skill or "Python",
        topic=active_q.topic if active_q else "Technical Fundamentals",
        current_question=active_q.question_text if active_q else "",
        expected_concepts=expected_concepts,
        candidate_utterance=utterance,
        primary_question_count=snap.primary_question_count,
        max_primary_questions=snap.max_primary_questions,
        follow_up_count=snap.follow_up_count_for_current_question,
        max_follow_ups=snap.max_follow_ups_per_question,
        concepts_explored=snap.concepts_mentioned,
    )

    intent = decision["detected_intent"]
    if intent == "OFF_TOPIC":
        updated = await asyncio.to_thread(
            session_service.record_off_topic_violation,
            snap.session_id,
            snap.version,
            turn_id=state.get("turn_id"),
        )
        _, msg, should_term = _policy_decision_for_off_topic(updated.off_topic_count)
        if should_term:
            return {
                **_snapshot_update(updated),
                "stage_2_route": "termination",
                "termination_reason": "REPEATED_OFF_TOPIC_INTERACTIONS",
                "agent_response": msg,
            }
        return {**_snapshot_update(updated), "stage_2_route": "end", "agent_response": msg}

    if intent == "END_INTERVIEW":
        return {"stage_2_route": "voluntary_termination"}

    can_fu = (
        snap.question_visit_mode != "REVISIT"
        and snap.follow_up_count_for_current_question < snap.max_follow_ups_per_question
        and snap.primary_question_count < snap.max_primary_questions  # Q3 receives no follow-up
    )

    if snap.question_visit_mode == "REVISIT":
        after_commit = "route_after_q3"
    elif can_fu and (intent in ("SHORT_ANSWER", "INCOMPLETE_ANSWER") or decision["needs_follow_up"] or len(decision["missing_concepts"]) > 0):
        after_commit = "follow_up_request"
    elif snap.primary_question_count >= snap.max_primary_questions:
        after_commit = "route_after_q3"
    else:
        after_commit = "question_request"

    return {
        "stage_2_route": "answer_commitment",
        "current_service_result": {
            "answer_text": utterance,
            "answer_type": "VOICE",
            "concepts_identified": decision["concepts_identified"],
            "missing_concepts": decision["missing_concepts"],
            "acknowledgment": decision["acknowledgment"],
            "follow_up_type": "elaboration" if intent in ("SHORT_ANSWER", "INCOMPLETE_ANSWER") else "cross_question",
            "after_commit_route": after_commit,
            "ack_text": decision["acknowledgment"],
        },
    }


async def answer_commitment_node(state: InterviewState) -> Dict[str, Any]:
    """Durably commits evaluated candidate answer via SessionService before progression."""
    snap = _snap_from_state(state)
    res = state.get("current_service_result") or {}
    q_id = snap.current_question_id or (snap.active_question.question_id if snap.active_question else "unknown")
    turn_id = state.get("turn_id") or "turn"
    idem_key = f"ans_{snap.session_id}_{turn_id}_{q_id}"

    updated = await session_service.acommit_candidate_answer(
        snap.session_id,
        q_id,
        {
            "answer_text": res.get("answer_text", ""),
            "answer_type": res.get("answer_type", "VOICE"),
            "concepts_identified": res.get("concepts_identified", []),
            "missing_concepts": res.get("missing_concepts", []),
        },
        expected_version=snap.version,
        idempotency_key=idem_key,
        turn_id=turn_id,
        correlation_id=state.get("correlation_id"),
    )
    after_route = res.get("after_commit_route") or (
        "route_after_q3" if updated.primary_question_count >= updated.max_primary_questions else "question_request"
    )
    return {
        **_snapshot_update(updated),
        "ack_text": res.get("ack_text"),
        "stage_2_route": after_route,
    }


async def follow_up_request_node(state: InterviewState) -> Dict[str, Any]:
    """Requests adaptive FOLLOW_UP from QuestionGenerationService and commits via SessionService."""
    snap = _snap_from_state(state)
    active_q = snap.active_question
    res = state.get("current_service_result") or {}
    q_id = snap.current_question_id or (active_q.question_id if active_q else "unknown")
    req_id = f"fu_{snap.session_id}_{q_id}_{snap.follow_up_count_for_current_question + 1}"

    gen_req = QuestionGenerationRequest(
        request_id=req_id,
        session_id=snap.session_id,
        question_type="FOLLOW_UP",
        skill_id=snap.selected_skill or "Python",
        subskill_id=snap.selected_sub_skill,
        topic=active_q.topic if active_q else "",
        parent_question_id=q_id,
        parent_question_text=active_q.question_text if active_q else "",
        candidate_answer=res.get("answer_text", ""),
        concepts_identified=res.get("concepts_identified", []),
        missing_concepts=res.get("missing_concepts", []),
        concepts_explored=snap.concepts_mentioned,
        remaining_follow_up_allowance=snap.max_follow_ups_per_question - snap.follow_up_count_for_current_question,
        follow_up_type=res.get("follow_up_type", "follow_up"),
    )
    fu_resp = await question_generation_service.generate_question(gen_req, turn_id=state.get("turn_id"))
    spoken = fu_resp.candidate_payload.get("full_spoken_utterance") or fu_resp.question_text

    updated = await asyncio.to_thread(
        session_service.record_follow_up,
        snap.session_id,
        q_id,
        {"question_text": fu_resp.question_text, "full_spoken_utterance": spoken},
        snap.version,
        turn_id=state.get("turn_id"),
        correlation_id=state.get("correlation_id"),
    )
    return {
        **_snapshot_update(updated),
        "current_question_text": fu_resp.question_text,
        "agent_response": spoken,
    }


# ---------------------------------------------------------------------------
# Stage 2: Helper & Skip/Revisit Nodes
# ---------------------------------------------------------------------------

async def repeat_node(state: InterviewState) -> Dict[str, Any]:
    snap = _snap_from_state(state)
    active_q = snap.active_question.question_text if snap.active_question else "Could you explain your technical experience?"
    return {"agent_response": f"Certainly, let me repeat the question: {active_q}", "current_state": "LISTENING"}


async def remaining_questions_node(state: InterviewState) -> Dict[str, Any]:
    snap = _snap_from_state(state)
    completed = snap.primary_question_count
    remaining = max(0, snap.max_primary_questions - completed)
    active_q = snap.active_question.question_text if snap.active_question else "our current topic"
    revisit_note = ""
    if snap.revisit_queue:
        cnt = len(snap.revisit_queue)
        revisit_note = f" You also have {cnt} previously skipped question{'s' if cnt > 1 else ''} scheduled for revisit afterward."
    response = (
        f"We have covered {completed} of {snap.max_primary_questions} primary questions, "
        f"leaving {remaining} primary questions remaining.{revisit_note} Follow-ups are asked conditionally based on your answers. "
        f"Whenever you are ready, please proceed with our current question: {active_q}"
    )
    return {"agent_response": response, "current_state": "LISTENING"}


async def example_clarification_node(state: InterviewState) -> Dict[str, Any]:
    snap = _snap_from_state(state)
    active_q = snap.active_question
    if not active_q:
        return {"agent_response": "Please go ahead with your answer.", "current_state": "LISTENING"}
    try:
        updated = await asyncio.to_thread(
            session_service.increment_question_clarification,
            snap.session_id,
            active_q.question_id,
            snap.version,
            turn_id=state.get("turn_id"),
        )
    except SessionValidationError:
        return {
            "agent_response": "I have already clarified this question. Please give it your best try, or let me know if you would like to skip it.",
            "current_state": "LISTENING",
        }
    cleaned = await turn_evaluator.rephrase_question(
        question_text=active_q.question_text,
        topic=active_q.topic or snap.selected_skill,
    )
    return {**_snapshot_update(updated), "agent_response": f"To clarify: {cleaned}", "current_state": "LISTENING"}


async def correction_node(state: InterviewState) -> Dict[str, Any]:
    """Routes via compiled graph edge to answer_processing with is_correction=True."""
    return {"is_correction": True, "stage_2_route": "answer_processing"}


async def pause_node(state: InterviewState) -> Dict[str, Any]:
    snap = _snap_from_state(state)
    updated = await asyncio.to_thread(
        session_service.pause_session,
        snap.session_id,
        snap.version,
        turn_id=state.get("turn_id"),
    )
    return {
        **_snapshot_update(updated),
        "agent_response": "The interview is now paused. Take your time, and just say 'resume' or 'I am back' when you are ready to continue.",
    }


async def resume_node(state: InterviewState) -> Dict[str, Any]:
    snap = _snap_from_state(state)
    updated = await asyncio.to_thread(
        session_service.resume_session,
        snap.session_id,
        snap.version,
        turn_id=state.get("turn_id"),
    )
    active_q = updated.active_question.question_text if updated.active_question else ""
    return {
        **_snapshot_update(updated),
        "agent_response": f"Welcome back. Resuming our interview. Our current question was: {active_q}",
    }


async def skill_switch_node(state: InterviewState) -> Dict[str, Any]:
    snap = _snap_from_state(state)
    locked = snap.selected_skill or "Python"
    active_q = snap.active_question.question_text if snap.active_question else "our current question"
    return {
        "agent_response": f"Your interview skill is locked to {locked} for this session and cannot be changed. Let's continue with our question: {active_q}",
        "current_state": "LISTENING",
    }


async def recovery_node(state: InterviewState) -> Dict[str, Any]:
    return {
        "agent_response": "I did not quite catch that. Could you please repeat or elaborate on your answer?",
        "current_state": "LISTENING",
    }


async def ask_skip_confirmation_node(state: InterviewState) -> Dict[str, Any]:
    snap = _snap_from_state(state)
    if snap.question_visit_mode == "REVISIT":
        return {
            "stage_2_route": "route_after_q3",
            "ack_text": "This question has already used its revisit opportunity. We will move forward.",
        }
    updated = await asyncio.to_thread(
        session_service.update_stage_state,
        snap.session_id,
        expected_version=snap.version,
        current_stage="SKIP_CONFIRMATION",
        last_agent_utterance="That's fine. Would you like to skip this question permanently or revisit it after the remaining questions?",
        turn_id=state.get("turn_id"),
    )
    return {
        **_snapshot_update(updated),
        "stage_2_route": "end",
        "skip_preference": "PENDING",
        "clarification_retry_count": 0,
        "agent_response": updated.last_agent_utterance,
    }


async def ask_clarification_node(state: InterviewState) -> Dict[str, Any]:
    snap = _snap_from_state(state)
    retry = int(state.get("clarification_retry_count", 0)) + 1
    response = "Could you please clarify whether you want to skip this question permanently or revisit it after the remaining questions?"
    updated = await asyncio.to_thread(
        session_service.update_stage_state,
        snap.session_id,
        expected_version=snap.version,
        current_stage="SKIP_CONFIRMATION",
        last_agent_utterance=response,
        turn_id=state.get("turn_id"),
    )
    return {
        **_snapshot_update(updated),
        "clarification_retry_count": retry,
        "agent_response": response,
    }


async def classify_skip_preference_node(state: InterviewState) -> Dict[str, Any]:
    snap = _snap_from_state(state)
    utterance = (state.get("candidate_utterance") or "").strip()
    lowered = utterance.lower()

    if _matches_any(lowered, PAUSE_PHRASES):
        return {"stage_2_route": "pause"}
    if _matches_any(lowered, VOLUNTARY_TERMINATION_PHRASES):
        return {"stage_2_route": "voluntary_termination"}

    if any(w in lowered for w in ["entirely", "completely", "skip it", "drop", "permanent", "never", "don't ask"]):
        pref = "SKIP_ENTIRELY"
    elif any(w in lowered for w in ["revisit", "after next", "after q3", "come back later", "try it later", "remaining questions"]):
        pref = "REVISIT_AFTER_NEXT"
    else:
        q_txt = snap.active_question.question_text if snap.active_question else ""
        decision = await model_service.classify_skip_preference(utterance, q_txt)
        pref = decision.preference

    if pref in ("SKIP_ENTIRELY", "REVISIT_AFTER_NEXT"):
        updated = await asyncio.to_thread(
            session_service.record_skip_or_revisit,
            snap.session_id,
            snap.current_question_id or "",
            pref,
            snap.version,
            turn_id=state.get("turn_id"),
        )
        nxt = "route_after_q3" if updated.primary_question_count >= updated.max_primary_questions else "question_request"
        ack = (
            "Alright. Let's move to the next question."
            if pref == "SKIP_ENTIRELY"
            else "Sure. We'll come back to this question after the remaining questions."
        )
        return {**_snapshot_update(updated), "skip_preference": pref, "stage_2_route": nxt, "ack_text": ack}

    retry = int(state.get("clarification_retry_count", 0))
    if retry < 1:
        return {"skip_preference": "UNCLEAR", "stage_2_route": "ask_clarification"}

    active_q = snap.active_question.question_text if snap.active_question else "our current topic"
    response = f"Understood. Let's return to our current question: {active_q}. Whenever you are ready, please share your thoughts."
    updated = await asyncio.to_thread(
        session_service.update_stage_state,
        snap.session_id,
        expected_version=snap.version,
        current_stage="LISTENING",
        last_agent_utterance=response,
        turn_id=state.get("turn_id"),
    )
    return {**_snapshot_update(updated), "skip_preference": "UNRESOLVED", "agent_response": response}


async def route_after_q3_node(state: InterviewState) -> Dict[str, Any]:
    """Routes to next FIFO revisit (via POP_REVISIT -> question_delivery) or conclusion."""
    snap = _snap_from_state(state)
    if snap.revisit_queue:
        updated = await asyncio.to_thread(
            session_service.record_skip_or_revisit,
            snap.session_id,
            "",
            "POP_REVISIT",
            snap.version,
            turn_id=state.get("turn_id"),
        )
        return {**_snapshot_update(updated), "next_action": "question_delivery"}
    return {"next_action": "conclusion"}


async def answer_timeout_node(state: InterviewState) -> Dict[str, Any]:
    """Handles answer timeout through the compiled graph rather than direct node calls."""
    snap = _snap_from_state(state)
    q_id = snap.current_question_id or "unknown"
    updated = await asyncio.to_thread(
        session_service.mark_question_timed_out,
        snap.session_id,
        q_id,
        snap.version,
        turn_id=state.get("turn_id"),
    )
    ack = "I understand you weren't able to provide an answer within the allotted time. Let's move on."
    nxt = "route_after_q3" if (updated.question_visit_mode == "REVISIT" or updated.primary_question_count >= updated.max_primary_questions) else "question_request"
    return {**_snapshot_update(updated), "ack_text": ack, "next_action": nxt}


# ---------------------------------------------------------------------------
# Stage 3: Termination, Conclusion & Finalization (always transitions to finalization)
# ---------------------------------------------------------------------------

async def stage1_termination_node(state: InterviewState) -> Dict[str, Any]:
    reason = state.get("termination_reason") or "POLITE_TERMINATION"
    msg = state.get("agent_response") or MSG_POLITE_TERMINATE
    return {
        "terminal_outcome": "TERMINATED_BY_GUARDRAIL" if "OFF_TOPIC" in reason else "TERMINATED",
        "termination_reason": reason,
        "agent_response": msg,
        "is_completed": True,
    }


async def voluntary_termination_node(state: InterviewState) -> Dict[str, Any]:
    return {
        "terminal_outcome": "TERMINATED_BY_CANDIDATE",
        "termination_reason": "TERMINATED_BY_CANDIDATE",
        "agent_response": "Understood. We'll end the interview here. Thank you for your time.",
        "is_completed": True,
    }


async def conclusion_node(state: InterviewState) -> Dict[str, Any]:
    snap = _snap_from_state(state)
    ack_prefix = (state.get("ack_text") or "").strip()
    base = (
        "That was the last question. We've completed all the questions in your interview, "
        "and that concludes our questions today. Thank you for participating."
    )
    response = f"{ack_prefix} {base}".strip() if ack_prefix else base
    return {
        "terminal_outcome": "COMPLETED",
        "termination_reason": "NORMAL_CONCLUSION",
        "agent_response": response,
        "is_completed": True,
    }


async def finalization_node(state: InterviewState) -> Dict[str, Any]:
    """Always executed after conclusion/termination to durably finalize in DB."""
    snap = _snap_from_state(state)
    outcome = state.get("terminal_outcome") or "COMPLETED"
    reason = state.get("termination_reason")
    updated = await session_service.afinalize_session(
        snap.session_id,
        expected_version=snap.version,
        terminal_outcome=outcome,
        termination_reason=reason,
        turn_id=state.get("turn_id"),
        correlation_id=state.get("correlation_id"),
    )
    return {
        **_snapshot_update(updated),
        "is_completed": True,
    }
