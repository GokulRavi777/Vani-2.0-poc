"""Repository adapter for retrieving skill/subskill prompt configuration."""

import asyncio
from typing import Any, Dict, List, Optional
from vani.mcp.skill_prompt_repo import get_skill_prompt_from_db, list_skills_from_db


class SkillPromptRepository:
    """Decoupled repository wrapper for MotherSkill/SubSkill prompt lookup."""

    @staticmethod
    def get_prompt_config(
        skill: str,
        sub_skill: Optional[str] = None,
        sub_skill_index: int = 0,
    ) -> Optional[Dict[str, Any]]:
        return get_skill_prompt_from_db(
            skill,
            sub_skill_name=sub_skill,
            sub_skill_index=sub_skill_index,
        )

    @staticmethod
    async def aget_prompt_config(
        skill: str,
        sub_skill: Optional[str] = None,
        sub_skill_index: int = 0,
    ) -> Optional[Dict[str, Any]]:
        return await asyncio.to_thread(
            get_skill_prompt_from_db,
            skill,
            sub_skill_name=sub_skill,
            sub_skill_index=sub_skill_index,
        )

    @staticmethod
    def list_skills() -> List[Dict[str, Any]]:
        return list_skills_from_db()
