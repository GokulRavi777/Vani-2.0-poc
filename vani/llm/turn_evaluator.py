"""
Application service for interpreting and evaluating spoken candidate turns.
Keeps prompt construction and LLM invocation out of LangGraph nodes.
"""

from typing import Any, Dict, List
from vani.llm.model import model_service
from vani.llm.prompt_builder import prompt_builder
from vani.llm.prompts import SYSTEM_INTERVIEWER_INSTRUCTION
from vani.llm.question_generator import QuestionValidator


class TurnEvaluatorService:
    """Evaluates a spoken candidate turn against the active question."""

    async def evaluate_voice_turn(
        self,
        *,
        skill: str,
        topic: str,
        current_question: str,
        expected_concepts: List[str],
        candidate_utterance: str,
        primary_question_count: int,
        max_primary_questions: int,
        follow_up_count: int,
        max_follow_ups: int,
        concepts_explored: List[str],
    ) -> Dict[str, Any]:
        prompt = prompt_builder.build_unified_turn_prompt(
            skill=skill,
            topic=topic,
            subtopic="",
            current_question=current_question,
            expected_concepts=expected_concepts,
            candidate_utterance=candidate_utterance,
            primary_question_count=primary_question_count,
            max_primary_questions=max_primary_questions,
            follow_up_count=follow_up_count,
            max_follow_ups=max_follow_ups,
            concepts_explored=concepts_explored,
        )
        decision = await model_service.invoke_json(
            prompt,
            system_prompt=SYSTEM_INTERVIEWER_INSTRUCTION,
        )
        if not isinstance(decision, dict):
            decision = {}
        return {
            "detected_intent": decision.get("detected_intent", "PROVIDE_ANSWER"),
            "concepts_identified": list(decision.get("concepts_identified") or []),
            "missing_concepts": list(decision.get("missing_concepts") or []),
            "acknowledgment": QuestionValidator.clean_for_speech(str(decision.get("acknowledgment") or "Got it.")),
            "needs_follow_up": bool(decision.get("needs_follow_up", False)),
            "follow_up_question": QuestionValidator.clean_for_speech(str(decision.get("follow_up_question") or "")),
        }

    async def rephrase_question(self, *, question_text: str, topic: str) -> str:
        res = await model_service.invoke_json(
            prompt=(
                f"Rephrase this interview question in one short, clear sentence for the candidate. "
                f"Do NOT give any examples, hints, or answers. Question: {question_text}\n"
                'Output JSON: {"rephrased": "..."}'
            ),
            system_prompt="You are a strict technical interviewer. Only rephrase the question in simple terms. Never provide examples, hints, or solutions.",
        )
        cleaned = QuestionValidator.clean_for_speech(str(res.get("rephrased") or ""))
        if not cleaned or "example" in cleaned.lower():
            return f"In simpler terms, could you explain {topic} in your own words?"
        return cleaned

    async def debug_coding_assistance(
        self,
        *,
        problem_title: str,
        sample_tests: List[Any],
        latest_lang: str,
        run_err: str,
        latest_code: str,
        utterance: str,
    ) -> str:
        from langchain_core.messages import HumanMessage

        debug_prompt = (
            "You are VANI, a technical interviewer assisting a candidate during a live coding challenge.\n"
            "STRICT RULES:\n"
            "1. NEVER reveal a single word about the solution, algorithm, data structure choice, or how to solve the problem.\n"
            "2. You may ONLY:\n"
            "   (a) Spot syntax/compilation errors if present in their latest code or run error (give the line number and syntax issue).\n"
            "   (b) Explain what the problem statement or visible sample test cases expect (inputs -> expected output).\n"
            "3. Keep your spoken response concise (under 55 words).\n\n"
            f"Problem: {problem_title}\n"
            f"Sample Tests: {sample_tests}\n"
            f"Language: {latest_lang}\n"
            f"Detected Syntax/Run Error: {run_err or 'None detected'}\n"
            f"Latest Code Snippet:\n{latest_code[:1200] or '(no code synced yet)'}\n\n"
            f"Candidate said: \"{utterance}\"\n"
            "Respond helpfully without revealing any part of the answer:"
        )
        try:
            llm_reply = await model_service.get_llm().ainvoke([HumanMessage(content=debug_prompt)])
            reply_text = model_service._extract_text(llm_reply.content).strip()
            if reply_text:
                return reply_text
        except Exception:
            pass
        if run_err:
            return f"I spotted a syntax or runtime error in your code: {run_err}. Fix that line and try running the sample tests again."
        if not latest_code.strip():
            return "I haven't received your latest code yet. Please click Run Sample Tests so I can inspect any syntax errors, or ask me to explain the sample test cases."
        return "Your code syntax looks valid so far. Ask me if you want a walkthrough of any sample test case."


turn_evaluator = TurnEvaluatorService()
