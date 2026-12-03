import logging
import asyncio
from typing import Any
from dotenv import load_dotenv

# Preload environment variables before anything else
from config.settings import settings

from livekit.agents import (
    Agent,
    AgentServer,
    AgentSession,
    JobContext,
    TurnHandlingOptions,
    cli,
)
from livekit.plugins import gnani, silero
from vani.llm.livekit_adapter import VaniInterviewerLLM
from vani.session.manager import session_manager

logger = logging.getLogger("vani.agent")

class VaniInterviewAgent(Agent):
    """VANI 2.0 Conversational AI Technical Interviewer Agent."""

    def __init__(self, session_id: str) -> None:
        self.session_id = session_id
        super().__init__(
            instructions=(
                "You are VANI, a professional conversational AI technical interviewer. "
                "You conduct technical interviews with clear, concise spoken dialogue. "
                "Never use markdown formatting, bullet points, asterisks, or code blocks in speech."
            )
        )

    async def on_enter(self) -> None:
        """UC01: When agent enters the room, automatically trigger the welcome greeting."""
        logger.info(f"VaniInterviewAgent entered room for session {self.session_id}")
        self.session.generate_reply()


# Initialize LiveKit Agent Server with 0 idle processes to fit within Render Free Tier (512 MB RAM)
server = AgentServer(
    num_idle_processes=0,
    initialize_process_timeout=60.0,
)

