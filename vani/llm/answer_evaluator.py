"""
Unified Answer Submission & Evaluation Service for VANI 2.0.

Provides one common submission and evaluation interface across all non-coding
question flavors while keeping deterministic vs. LLM rubric evaluation behind
flavor-aware strategies.
"""

import re
import time
import uuid
import logging
from typing import Any, Dict, List, Optional, Tuple

from vani.llm.model import model_service
from vani.schemas.question_contracts import (
    QuestionFlavorEnum,
    ServerQuestionMetadata,
    UnifiedAnswerSubmission,
    UnifiedEvaluationResult,
)
from vani.session.manager import SessionState

logger = logging.getLogger("vani.answer_evaluator")


def _normalize_ws(value: str) -> str:
    return re.sub(r"\s+", " ", value.strip())


class UnifiedAnswerEvaluator:
    """Validates, normalizes, and evaluates candidate submissions across all flavors."""

    @staticmethod
    def validate_response(
        flavor: QuestionFlavorEnum,
        candidate_response: Dict[str, Any],
    ) -> Tuple[bool, List[str]]:
        errors: List[str] = []
        if not isinstance(candidate_response, dict):
            return False, ["candidate_response must be a JSON object."]

        if flavor == "mcq":
            opt = str(candidate_response.get("selected_option_id") or "").strip()
            if not opt:
                errors.append("selected_option_id is required for MCQ.")
        elif flavor == "msq":
            opts = candidate_response.get("selected_option_ids")
            if not isinstance(opts, list) or len(opts) == 0:
                errors.append("selected_option_ids must be a non-empty list for MSQ.")
        elif flavor == "output_prediction":
            if "predicted_output" not in candidate_response or str(candidate_response.get("predicted_output", "")).strip() == "":
                errors.append("predicted_output is required for Output Prediction.")
        elif flavor in ("conceptual", "debugging", "scenario_based"):
            transcript = str(candidate_response.get("transcript") or candidate_response.get("answer_text") or "").strip()
            if not transcript:
                errors.append("transcript is required for voice-based questions.")
        elif flavor == "practical_coding":
            if not str(candidate_response.get("code") or "").strip():
                errors.append("code is required for Practical Coding.")
        return (len(errors) == 0), errors

    @staticmethod
    def _evaluate_mcq(
        question_id: str,
        candidate_response: Dict[str, Any],
        meta: ServerQuestionMetadata,
    ) -> UnifiedEvaluationResult:
        selected = str(candidate_response.get("selected_option_id") or "").strip()
        correct = (meta.correct_option_id or "").strip()
        is_correct = bool(correct and selected == correct)
        max_score = meta.scoring_config.max_score
        return UnifiedEvaluationResult(
            question_id=question_id,
            flavor="mcq",
            is_correct=is_correct,
            score=max_score if is_correct else 0.0,
            max_score=max_score,
            concepts_identified=meta.expected_concepts if is_correct else [],
            missing_concepts=[] if is_correct else meta.expected_concepts,
            feedback="Correct option selected." if is_correct else "Selected option did not match the expected answer.",
            evaluation_mode="deterministic",
        )

    @staticmethod
    def _evaluate_msq(
        question_id: str,
        candidate_response: Dict[str, Any],
        meta: ServerQuestionMetadata,
    ) -> UnifiedEvaluationResult:
        selected = {str(x).strip() for x in (candidate_response.get("selected_option_ids") or []) if str(x).strip()}
        correct = {str(x).strip() for x in meta.correct_option_ids if str(x).strip()}
        max_score = meta.scoring_config.max_score
        is_exact = bool(correct and selected == correct)

        if is_exact:
            score = max_score
        elif meta.scoring_config.partial_credit and correct:
            hits = len(selected & correct)
            wrong = len(selected - correct)
            raw = (hits / len(correct)) * max_score - (wrong * meta.scoring_config.penalty_per_wrong_option)
            score = round(max(0.0, min(max_score, raw)), 3)
        else:
            score = 0.0

        return UnifiedEvaluationResult(
            question_id=question_id,
            flavor="msq",
            is_correct=is_exact,
            score=score,
            max_score=max_score,
            concepts_identified=meta.expected_concepts if is_exact else [],
            missing_concepts=[] if is_exact else meta.expected_concepts,
            feedback="All expected options selected." if is_exact else f"Matched {len(selected & correct)}/{len(correct)} expected options.",
            evaluation_mode="deterministic",
        )

    @staticmethod
    def _evaluate_output_prediction(
        question_id: str,
        candidate_response: Dict[str, Any],
        meta: ServerQuestionMetadata,
    ) -> UnifiedEvaluationResult:
        predicted = str(candidate_response.get("predicted_output") or "")
        expected = meta.expected_output or ""
        mode = meta.output_match_mode

        if mode == "exact":
            is_correct = predicted == expected
        elif mode == "regex":
            is_correct = bool(expected and re.search(expected, predicted))
        else:
            is_correct = _normalize_ws(predicted) == _normalize_ws(expected)

        max_score = meta.scoring_config.max_score
        return UnifiedEvaluationResult(
            question_id=question_id,
            flavor="output_prediction",
            is_correct=is_correct,
            score=max_score if is_correct else 0.0,
            max_score=max_score,
            concepts_identified=meta.expected_concepts if is_correct else [],
            missing_concepts=[] if is_correct else meta.expected_concepts,
            feedback="Predicted output matches expected execution output." if is_correct else "Predicted output differed from expected execution output.",
            evaluation_mode="deterministic",
        )

    @staticmethod
    async def _evaluate_rubric_llm(
        question_id: str,
        flavor: QuestionFlavorEnum,
        question_text: str,
        candidate_response: Dict[str, Any],
        meta: ServerQuestionMetadata,
    ) -> UnifiedEvaluationResult:
        transcript = str(candidate_response.get("transcript") or candidate_response.get("answer_text") or "").strip()
        expected = meta.expected_concepts or []
        rubric = meta.evaluation_rubric or []
        max_score = meta.scoring_config.max_score

        prompt = f"""Evaluate the candidate's response against the rubric.
Question ({flavor}): {question_text}
Expected Concepts: {expected}
Evaluation Rubric: {rubric}
Defect Summary (if debugging): {meta.defect_summary or 'N/A'}
Candidate Answer: "{transcript}"

Return strictly valid JSON:
{{
  "score_ratio": 0.0 to 1.0,
  "concepts_identified": ["..."],
  "missing_concepts": ["..."],
  "feedback": "Concise 1-sentence evaluation summary"
}}"""
        try:
            res = await model_service.invoke_json(
                prompt,
                system_prompt="You are a strict technical interview evaluator. Output valid JSON only.",
            )
            if isinstance(res, dict) and not res.get("error"):
                ratio = float(res.get("score_ratio", 0.5))
                ratio = max(0.0, min(1.0, ratio))
                return UnifiedEvaluationResult(
                    question_id=question_id,
                    flavor=flavor,
                    is_correct=ratio >= 0.7,
                    score=round(ratio * max_score, 3),
                    max_score=max_score,
                    concepts_identified=list(res.get("concepts_identified") or []),
                    missing_concepts=list(res.get("missing_concepts") or []),
                    feedback=str(res.get("feedback") or "Evaluated against rubric."),
                    evaluation_mode="llm_rubric",
                )
        except Exception as exc:
            logger.warning("LLM rubric evaluation fallback for %s: %s", question_id, exc)

        # Deterministic keyword fallback
        lowered = transcript.lower()
        identified = [c for c in expected if c.lower() in lowered]
        missing = [c for c in expected if c not in identified]
        ratio = (len(identified) / len(expected)) if expected else (0.5 if len(transcript.split()) >= 8 else 0.2)
        return UnifiedEvaluationResult(
            question_id=question_id,
            flavor=flavor,
            is_correct=ratio >= 0.6,
            score=round(ratio * max_score, 3),
            max_score=max_score,
            concepts_identified=identified,
            missing_concepts=missing,
            feedback="Evaluated via keyword rubric fallback.",
            evaluation_mode="llm_rubric",
        )

    async def submit_and_evaluate(
        self,
        session: SessionState,
        *,
        question_id: str,
        flavor: QuestionFlavorEnum,
        candidate_response: Dict[str, Any],
        submission_id: Optional[str] = None,
    ) -> UnifiedAnswerSubmission:
        """Normalizes, validates, evaluates, and records a candidate submission idempotently."""
        sub_id = submission_id or f"sub_{uuid.uuid4().hex[:10]}"

        # Idempotency guard: return existing submission if already processed
        if sub_id in session.processed_submission_ids:
            for existing in session.submission_history:
                if existing.get("submission_id") == sub_id:
                    return UnifiedAnswerSubmission(**existing)

        is_valid, errors = self.validate_response(flavor, candidate_response)
        now = time.time()

        if not is_valid:
            submission = UnifiedAnswerSubmission(
                submission_id=sub_id,
                session_id=session.session_id,
                question_id=question_id,
                flavor=flavor,
                candidate_response=candidate_response,
                submitted_at=now,
                validation_status="INVALID",
                validation_errors=errors,
                evaluation_result=None,
            )
            return submission

        raw_meta = session.question_records.get(question_id) or {}
        meta = ServerQuestionMetadata(**raw_meta) if raw_meta else ServerQuestionMetadata(
            expected_concepts=session.current_expected_concepts,
        )

        if flavor == "mcq":
            eval_res = self._evaluate_mcq(question_id, candidate_response, meta)
            answer_summary = f"[MCQ] Selected option: {candidate_response.get('selected_option_id')}"
        elif flavor == "msq":
            eval_res = self._evaluate_msq(question_id, candidate_response, meta)
            answer_summary = f"[MSQ] Selected options: {candidate_response.get('selected_option_ids')}"
        elif flavor == "output_prediction":
            eval_res = self._evaluate_output_prediction(question_id, candidate_response, meta)
            answer_summary = f"[Output Prediction] Predicted: {candidate_response.get('predicted_output')}"
        elif flavor == "practical_coding":
            sr = candidate_response.get("sandbox_result") or {}
            passed = int(sr.get("passed", 0) or 0)
            total = int(sr.get("total", 0) or 0)
            ratio = (passed / total) if total > 0 else 0.0
            eval_res = UnifiedEvaluationResult(
                question_id=question_id,
                flavor="practical_coding",
                is_correct=(total > 0 and passed == total),
                score=round(ratio * meta.scoring_config.max_score, 3),
                max_score=meta.scoring_config.max_score,
                concepts_identified=meta.expected_concepts if ratio >= 0.7 else [],
                missing_concepts=[] if ratio >= 0.7 else meta.expected_concepts,
                feedback=f"Passed {passed}/{total} coding test cases.",
                evaluation_mode="coding_sandbox",
            )
            answer_summary = f"[Coding] Passed {passed}/{total} test cases"
        else:
            q_text = (session.question_state.get(question_id) or {}).get("question_text") or session.current_question_text or ""
            eval_res = await self._evaluate_rubric_llm(question_id, flavor, q_text, candidate_response, meta)
            answer_summary = str(candidate_response.get("transcript") or candidate_response.get("answer_text") or "")

        submission = UnifiedAnswerSubmission(
            submission_id=sub_id,
            session_id=session.session_id,
            question_id=question_id,
            flavor=flavor,
            candidate_response=candidate_response,
            submitted_at=now,
            validation_status="VALID",
            validation_errors=[],
            evaluation_result=eval_res,
        )

        session.processed_submission_ids.append(sub_id)
        session.submission_history.append(submission.model_dump())
        q_text = (session.question_state.get(question_id) or {}).get("question_text") or session.current_question_text or question_id
        session.record_answer(
            question_id=question_id,
            question_text=q_text,
            answer_text=answer_summary,
            concepts_identified=eval_res.concepts_identified,
            missing_concepts=eval_res.missing_concepts,
        )
        if question_id in session.question_state:
            session.question_state[question_id]["evaluation"] = eval_res.model_dump()

        return submission


answer_evaluator = UnifiedAnswerEvaluator()
