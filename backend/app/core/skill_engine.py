from app.core.agent_communication import AgentCommunication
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
        self._skills = {}
        self.refresh()

    def refresh(self):
        """Reload Skill YAML so a running API cannot keep a stale in-memory catalog."""
        self._skills = {
            item["code"]: item
            for item in skills()
            if isinstance(item, dict) and item.get("code")
        }
        return self.list()

    def list(self):
        return list(self._skills.values())

    def get(self, code):
        if code not in self._skills:
            raise KeyError(f"Unknown skill: {code}")
        return self._skills[code]

    @staticmethod
    def _natural_language_input(input_data):
        if isinstance(input_data, str):
            return input_data
        return AgentCommunication.render_value(input_data)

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
        natural_language_context = self._natural_language_input(input_data)
        prompt = (
            "Bạn đang thực hiện một nhiệm vụ chuyên môn trong AVCO. "
            "Hãy đọc toàn bộ bản giao việc như một brief công việc do đồng nghiệp "
            "chuyển cho bạn; không coi tên Skill là chủ đề của dự án. Yêu cầu gốc "
            "của người dùng và mục tiêu dự án luôn là nguồn sự thật ưu tiên cao nhất.\n\n"
            f"NĂNG LỰC HỖ TRỢ ĐƯỢC GIAO: {skill['name']}\n"
            f"HƯỚNG DẪN ÁP DỤNG NĂNG LỰC:\n{skill['instructions']}\n\n"
            "BỐI CẢNH VÀ BẢN GIAO VIỆC:\n"
            f"{natural_language_context}\n\n"
            "Hãy thực hiện đúng phần việc được giao, sử dụng đầu vào và kết quả bàn "
            "giao từ Agent trước, không tự mở rộng sang một dự án khác. Nếu có dữ liệu "
            "mâu thuẫn, hãy chỉ ra thay vì tự bịa cách giải quyết. Đầu ra phải đủ cụ thể "
            "để Agent tiếp theo có thể sử dụng. Chỉ dùng JSON khi bản giao việc nêu rõ "
            "một giao thức hoặc schema máy đọc được; các nội dung còn lại viết bằng "
            "ngôn ngữ tự nhiên rõ ràng.\n\n"
            f"{EVIDENCE_POLICY}"
        )
        system_prompt = system or (
            "You are a reliable specialist colleague inside AVCO. "
            "Understand the project brief before applying your assigned skill."
        )
        system_prompt = (
            f"{system_prompt}\n\n"
            "AI-TO-AI COMMUNICATION STANDARD: Treat the task as a natural-language "
            "handoff from a colleague. Preserve the original user goal, explain your "
            "reasoning in the deliverable, and prepare a useful handoff for the next Agent.\n\n"
            f"{EVIDENCE_POLICY}"
        )

        return await model_router.generate(
            prompt,
            provider=provider,
            system=system_prompt,
            json_mode=json_mode
        )