@server.rtc_session(agent_name=settings.AGENT_NAME)
async def entrypoint(ctx: JobContext) -> None:
    session_id = ctx.room.name
    logger.info(f"Initializing VANI 2.0 Interview Session for room: {session_id}")

    # Resolve pre-selected skill & sub_skill from job metadata or DB (fallback to Python)
    import json
    sess = session_manager.get_or_create(session_id)
    resolved_skill = sess.selected_skill
    resolved_sub_skill = sess.selected_sub_skill

    raw_job_meta = getattr(ctx.job, "metadata", "") or ""
    if raw_job_meta:
        try:
            meta = json.loads(raw_job_meta)
            resolved_skill = meta.get("skill") or resolved_skill
            resolved_sub_skill = meta.get("sub_skill") or resolved_sub_skill
        except Exception:
            pass

    if not resolved_skill:
        try:
            from backend.app.database import SessionLocal
            from backend.app.models import InterviewSession
            with SessionLocal() as db:
                db_sess = db.query(InterviewSession).filter(InterviewSession.id == session_id).first()
                if db_sess and db_sess.selected_skill:
                    if "::" in db_sess.selected_skill:
                        m_part, s_part = db_sess.selected_skill.split("::", 1)
                        resolved_skill = m_part.strip()
                        resolved_sub_skill = s_part.strip() or None
                    else:
                        resolved_skill = db_sess.selected_skill.strip()
        except Exception as meta_err:
            logger.warning(f"Could not load session skill from DB for {session_id}: {meta_err}")

    sess.selected_skill = resolved_skill or "Python"
    sess.selected_sub_skill = resolved_sub_skill
    logger.info(f"Session {session_id} initialized with skill='{sess.selected_skill}', sub_skill='{sess.selected_sub_skill}'")
    if len(sess.candidate_answers) == 0:
        sess.greeting_completed = False
        sess.current_state = "GREETING"
        sess.stage_1_status = "NOT_STARTED"

    ctx.log_context_fields = {
        "room": session_id,
        "agent": settings.AGENT_NAME,
    }

    try:
        # Initialize Voice Pipeline
        # 1. Silero VAD for turn and voice activity detection
        vad_plugin = silero.VAD.load(
            min_speech_duration=0.05,
            min_silence_duration=0.55,
            prefix_padding_duration=0.5,
        )

        # 2. Gnani STT for candidate speech recognition
        stt_plugin = gnani.STT(
            language=settings.GNANI_STT_LANGUAGE,
            api_key=settings.GNANI_API_KEY,
            use_streaming=settings.GNANI_STT_USE_STREAMING,
        )

        # 3. Gnani TTS for interviewer speech generation
        tts_plugin = gnani.TTS(
            voice=settings.GNANI_TTS_VOICE,
            model=settings.GNANI_TTS_MODEL,
            language=settings.GNANI_TTS_LANGUAGE,
            api_key=settings.GNANI_API_KEY,
        )

        # 4. LangGraph + LangChain + Gemini LLM Orchestrator
        llm_adapter = VaniInterviewerLLM(session_id=session_id)

        # Configure session
        session = AgentSession(
            stt=stt_plugin,
            vad=vad_plugin,
            llm=llm_adapter,
            tts=tts_plugin,
            turn_handling=TurnHandlingOptions(
                interruption={
                    "resume_false_interruption": True,
                    "false_interruption_timeout": 1.0,
                },
                preemptive_generation={"enabled": False}, # Keep disabled for strict graph validation
            ),
        )
        llm_adapter.set_agent_session(session, ctx.room)

        agent = VaniInterviewAgent(session_id=session_id)

        @session.on("close")
        def on_session_close(*args: Any) -> None:
            logger.info(f"Cleaning up in-memory session memory on session close for: {session_id}")
            llm_adapter.cancel_prep_timer()
            llm_adapter.cancel_answer_timer()
            try:
                from backend.app.database import SessionLocal
                from backend.app.models import InterviewSession
                from datetime import datetime
                sess_obj = session_manager.get(session_id)
                with SessionLocal() as db:
                    db_sess = db.query(InterviewSession).filter(InterviewSession.id == session_id).first()
                    if db_sess and db_sess.session_status in ["CREATED", "CONNECTING", "IN_PROGRESS"]:
                        if sess_obj and sess_obj.is_terminated():
                            db_sess.session_status = sess_obj.session_status
                            db_sess.terminal_outcome = sess_obj.terminal_outcome
                        else:
                            db_sess.session_status = "TERMINATED"
                            db_sess.terminal_outcome = "CANDIDATE_DISCONNECTED"
                        if not db_sess.completed_at:
                            db_sess.completed_at = datetime.utcnow()
                            if db_sess.started_at:
                                db_sess.duration_seconds = round((db_sess.completed_at - db_sess.started_at).total_seconds(), 2)
                        db.commit()
            except Exception as db_err:
                logger.warning(f"Failed to record session disconnect in DB: {db_err}")
            session_manager.cleanup(session_id)

        async def on_shutdown() -> None:
            logger.info(f"Cleaning up in-memory session memory on job shutdown for: {session_id}")
            llm_adapter.cancel_prep_timer()
            llm_adapter.cancel_answer_timer()
            session_manager.cleanup(session_id)

        ctx.add_shutdown_callback(on_shutdown)

        # 1. Connect agent to the LiveKit room
        await ctx.connect()
        logger.info(f"VANI connected to room: {session_id}. Waiting for candidate participant to join...")

        # 2. Wait until the candidate actively connects to the room
        participant = await ctx.wait_for_participant()
        logger.info(f"Candidate participant '{participant.identity}' joined room {session_id}.")

        # 3. Synchronize session status in database to IN_PROGRESS via SessionService (non-blocking)
        try:
            from vani.session.service import session_service
            await asyncio.to_thread(session_service.mark_session_in_progress, session_id)
        except Exception as db_err:
            logger.warning(f"Failed to update session status to IN_PROGRESS in DB: {db_err}")

        # 4. Brief 1.0s buffer allowing candidate WebRTC audio tracks & playback to establish cleanly
        await asyncio.sleep(1.0)

        # 5. Listen for interactive coding submissions from frontend over LiveKit DataChannel
        @ctx.room.on("data_received")
        def on_data_received(data_packet: Any) -> None:
            try:
                raw_bytes = getattr(data_packet, "data", data_packet)
                msg = json.loads(raw_bytes.decode("utf-8"))
            except Exception as err:
                logger.warning(f"Failed to parse DataChannel packet: {err}")
                return

            logger.info(f"DataChannel received for session {session_id}: type={msg.get('type')}")

            if msg.get("type") == "coding_context_update":
                cur_sess = session_manager.get_or_create(session_id)
                if cur_sess.current_coding_payload is None:
                    cur_sess.current_coding_payload = {}
                cur_sess.current_coding_payload["latest_code"] = msg.get("code") or ""
                cur_sess.current_coding_payload["latest_language"] = msg.get("language") or "python"
                cur_sess.current_coding_payload["latest_run_result"] = msg.get("run_result") or {}
                return

            if msg.get("type") == "submit_structured_answer":
                async def _handle_structured_submit():
                    try:
                        from vani.graph.workflow import interview_engine
                        from vani.llm.answer_evaluator import answer_evaluator

                        cur_sess = session_manager.get_or_create(session_id)
                        llm_adapter.cancel_answer_timer()
                        q_id = str(msg.get("question_id") or cur_sess.current_question_id or "")
                        flavor = str(msg.get("flavor") or cur_sess.current_question_flavor or "conceptual")
                        sub_id = msg.get("submission_id")
                        cand_resp = msg.get("candidate_response") or {}

                        sub = await answer_evaluator.submit_and_evaluate(
                            cur_sess,
                            question_id=q_id,
                            flavor=flavor,  # type: ignore[arg-type]
                            candidate_response=cand_resp,
                            submission_id=sub_id,
                        )
                        if sub.validation_status == "INVALID":
                            logger.warning("Invalid structured submission for %s: %s", session_id, sub.validation_errors)
                            return

                        summary_utterance = f"[Structured Submission] Question={q_id} Flavor={flavor}"
                        reply = await interview_engine.handle_candidate_utterance(session_id, summary_utterance)
                        if ctx.room and ctx.room.local_participant:
                            t_payload = json.dumps({"type": "transcript", "sender": "Vani", "text": reply}).encode("utf-8")
                            await ctx.room.local_participant.publish_data(t_payload, reliable=True)
                            ui_payload = json.dumps({
                                "type": "question_ui",
                                "mode": cur_sess.current_question_mode,
                                "flavor": cur_sess.current_question_flavor,
                                "question_id": cur_sess.current_question_id,
                                "is_completed": cur_sess.is_completed,
                                "session_status": cur_sess.session_status,
                                "question_payload": cur_sess.current_question_payload,
                                "payload": None,
                            }).encode("utf-8")
                            await ctx.room.local_participant.publish_data(ui_payload, reliable=True)
                        await session.say(reply)

                        if cur_sess.is_completed or cur_sess.is_terminated() or cur_sess.cleanup_completed:
                            from vani.session.persistence import persist_session_evaluation
                            cur_sess.finalize_assessment()
                            await asyncio.to_thread(persist_session_evaluation, cur_sess)
                            cur_sess.final_response_delivered = True
                            words = len((reply or "").split())
                            delay = max(3.0, min(8.0, (words / 2.5) + 1.0))
                            await asyncio.sleep(delay)
                            if ctx.room:
                                await ctx.room.disconnect()
                    except Exception as exc:
                        logger.error(f"Error handling submit_structured_answer for {session_id}: {exc}", exc_info=True)

                asyncio.create_task(_handle_structured_submit())
                return

            if msg.get("type") == "submit_coding_answer":
                async def _handle_coding_submit():
                    try:
                        from vani.graph.workflow import interview_engine
                        from vani.mcp.client import mcp_client

                        cur_sess = session_manager.get_or_create(session_id)
                        llm_adapter.cancel_answer_timer()
                        cur_sess.current_question_mode = "voice"
                        cur_sess.current_coding_payload = None
                        cur_sess.current_question_payload = None
                        challenge_token = msg.get("challenge_token")
                        sr = msg.get("sandbox_result") or {}
                        code_str = msg.get("code") or ""
                        proctoring = msg.get("proctoring_events") or []

                        # Prefer authoritative graded result from the Standalone Coding Platform MCP
                        if challenge_token:
                            auth_res = await mcp_client.aget_coding_submission_result(challenge_token)
                            if auth_res and auth_res.get("status") == "SUBMITTED":
                                code_str = auth_res.get("submitted_code") or code_str
                                proctoring = auth_res.get("proctoring_events") or proctoring
                                ev = auth_res.get("evaluation") or {}
                                sr = {
                                    "passed": ev.get("passed", sr.get("passed", 0)),
                                    "total": ev.get("total", sr.get("total", 0)),
                                    "sample_passed": auth_res.get("sample_passed", 0),
                                    "hidden_passed": auth_res.get("hidden_passed", 0),
                                    "runtime_ms": auth_res.get("runtime_ms", 0.0),
                                    "sandbox_mode": ev.get("sandbox_mode", "coding_platform_mcp"),
                                }

                        if proctoring:
                            cur_sess.proctoring_events.extend(proctoring)

                        summary_utterance = (
                            f"[Coding Submission] Passed {sr.get('passed', 0)}/{sr.get('total', 0)} test cases "
                            f"(sample={sr.get('sample_passed', '?')}, hidden={sr.get('hidden_passed', '?')}, "
                            f"sandbox={sr.get('sandbox_mode', 'unknown')}, runtime_ms={sr.get('runtime_ms', 0)}). "
                            f"Submitted Python code:\n{code_str}"
                        )
                        reply = await interview_engine.handle_candidate_utterance(session_id, summary_utterance)
                        if ctx.room and ctx.room.local_participant:
                            t_payload = json.dumps({"type": "transcript", "sender": "Vani", "text": reply}).encode("utf-8")
                            await ctx.room.local_participant.publish_data(t_payload, reliable=True)
                            ui_payload = json.dumps({
                                "type": "question_ui",
                                "mode": cur_sess.current_question_mode,
                                "question_id": cur_sess.current_question_id,
                                "is_completed": cur_sess.is_completed,
                                "session_status": cur_sess.session_status,
                                "payload": None,
                            }).encode("utf-8")
                            await ctx.room.local_participant.publish_data(ui_payload, reliable=True)
                        await session.say(reply)

                        if cur_sess.is_completed or cur_sess.is_terminated() or cur_sess.cleanup_completed:
                            from vani.session.persistence import persist_session_evaluation
                            cur_sess.finalize_assessment()
                            await asyncio.to_thread(persist_session_evaluation, cur_sess)
                            cur_sess.final_response_delivered = True
                            words = len((reply or "").split())
                            delay = max(3.0, min(8.0, (words / 2.5) + 1.0))
                            await asyncio.sleep(delay)
                            if ctx.room:
                                await ctx.room.disconnect()
                    except Exception as exc:
                        logger.error(f"Error handling submit_coding_answer for {session_id}: {exc}", exc_info=True)

                asyncio.create_task(_handle_coding_submit())

        # 6. Start agent session (invokes agent.on_enter which triggers greeting)
        await session.start(agent=agent, room=ctx.room)

        # 6. Reconnection listener for candidate page reloads before answering questions
        @ctx.room.on("participant_connected")
        def on_participant_connected(remote_p: Any) -> None:
            p_identity = getattr(remote_p, "identity", str(remote_p))
            logger.info(f"Candidate participant reconnected: {p_identity} in room {session_id}")
            current_sess = session_manager.get(session_id)
            if current_sess and len(current_sess.candidate_answers) == 0:
                async def _delayed_greet():
                    await asyncio.sleep(1.0)
                    logger.info(f"Repeating greeting for candidate {p_identity} upon reconnection")
                    current_sess.greeting_completed = False
                    current_sess.current_state = "GREETING"
                    session.generate_reply()
                asyncio.create_task(_delayed_greet())
    except Exception as e:
        logger.exception(f"Fatal error in VANI entrypoint for room {session_id}: {e}")
        raise


if __name__ == "__main__":
    cli.run_app(server)
