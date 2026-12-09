from app.core.catalog import agents


class AgentRuntime:
    def __init__(self):
        self._agents = {a["code"]: a for a in agents()}

    def list(self):
        return list(self._agents.values())

    def get(self, code):
        if code not in self._agents:
            raise KeyError(f"Unknown agent: {code}")
        return self._agents[code]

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
