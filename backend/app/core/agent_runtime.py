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
        text = request.lower()
        department_terms = {
            "executive": ["plan", "project", "task", "schedule", "coordinate", "quản lý", "lập kế hoạch", "phân công"],
            "research": ["research", "market", "competitor", "customer", "nghiên cứu", "thị trường", "đối thủ", "khách hàng"],
            "creative": ["script", "content", "storyboard", "concept", "kịch bản", "nội dung", "ý tưởng", "sáng tạo"],
            "production": ["video", "image", "design", "audio", "render", "dựng phim", "hình ảnh", "thiết kế", "giọng đọc"],
            "marketing": ["marketing", "seo", "ads", "campaign", "quảng cáo", "chiến dịch", "truyền thông"],
            "quality": ["review", "qa", "audit", "check", "kiểm tra", "kiểm duyệt", "đánh giá"]
        }
        ranked = []
        for agent in self._agents.values():
            score = sum(1 for skill in agent.get("skills", []) if any(
                token in text for token in skill.replace("_", " ").split()
            ))
            score += 3 * sum(1 for term in department_terms.get(agent["department"], []) if term in text)
            role = agent["name"].lower()
            score += sum(2 for token in role.split() if len(token) > 3 and token in text)
            ranked.append((score, agent))
        ranked.sort(key=lambda x: (x[0], x[1]["code"]))
        return ranked[-1][1]
