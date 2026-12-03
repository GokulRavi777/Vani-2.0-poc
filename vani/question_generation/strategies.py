"""Question-type strategies (PRIMARY, FOLLOW_UP, CODING) for QuestionGeneratorCore."""

import logging
import uuid
from abc import ABC, abstractmethod
from typing import Any, Dict, List

from config.settings import settings
from vani.llm.flavor_strategies import STRATEGY_REGISTRY
from vani.llm.prompts import SYSTEM_INTERVIEWER_INSTRUCTION
from vani.llm.question_planner import QuestionPlanDecision, QuestionPlanner
from vani.question_generation.exceptions import SkillConfigurationNotFoundError
from vani.question_generation.prompt_builder import QuestionPromptBuilder
from vani.question_generation.providers import CodingQuestionProvider, LLMQuestionProvider
from vani.question_generation.repository import SkillPromptRepository
from vani.question_generation.schemas import QuestionGenerationRequest, QuestionGenerationResponse
from vani.question_generation.validator import GenerationValidator
from vani.schemas.question_contracts import (
    CandidateQuestionPayload,
    PracticalCodingContent,
    ResponseSchema,
)

logger = logging.getLogger("vani.question_generation.strategies")


class BaseGenerationStrategy(ABC):
    @abstractmethod
    async def generate(self, request: QuestionGenerationRequest) -> QuestionGenerationResponse:
        """Executes question generation for the given request."""


class PrimaryQuestionStrategy(BaseGenerationStrategy):
    """Generates PRIMARY questions using DB skill config, QuestionPlanner, and flavor strategies."""

    def __init__(self, llm_provider: LLMQuestionProvider) -> None:
        self._llm = llm_provider

    async def generate(self, request: QuestionGenerationRequest) -> QuestionGenerationResponse:
        record_meta = await SkillPromptRepository.aget_prompt_config(
            request.skill_id,
            sub_skill=request.subskill_id,
            sub_skill_index=request.question_order,
        )
        if not record_meta:
            raise SkillConfigurationNotFoundError(
                f"No prompt configuration found for skill '{request.skill_id}' (sub_skill='{request.subskill_id}')."
            )

        topics: List[str] = record_meta.get("topics") or [record_meta.get("sub_skill") or request.skill_id]
        topic = request.topic or topics[request.question_order % len(topics)]
        diffs: List[str] = record_meta.get("difficulty_levels") or ["Intermediate"]
        difficulty = request.difficulty or diffs[min(request.question_order, len(diffs) - 1)]

        plan: QuestionPlanDecision = await self._llm.plan_flavor(
            skill=record_meta["mother_skill"],
            subskill=record_meta.get("sub_skill"),
            deterministic_topic=topic,
            available_topics=topics,
            difficulty=difficulty,
            previously_asked_questions=request.previously_presented_texts,
            previously_used_flavors=request.previously_used_flavors,
            concepts_explored=request.concepts_explored,
            previous_performance_summary=request.qa_context_summary,
            remaining_primary_allowance=max(1, request.remaining_primary_allowance),
            allowed_flavors=request.allowed_flavors
            or ["conceptual", "mcq", "msq", "output_prediction", "debugging", "scenario_based"],
        )

        flavor_strategy = STRATEGY_REGISTRY.get(plan.selected_flavor) or STRATEGY_REGISTRY["conceptual"]
        prompt = QuestionPromptBuilder.build_flavor_prompt(
            plan=plan,
            skill=record_meta["mother_skill"],
            subskill=record_meta.get("sub_skill"),
            previously_asked=request.previously_presented_texts,
            concepts_explored=request.concepts_explored,
            db_few_shot_prompt=record_meta.get("few_shot_prompt", ""),
        )

        validation_status = "VALID"
        selected_record = None
        max_retries = int(request.generation_constraints.get("max_retries", 1))

        for _ in range(max_retries + 1):
            raw = await self._llm.invoke_json(
                prompt,
                system_prompt=record_meta.get("system_prompt") or SYSTEM_INTERVIEWER_INSTRUCTION,
            )
            if not isinstance(raw, dict) or raw.get("error"):
                continue
            cand_rec = flavor_strategy.parse_generated_record(
                session_id=request.session_id,
                skill=record_meta["mother_skill"],
                subskill=record_meta.get("sub_skill"),
                plan=plan,
                raw=raw,
            )
            ok, reason = GenerationValidator.validate_structured_record(
                cand_rec,
                request.previously_presented_texts,
            )
            if ok:
                selected_record = cand_rec
                break
            logger.warning("Primary generation validation failed (%s); retrying.", reason)

        if selected_record is None:
            validation_status = "FALLBACK_USED"
            selected_record = flavor_strategy.build_fallback_record(
                session_id=request.session_id,
                skill=record_meta["mother_skill"],
                subskill=record_meta.get("sub_skill"),
                plan=plan,
            )

        cand = selected_record.to_candidate_payload()
        content_dict = cand.question_content.model_dump()
        spoken_text = (
            content_dict.get("spoken_prompt")
            or content_dict.get("prompt_text")
            or content_dict.get("problem_statement")
            or ""
        )

        return QuestionGenerationResponse(
            question_id=cand.question_id,
            request_id=request.request_id,
            question_type="PRIMARY",
            flavor=cand.flavor,
            question_text=spoken_text,
            candidate_payload=cand.model_dump(),
            server_metadata=selected_record.server_metadata.model_dump(),
            difficulty=cand.difficulty,
            topic=cand.topic,
            expected_concepts=selected_record.server_metadata.expected_concepts,
            validation_status=validation_status,  # type: ignore[arg-type]
            generation_metadata={"plan": plan.model_dump()},
            provider_metadata=await self._llm.health_metadata(),
        )


