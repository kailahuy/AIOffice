from __future__ import annotations

import re


class CapabilityRegistry:
    """Build a runtime capability map from the existing Agent and Skill catalogs."""

    INTENT_FALLBACK_TERMS = {
        "software_development": ("software", "developer", "engineering", "code", "website", "api", "app"),
        "financial_analysis": ("finance", "financial", "budget", "expense", "cashflow", "accounting", "cost"),
        "data_analysis": ("data", "analytics", "analysis", "excel", "spreadsheet", "dashboard", "statistics", "frequency", "probability", "prediction", "algorithm"),
        "lottery_analysis": ("lottery", "draw", "special", "prize", "history", "results", "frequency", "statistics", "algorithm", "prediction", "minhngoc", "data", "research", "verification"),
        "research": ("research", "market", "competitor", "customer", "trend", "survey"),
        "creative_media": ("video", "image", "design", "creative", "script", "audio", "editing"),
        "writing": ("writing", "content", "document", "report", "proposal", "presentation"),
        "operations_automation": ("automation", "workflow", "process", "operation", "integration"),
        "business_strategy": ("business", "strategy", "marketing", "sales", "revenue", "planning"),
    }

    STOP_WORDS = {
        "the", "and", "for", "with", "from", "that", "this", "your", "please",
        "create", "make", "build", "help", "want", "need", "about", "using",
        "cho", "cua", "mot", "nhung", "hay", "giup", "toi", "tao", "lap",
        "phan", "tich", "thuc", "hien", "yeu", "cau", "can", "va", "voi",
    }

    def __init__(self, agent_runtime, skill_engine, normalizer=None):
        self.agent_runtime = agent_runtime
        self.skill_engine = skill_engine
        self.normalize = normalizer or self._normalize

    @staticmethod
    def _normalize(value: str) -> str:
        import unicodedata

        text = unicodedata.normalize("NFKD", str(value or "").lower())
        text = "".join(char for char in text if not unicodedata.combining(char))
        text = text.replace("đ", "d")
        return re.sub(r"[^a-z0-9_]+", " ", text).strip()

    def snapshot(self, request: str, task_understanding: dict, max_relevant_skills: int = 36) -> dict:
        agents = self.agent_runtime.list()
        skills = self.skill_engine.list()
        request_text = self.normalize(request)
        query_terms = {
            token for token in request_text.split()
            if len(token) >= 3 and token not in self.STOP_WORDS
        }

        intents = task_understanding.get("detected_intents", [])
        for intent in intents:
            query_terms.update(self.INTENT_FALLBACK_TERMS.get(intent, ()))

        skill_by_code = {
            item.get("code"): item for item in skills if item.get("code")
        }
        skill_owners = {}
        for agent in agents:
            for code in agent.get("skills", []):
                skill_owners.setdefault(code, []).append(agent.get("code"))

        ranked_skills = []
        for code, skill in skill_by_code.items():
            fields = {
                "code": self.normalize(code),
                "name": self.normalize(skill.get("name", "")),
                "category": self.normalize(skill.get("category", "")),
            }
            searchable = set()
            for value in fields.values():
                searchable.update(
                    token for token in value.split()
                    if len(token) >= 3 and token not in self.STOP_WORDS
                )
            score = len(query_terms & searchable)
            if score:
                ranked_skills.append({
                    "code": code,
                    "name": skill.get("name", code),
                    "category": skill.get("category", "uncategorized"),
                    "available_to": skill_owners.get(code, []),
                    "relevance_score": score,
                })

        ranked_skills.sort(
            key=lambda item: (-item["relevance_score"], item["code"])
        )
        relevant_skills = ranked_skills[:max(1, int(max_relevant_skills))]

        skill_scores = {item["code"]: item["relevance_score"] for item in ranked_skills}
        ranked_agents = []
        for agent in agents:
            owned = [
                code for code in agent.get("skills", [])
                if code in skill_scores
            ]
            score = sum(skill_scores[code] for code in owned)
            if score:
                ranked_agents.append({
                    "code": agent.get("code"),
                    "name": agent.get("name"),
                    "department": agent.get("department"),
                    "role": agent.get("role", ""),
                    "matched_skills": sorted(
                        owned, key=lambda code: (-skill_scores[code], code)
                    )[:5],
                    "relevance_score": score,
                })

        ranked_agents.sort(
            key=lambda item: (-item["relevance_score"], item["code"])
        )

        return {
            "agent_count": len(agents),
            "skill_count": len(skills),
            "relevant_skills": relevant_skills,
            "ranked_agents": ranked_agents[:12],
            "catalog_is_advisory": True,
            "selection_policy": (
                "The Project Manager may select any valid Agent/Skill pair from the full catalog. "
                "Ranked items are suggestions only; do not treat them as a mandatory team."
            ),
        }
