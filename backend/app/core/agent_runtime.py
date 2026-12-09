from app.core.catalog import agents, skills


class AgentRuntime:
    """Load the 48-Agent roster and resolve Skills through explicit/category ownership."""

    CATEGORY_AGENT_OWNERS = {
        "business_planning": tuple(f"executive_{index:02d}" for index in range(1, 9)),
        "research_analysis": tuple(f"research_{index:02d}" for index in range(1, 9)),
        "marketing_seo": tuple(f"marketing_{index:02d}" for index in range(1, 9)),
        "design_branding": (
            "creative_01", "creative_02", "creative_05", "creative_07", "creative_08",
            "production_02",
        ),
        "video_production": tuple(f"production_{index:02d}" for index in range(1, 9)),
        "qa_security": tuple(f"quality_{index:02d}" for index in range(1, 9)),
        "programming_automation": (
            "research_07", "research_08", "quality_07", "quality_08",
        ),
        "content_copywriting": (
            "creative_01", "creative_02", "creative_03", "creative_04", "creative_05",
            "marketing_01", "marketing_02",
        ),
        "image_generation": (
            "production_02", "production_03", "creative_07", "creative_08",
        ),
        "communication_productivity": (
            "executive_03", "executive_04", "executive_08", "research_08",
        ),
    }

    def __init__(self):
        self._agents = {}
        self._explicit_skill_owners = {}
        self._inferred_skill_owners = {}
        self._ownership_diagnostics = {}
        self.refresh()

    def refresh(self, skill_catalog=None):
        """Reload YAML and attach category-routed Skills that had no explicit owner."""
        catalog = skill_catalog if skill_catalog is not None else skills()
        loaded_agents = agents()
        self._agents = {
            item["code"]: {**item, "skills": list(item.get("skills", []))}
            for item in loaded_agents
            if isinstance(item, dict) and item.get("code")
        }

        explicit_owners = {}
        for agent in self._agents.values():
            for skill_code in agent.get("skills", []):
                explicit_owners.setdefault(skill_code, []).append(agent["code"])

        inferred_owners = {}
        unassigned = []
        for skill in catalog:
            if not isinstance(skill, dict):
                continue
            skill_code = str(skill.get("code") or "").strip()
            category = str(skill.get("category") or "").strip()
            if not skill_code or explicit_owners.get(skill_code):
                continue

            candidate_codes = self.CATEGORY_AGENT_OWNERS.get(category, ())
            eligible = [code for code in candidate_codes if code in self._agents]
            if not eligible:
                unassigned.append({
                    "skill_code": skill_code,
                    "category": category or "uncategorized",
                })
                continue

            for agent_code in eligible:
                owned = self._agents[agent_code].setdefault("skills", [])
                if skill_code not in owned:
                    owned.append(skill_code)
            inferred_owners[skill_code] = eligible

        self._explicit_skill_owners = explicit_owners
        self._inferred_skill_owners = inferred_owners
        self._ownership_diagnostics = {
            "agent_count": len(self._agents),
            "skill_count": len(catalog),
            "explicitly_owned_skill_count": len(explicit_owners),
            "category_routed_skill_count": len(inferred_owners),
            "unassigned_skill_count": len(unassigned),
            "unassigned_skills": unassigned,
            "ownership_policy": (
                "Explicit Agent YAML assignments take precedence. Skills without an "
                "explicit owner are offered only to the specialist Agent pool for their "
                "declared category. Unknown categories remain unassigned."
            ),
        }
        return self.list()

    def list(self):
        return list(self._agents.values())

    def get(self, code):
        if code not in self._agents:
            raise KeyError(f"Unknown agent: {code}")
        return self._agents[code]

    def skill_ownership_basis(self, skill_code):
        if self._explicit_skill_owners.get(skill_code):
            return "EXPLICIT_AGENT_CONFIG"
        if self._inferred_skill_owners.get(skill_code):
            return "CATEGORY_ROUTED"
        return "UNASSIGNED"

    def skill_ownership_diagnostics(self):
        return dict(self._ownership_diagnostics)

    def choose(self, request: str):
        """Return a neutral generalist fallback; normal routing belongs to the LLM.

        Kept for backwards compatibility. Request text is deliberately ignored:
        semantic task-to-capability matching is performed by the Project Manager.
        """
        project_managers = [
            agent for agent in self._agents.values()
            if agent.get("role") == "project_manager"
        ]
        if project_managers:
            return sorted(project_managers, key=lambda item: item["code"])[0]

        executives = [
            agent for agent in self._agents.values()
            if agent.get("role") == "ai_ceo"
        ]
        if executives:
            return sorted(executives, key=lambda item: item["code"])[0]
        if not self._agents:
            raise RuntimeError("AVCO Agent catalog is empty")
        return sorted(self._agents.values(), key=lambda item: item["code"])[0]
