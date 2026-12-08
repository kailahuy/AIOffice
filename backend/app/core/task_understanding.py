from __future__ import annotations

import re
import unicodedata


class TaskUnderstanding:
    """Provide general planning guidance without classifying requests by topic.

    The Project Manager LLM owns semantic understanding of the user's request.
    This class deliberately contains no topic dictionary, keyword score, or
    domain-specific workflow selection.
    """

    @staticmethod
    def normalize(value: str) -> str:
        text = unicodedata.normalize("NFKD", str(value or "").lower())
        text = "".join(char for char in text if not unicodedata.combining(char))
        text = text.replace("đ", "d")
        return re.sub(r"\s+", " ", text).strip()

    def analyze(self, request: str) -> dict:
        """Return neutral guidance; the LLM performs the actual analysis."""
        return {
            "scope": "model_analysis_required",
            "primary_intent": "not_preclassified",
            "detected_intents": [],
            "intent_scores": {},
            "requested_artifacts": [],
            "classification_method": "project_manager_llm",
            "planner_guidance": [
                "Read and understand the complete original request; do not infer its topic from keyword lists.",
                "Infer the user's actual goal, requested deliverables, explicit constraints, exclusions, assumptions and dependencies.",
                "Choose Agents and Skills by their documented capabilities, not by text overlap with the request.",
                "Use the complete capability catalog; do not assume a fixed workflow for any industry or output type.",
                "Choose sensible defaults and proceed unless a genuinely blocking safety or feasibility decision is missing.",
                "When no exact specialist exists, combine the closest general capabilities and disclose the remaining limitation.",
            ],
        }
