import json
import logging
import os
from typing import Dict, Any, List, Optional
from langchain_core.tools import tool
from vani.mcp.server import (
    list_available_skills as _list_skills,
    get_skill_details as _get_details,
    get_skill_few_shot_prompt as _get_skill_prompt,
    select_interview_skill as _select_skill,
    get_next_question as _get_question,
    aget_next_question as _aget_question,
    aget_planned_question as _aget_planned_question,
    aget_coding_question as _aget_coding_question,
    save_interview_response as _save_response,
)

logger = logging.getLogger("vani.mcp.client")
CODING_PLATFORM_MCP_URL = os.getenv("CODING_PLATFORM_MCP_URL", "http://localhost:8100/mcp")


async def _invoke_coding_platform_mcp(tool_name: str, args: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """Invokes a tool on the standalone Coding Platform MCP server via langchain-mcp-adapters."""
    try:
        from langchain_mcp_adapters.client import MultiServerMCPClient

        client = MultiServerMCPClient(
            {
                "coding_platform": {
                    "transport": "streamable_http",
                    "url": CODING_PLATFORM_MCP_URL,
                }
            }
        )
        tools = {t.name: t for t in await client.get_tools()}
        if tool_name not in tools:
            logger.warning(f"Tool '{tool_name}' not found on Coding Platform MCP ({CODING_PLATFORM_MCP_URL}).")
            return None
        raw = await tools[tool_name].ainvoke(args)
        if isinstance(raw, str):
            return json.loads(raw)
        if isinstance(raw, list) and raw and isinstance(raw[0], dict) and "text" in raw[0]:
            return json.loads(raw[0]["text"])
        if isinstance(raw, dict):
            return raw
    except Exception as exc:
        logger.warning(f"Coding Platform MCP call '{tool_name}' failed: {exc}")
    return None

@tool
def list_available_skills_tool() -> Dict[str, Any]:
    """List all supported technical interview skills with descriptions."""
    return _list_skills()

@tool
def get_skill_details_tool(skill: str) -> Dict[str, Any]:
    """Retrieve syllabus topics and metadata for a specific technical skill."""
    return _get_details(skill)

@tool
def get_skill_few_shot_prompt_tool(skill: str, sub_skill: Optional[str] = None) -> Dict[str, Any]:
    """Fetch the system prompt and few-shot question generation prompt for a mother skill or sub-skill from DB."""
    return _get_skill_prompt(skill, sub_skill=sub_skill)

@tool
def select_interview_skill_tool(session_id: str, skill: str) -> Dict[str, Any]:
    """Select the active technical skill for the interview session."""
    return _select_skill(session_id, skill)

@tool
def get_next_question_tool(session_id: str, skill: Optional[str] = None) -> Dict[str, Any]:
    """Retrieve the next suitable primary technical question for the candidate."""
    return _get_question(session_id, skill)

@tool
def save_interview_response_tool(
    session_id: str,
    question_id: str,
    answer_text: str,
    concepts_identified: Optional[List[str]] = None,
    missing_concepts: Optional[List[str]] = None,
) -> Dict[str, Any]:
    """Record candidate answer and detected technical concepts in session memory."""
    return _save_response(session_id, question_id, answer_text, concepts_identified, missing_concepts)

VANI_MCP_TOOLS = [
    list_available_skills_tool,
    get_skill_details_tool,
    get_skill_few_shot_prompt_tool,
    select_interview_skill_tool,
    get_next_question_tool,
    save_interview_response_tool,
]

# Direct programmatic access
class MCPClient:
    @staticmethod
    def list_available_skills() -> Dict[str, Any]:
        return _list_skills()

    @staticmethod
    def get_skill_details(skill: str) -> Dict[str, Any]:
        return _get_details(skill)

    @staticmethod
    def get_skill_few_shot_prompt(skill: str, sub_skill: Optional[str] = None) -> Dict[str, Any]:
        return _get_skill_prompt(skill, sub_skill=sub_skill)

    @staticmethod
    def select_interview_skill(session_id: str, skill: str) -> Dict[str, Any]:
        return _select_skill(session_id, skill)

    @staticmethod
    def get_next_question(session_id: str, skill: Optional[str] = None, sub_skill: Optional[str] = None) -> Dict[str, Any]:
        return _get_question(session_id, skill, sub_skill=sub_skill)

    @staticmethod
    async def aget_next_question(session_id: str, skill: Optional[str] = None, sub_skill: Optional[str] = None) -> Dict[str, Any]:
        return await _aget_question(session_id, skill, sub_skill=sub_skill)

    @staticmethod
    async def aget_planned_question(
        session_id: str,
        skill: Optional[str] = None,
        sub_skill: Optional[str] = None,
        allowed_flavors: Optional[List[Any]] = None,
        is_final_coding_slot: bool = False,
    ) -> Dict[str, Any]:
        return await _aget_planned_question(
            session_id,
            skill=skill,
            sub_skill=sub_skill,
            allowed_flavors=allowed_flavors,
            is_final_coding_slot=is_final_coding_slot,
        )

    @staticmethod
    async def aget_coding_question(
        session_id: str,
        skill: Optional[str] = None,
        sub_skill: Optional[str] = None,
        candidate_id: str = "candidate",
    ) -> Dict[str, Any]:
        mcp_res = await _invoke_coding_platform_mcp(
            "create_coding_session",
            {
                "vani_session_id": session_id,
                "candidate_id": candidate_id,
                "skill": skill or "Python",
                "sub_skill": sub_skill,
                "difficulty": "medium",
                "time_window_seconds": 300,
            },
        )
        if mcp_res and mcp_res.get("status") == "success":
            return {
                "status": "success",
                "question": {
                    "id": mcp_res["question_id"],
                    "question_text": mcp_res["spoken_prompt"],
                    "topic": skill or "Python",
                    "expected_concepts": ["Correctness", "Edge Cases", "Time & Space Complexity"],
                    "coding_payload": {
                        "problem_title": mcp_res["problem_title"],
                        "workspace_url": mcp_res["workspace_url"],
                        "challenge_token": mcp_res["challenge_token"],
                        "language": mcp_res.get("language", "python"),
                        "time_limit_seconds": mcp_res.get("time_limit_seconds", 5.0),
                        "memory_limit_mb": mcp_res.get("memory_limit_mb", 128),
                    },
                },
            }
        return await _aget_coding_question(session_id, skill, sub_skill=sub_skill)

    @staticmethod
    async def aget_coding_submission_result(challenge_token: str) -> Optional[Dict[str, Any]]:
        return await _invoke_coding_platform_mcp(
            "get_submission_result",
            {"challenge_token": challenge_token},
        )

    @staticmethod
    def save_interview_response(
        session_id: str,
        question_id: str,
        answer_text: str,
        concepts_identified: Optional[List[str]] = None,
        missing_concepts: Optional[List[str]] = None,
    ) -> Dict[str, Any]:
        return _save_response(session_id, question_id, answer_text, concepts_identified, missing_concepts)

mcp_client = MCPClient()
