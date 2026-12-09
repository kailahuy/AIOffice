from __future__ import annotations


class CapabilityRegistry:
    """Expose the complete runtime Agent/Skill catalog to the reasoning model.

    This registry is intentionally descriptive, not a router. It does not
    classify requests, score token overlap, or decide which Agent should work.
    The Project Manager LLM compares the user's goal with every available
    capability and creates the task-specific team.
    """

    def __init__(self, agent_runtime, skill_engine, normalizer=None):
        self.agent_runtime = agent_runtime
        self.skill_engine = skill_engine
        self.normalize = normalizer or (lambda value: str(value or "").lower())

    def snapshot(self, request: str = "", task_understanding: dict | None = None,
                 max_relevant_skills: int | None = None) -> dict:
        skills = self.skill_engine.refresh()
        agents = self.agent_runtime.refresh(skills)

        skill_owners: dict[str, list[str]] = {}
        for agent in agents:
            for code in agent.get("skills", []):
                skill_owners.setdefault(code, []).append(agent.get("code", ""))

        # Include every Skill. Keep this manifest compact: the full instructions
        # are loaded only when a selected Agent executes that Skill.
        skill_catalog = []
        for skill in sorted(skills, key=lambda item: item.get("code", "")):
            code = skill.get("code")
            if not code:
                continue
            skill_catalog.append({
                "code": code,
                "name": skill.get("name", code),
                "category": skill.get("category", "uncategorized"),
                "available_to": skill_owners.get(code, []),
                "ownership_basis": self.agent_runtime.skill_ownership_basis(code),
                "summary": str(skill.get("instructions") or "")[:140],
            })

        available_skill_catalog = [
            item for item in skill_catalog if item.get("available_to")
        ]
        orphan_skill_catalog = [
            item for item in skill_catalog if not item.get("available_to")
        ]

        agent_catalog = []
        for agent in sorted(agents, key=lambda item: item.get("code", "")):
            agent_catalog.append({
                "code": agent.get("code"),
                "name": agent.get("name"),
                "department": agent.get("department"),
                "role": agent.get("role", ""),
                "skills": list(agent.get("skills", [])),
            })

        # Compatibility aliases for existing API/UI consumers. These are
        # complete lists, not relevance-ranked recommendations.
        compatibility_agents = [{
            **item,
            "matched_skills": list(item["skills"]),
            "relevance_score": 0,
        } for item in agent_catalog]

        return {
            "agent_count": len(agent_catalog),
            "skill_count": len(skill_catalog),
            "relevant_skills": skill_catalog,
            "available_skills": available_skill_catalog,
            "orphan_skills": orphan_skill_catalog,
            "orphan_skill_codes": [item["code"] for item in orphan_skill_catalog],
            "selectable_skill_count": len(available_skill_catalog),
            "orphan_skill_count": len(orphan_skill_catalog),
            "skill_ownership_diagnostics": self.agent_runtime.skill_ownership_diagnostics(),
            "ranked_agents": compatibility_agents,
            "all_agents": agent_catalog,
            "all_skills": skill_catalog,
            "catalog_is_complete": True,
            "catalog_is_advisory": True,
            "selection_policy": (
                "This is the complete capability catalog, not a keyword ranking. "
                "The Project Manager LLM must semantically compare the user's desired "
                "outcome with all Agent roles and Skill names. Select only Skills owned "
                "by the assigned Agent. Do not create a fixed team or workflow based "
                "on the subject area. Load full Skill instructions only at execution."
            ),
        }
