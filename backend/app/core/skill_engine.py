from app.core.catalog import skills


EVIDENCE_POLICY = """
Evidence and claim integrity policy:
- Separate information into VERIFIED, ASSUMPTION, PROPOSED, and NEEDS_EVIDENCE.
- VERIFIED: explicitly provided by the user or supported by evidence included in the task input.
- ASSUMPTION: a temporary premise used to continue work; label it clearly and explain its impact.
- PROPOSED: a recommendation, target, KPI, creative claim, or strategy suggested by the Agent, not an established fact.
- NEEDS_EVIDENCE: a factual, product, legal, licensing, health, environmental, performance, or market claim that cannot be confirmed from the supplied input.
- Never turn assumptions, proposals, or missing information into factual statements.
- Never claim research, browsing, testing, approval, licensing, or external actions occurred unless their evidence is present in the input.
- When verified tool results or opened source pages are included in the task input, Agents may state that those specific results were retrieved; distinguish search snippets from opened page content.
- For public-facing content, include a short "Claims to verify before publication" section when any material claim is NEEDS_EVIDENCE.
"""


class SkillEngine:
    def __init__(self):
        self._skills = {s["code"]: s for s in skills()}

    def list(self):
        return list(self._skills.values())

    def get(self, code):
        if code not in self._skills:
            raise KeyError(f"Unknown skill: {code}")
        return self._skills[code]

    async def execute(
        self,
        code,
        input_data,
        model_router,
        provider="auto",
        system=None,
        json_mode=False
    ):
        skill = self.get(code)
        prompt = (
            f"Execute this skill: {skill['name']}\n"
            f"Instructions: {skill['instructions']}\n"
            f"Input data: {input_data}\n"
            "Return a useful, structured result. Do not claim to have used tools unless their results are included in the input.\n"
            f"{EVIDENCE_POLICY}"
        )
        system_prompt = system or "You are a reliable specialist skill inside AVCO."
        system_prompt = f"{system_prompt}\n\n{EVIDENCE_POLICY}"

        return await model_router.generate(
            prompt,
            provider=provider,
            system=system_prompt,
            json_mode=json_mode
        )
