from app.core.catalog import skills

class SkillEngine:
    def __init__(self):
        self._skills = {s["code"]: s for s in skills()}

    def list(self):
        return list(self._skills.values())

    def get(self, code):
        if code not in self._skills:
            raise KeyError(f"Unknown skill: {code}")
        return self._skills[code]

    async def execute(self, code, input_data, model_router, provider="auto", system=None):
        skill = self.get(code)
        prompt = (
            f"Execute this skill: {skill['name']}\n"
            f"Instructions: {skill['instructions']}\n"
            f"Input data: {input_data}\n"
            "Return a useful, structured result. Do not claim to have used external tools."
        )
        return await model_router.generate(
            prompt, provider=provider,
            system=system or "You are a reliable specialist skill inside AVCO."
        )
