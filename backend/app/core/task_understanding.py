from __future__ import annotations

import re
import unicodedata


class TaskUnderstanding:
    """Provide neutral guidance; semantic understanding belongs to the Project Manager.

    This stage must not inspect capability names or classify the request. Agent
    and Skill catalogs are introduced only after a grounded request analysis.
    """

    @staticmethod
    def normalize(value: str) -> str:
        text = unicodedata.normalize("NFKD", str(value or "").lower())
        text = "".join(char for char in text if not unicodedata.combining(char))
        text = text.replace("đ", "d")
        return re.sub(r"\s+", " ", text).strip()

    def analyze(self, request: str) -> dict:
        """Return a small neutral contract for the LLM reasoning stages."""
        return {
            "scope": "model_analysis_required",
            "primary_intent": "not_preclassified",
            "detected_intents": [],
            "intent_scores": {},
            "requested_artifacts": [],
            "classification_method": "project_manager_llm",
            "planner_guidance": [
                "Read and understand the complete original request before considering internal capabilities.",
                "Identify the user's actual goal, requested deliverables, explicit constraints, exclusions, assumptions and dependencies.",
                "Do not infer a topic from keyword dictionaries, Skill names, Agent names or internal templates.",
                "Do not include the capability catalog in the initial request-understanding stage.",
                "After the request is understood and grounded, use a separate semantic capability-matching stage.",
                "Choose sensible defaults and proceed unless a genuinely blocking safety or feasibility decision is missing.",
            ],
        }
