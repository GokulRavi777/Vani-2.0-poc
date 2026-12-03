"""
Independent Question Generation Service with durable operation tracking and idempotency.

Can be invoked and tested completely independently of LangGraph.
"""

import asyncio
import logging
from typing import Any, Optional

from vani.question_generation.generator import QuestionGeneratorCore
from vani.question_generation.schemas import QuestionGenerationRequest, QuestionGenerationResponse
from vani.session.service import SessionService, session_service

logger = logging.getLogger("vani.question_generation.service")


class QuestionGenerationService:
    """Service boundary for PRIMARY, FOLLOW_UP, and CODING question generation."""

    def __init__(
        self,
        core: Optional[QuestionGeneratorCore] = None,
        sess_service: Optional[SessionService] = None,
    ) -> None:
        self._core = core or QuestionGeneratorCore()
        self._session_service = sess_service or session_service

    async def generate_question(
        self,
        request: QuestionGenerationRequest,
        *,
        turn_id: Optional[str] = None,
        track_operation: bool = True,
    ) -> QuestionGenerationResponse:
        """Generates a question idempotently, tracking external operation lifecycle in DB."""
        op_key = f"qgen:{request.session_id}:{request.request_id}"

        if track_operation:
            try:
                op = await asyncio.to_thread(
                    self._session_service.create_or_get_operation,
                    session_id=request.session_id,
                    operation_type=f"GENERATE_{request.question_type}",
                    idempotency_key=op_key,
                    request_data={
                        "request_id": request.request_id,
                        "question_type": request.question_type,
                        "skill_id": request.skill_id,
                        "topic": request.topic,
                    },
                    turn_id=turn_id,
                )
                if op.status == "SUCCEEDED" and op.result_data:
                    cached = QuestionGenerationResponse(**op.result_data)
                    cached.from_cache = True
                    return cached
            except Exception as track_err:
                logger.debug("Operation pre-tracking skipped for %s: %s", op_key, track_err)

        try:
            response = await self._core.generate(request)
        except Exception as exc:
            if track_operation:
                try:
                    await asyncio.to_thread(
                        self._session_service.update_operation_status,
                        op_key,
                        status="FAILED",
                        error_info=str(exc),
                    )
                except Exception:
                    pass
            raise

        if track_operation:
            try:
                await asyncio.to_thread(
                    self._session_service.update_operation_status,
                    op_key,
                    status="SUCCEEDED",
                    result_data=response.model_dump(),
                )
            except Exception as track_err:
                logger.debug("Operation post-tracking skipped for %s: %s", op_key, track_err)

        return response


question_generation_service = QuestionGenerationService()