class FollowUpQuestionStrategy(BaseGenerationStrategy):
    """Generates adaptive FOLLOW_UP / cross-questions grounded in candidate answer."""

    def __init__(self, llm_provider: LLMQuestionProvider) -> None:
        self._llm = llm_provider

    async def generate(self, request: QuestionGenerationRequest) -> QuestionGenerationResponse:
        prompt = QuestionPromptBuilder.build_follow_up_prompt(
            skill=request.skill_id,
            primary_question=request.parent_question_text or "the previous question",
            candidate_answer=request.candidate_answer or "",
            concepts_identified=request.concepts_identified,
            missing_concepts=request.missing_concepts,
            concepts_already_explored=request.concepts_explored,
            follow_up_history=request.follow_up_history,
            remaining_follow_up_allowance=request.remaining_follow_up_allowance,
            follow_up_type=request.follow_up_type,
        )

        raw = await self._llm.invoke_json(prompt, system_prompt=SYSTEM_INTERVIEWER_INSTRUCTION)
        q_text = GenerationValidator.clean_for_speech(str(raw.get("question_text") or ""))
        ack = GenerationValidator.clean_for_speech(str(raw.get("acknowledgment") or "Got it."))

        ok, reason = GenerationValidator.validate_follow_up_text(
            q_text,
            skill=request.skill_id,
            presented_texts=request.previously_presented_texts,
            max_words=settings.MAX_SPOKEN_RESPONSE_WORDS,
        )
        validation_status = "VALID"
        if not ok or raw.get("error"):
            logger.warning("Follow-up validation failed (%s); using deterministic fallback.", reason)
            validation_status = "FALLBACK_USED"
            if request.missing_concepts:
                q_text = f"How would you address {request.missing_concepts[0]} in this scenario?"
            else:
                q_text = "Could you walk me through an edge case or potential pitfall with that approach?"

        full_spoken = f"{ack} {q_text}".strip()
        q_id = f"{request.skill_id.lower()}_fu_{uuid.uuid4().hex[:8]}"
        return QuestionGenerationResponse(
            question_id=q_id,
            request_id=request.request_id,
            question_type="FOLLOW_UP",
            flavor="conceptual",
            question_text=q_text,
            candidate_payload={
                "acknowledgment": ack,
                "question_text": q_text,
                "full_spoken_utterance": full_spoken,
                "target_concept": raw.get("target_concept", ""),
                "follow_up_type": request.follow_up_type,
            },
            server_metadata={"target_concept": raw.get("target_concept", "")},
            difficulty=request.difficulty or "Intermediate",
            topic=request.topic or request.skill_id,
            expected_concepts=request.missing_concepts or [request.topic or request.skill_id],
            validation_status=validation_status,  # type: ignore[arg-type]
            generation_metadata={"follow_up_type": request.follow_up_type, "parent_question_id": request.parent_question_id},
            provider_metadata=await self._llm.health_metadata(),
        )


class CodingQuestionStrategy(BaseGenerationStrategy):
    """Retrieves CODING challenges via CodingQuestionProvider (external Coding Platform MCP)."""

    def __init__(self, coding_provider: CodingQuestionProvider) -> None:
        self._coding = coding_provider

    async def generate(self, request: QuestionGenerationRequest) -> QuestionGenerationResponse:
        res = await self._coding.fetch_coding_challenge(
            session_id=request.session_id,
            skill=request.skill_id,
            subskill=request.subskill_id,
        )
        q_data = res.get("question") or {}
        cp = q_data.get("coding_payload") or {}
        q_id = str(q_data.get("id") or f"{request.skill_id.lower()}_code_{uuid.uuid4().hex[:8]}")

        cand_payload = CandidateQuestionPayload(
            question_id=q_id,
            session_id=request.session_id,
            flavor="practical_coding",
            skill=request.skill_id,
            subskill=request.subskill_id,
            topic=str(q_data.get("topic") or request.topic or request.skill_id),
            difficulty=request.difficulty or "Intermediate",
            question_content=PracticalCodingContent(
                problem_title=str(cp.get("problem_title") or "Coding Challenge"),
                problem_statement=str(cp.get("problem_statement") or q_data.get("question_text") or ""),
                spoken_prompt=str(q_data.get("question_text") or ""),
                language=str(cp.get("language") or "python"),
                function_name=str(cp.get("function_name") or "solve"),
                starter_code=str(cp.get("starter_code") or ""),
                sample_tests=list(cp.get("sample_tests") or [t for t in cp.get("test_cases", []) if not t.get("is_hidden")]),
                workspace_url=cp.get("workspace_url"),
                challenge_token=cp.get("challenge_token"),
                time_limit_seconds=float(cp.get("time_limit_seconds") or 5.0),
                memory_limit_mb=int(cp.get("memory_limit_mb") or 128),
            ),
            response_schema=ResponseSchema(
                mode="coding_submission",
                required_fields=["code"],
                instructions="Write your solution, run your tests, and click Submit when ready.",
            ),
            assessment_objective=f"Evaluate practical coding implementation in {request.skill_id}.",
        )

        return QuestionGenerationResponse(
            question_id=q_id,
            request_id=request.request_id,
            question_type="CODING",
            flavor="practical_coding",
            question_text=str(q_data.get("question_text") or cp.get("problem_statement") or ""),
            candidate_payload={
                **cand_payload.model_dump(),
                "coding_payload": cp,
            },
            server_metadata={
                "expected_concepts": list(q_data.get("expected_concepts") or ["Correctness", "Edge Cases"]),
                "hidden_test_cases": [t for t in cp.get("test_cases", []) if t.get("is_hidden")],
                "challenge_token": cp.get("challenge_token"),
            },
            difficulty=request.difficulty or "Intermediate",
            topic=str(q_data.get("topic") or request.topic or request.skill_id),
            expected_concepts=list(q_data.get("expected_concepts") or ["Correctness", "Edge Cases"]),
            validation_status="FALLBACK_USED" if res.get("source") == "coding_fallback" else "VALID",
            generation_metadata={"source": res.get("source", "coding_platform_mcp")},
            provider_metadata=await self._coding.health_metadata(),
        )
