from __future__ import annotations

from typing import Any


class AgentCommunication:
    """Build human-readable briefs for AI-to-AI collaboration.

    Structured objects remain available to the application layer, but prompts
    sent to reasoning models are rendered as natural language. JSON is reserved
    for explicit machine interfaces such as planner output and tool calls.
    """

    @staticmethod
    def _label(value: Any) -> str:
        return " ".join(
            part.capitalize() for part in str(value or "").replace("-", "_").split("_")
        )

    @classmethod
    def render_value(cls, value: Any, depth: int = 0) -> str:
        prefix = "  " * depth
        if isinstance(value, dict):
            rows = []
            for key, item in value.items():
                label = cls._label(key)
                if isinstance(item, (dict, list, tuple)):
                    nested = cls.render_value(item, depth + 1)
                    rows.append(f"{prefix}{label}:\n{nested}" if nested else f"{prefix}{label}: (chưa có)")
                else:
                    rendered = cls.render_value(item, depth + 1)
                    rows.append(f"{prefix}{label}: {rendered}")
            return "\n".join(rows)
        if isinstance(value, (list, tuple)):
            rows = []
            for item in value:
                if isinstance(item, (dict, list, tuple)):
                    nested = cls.render_value(item, depth + 1)
                    rows.append(f"{prefix}-\n{nested}")
                else:
                    rows.append(f"{prefix}- {cls.render_value(item, depth + 1)}")
            return "\n".join(rows)
        if value is None:
            return "Không có thông tin."
        if isinstance(value, bool):
            return "Có" if value else "Không"
        return str(value)

    @classmethod
    def render_context(cls, title: str, value: Any) -> str:
        return f"{title}\n{cls.render_value(value)}"

    @classmethod
    def build_request_analysis_prompt(
        cls,
        request: str,
        language: str = "vi",
        correction_context: dict | None = None,
    ) -> str:
        correction = ""
        if correction_context:
            correction = (
                "\n\nPHẢN HỒI CẦN SỬA TỪ LẦN PHÂN TÍCH TRƯỚC:\n"
                + cls.render_value(correction_context)
                + "\nHãy đọc lại yêu cầu gốc, loại bỏ mọi nội dung không có căn cứ "
                  "và phân tích lại từ đầu. Không kế thừa chủ đề hoặc giả định sai."
            )
        return (
            "Bạn đang đảm nhiệm vai trò Project Manager của AVCO. "
            "Đây là giai đoạn HIỂU YÊU CẦU, chưa phải giai đoạn chọn Agent hoặc Skill.\n\n"
            "YÊU CẦU GỐC CỦA NGƯỜI DÙNG (nguồn sự thật ưu tiên cao nhất):\n"
            f"{request}\n\n"
            "Hãy diễn giải mục tiêu thật sự của người dùng bằng ngôn ngữ của bạn. "
            "Tách biệt rõ những gì người dùng yêu cầu, những điều họ ràng buộc, "
            "những giả định cần thiết và những lựa chọn mặc định do bạn đề xuất. "
            "Không thêm một chủ đề, sản phẩm, lĩnh vực hoặc đầu ra không xuất phát "
            "từ yêu cầu gốc. Tên của kỹ năng, công cụ hoặc tài liệu nội bộ không "
            "được phép làm thay đổi chủ đề người dùng đang yêu cầu.\n\n"
            "Với mỗi đầu ra hoặc ràng buộc được xem là yêu cầu rõ ràng, hãy trích "
            "nguyên văn một đoạn ngắn từ yêu cầu gốc. Không tự tạo câu trích dẫn. "
            "Nếu nội dung là đề xuất chuyên môn của bạn, hãy đặt nó vào assumptions "
            "hoặc default_decisions, không đặt vào yêu cầu bắt buộc. Chỉ hỏi khi "
            "thiếu thông tin khiến công việc không thể tiếp tục một cách hữu ích "
            "hoặc an toàn; còn lại hãy chọn mặc định hợp lý và công bố.\n\n"
            "Trả lời bằng "
            + ("tiếng Việt" if language == "vi" else "ngôn ngữ đã chọn của ứng dụng")
            + " và chỉ trả về một đối tượng JSON hợp lệ theo cấu trúc sau:\n"
            "{\n"
            '  "objective": "mục tiêu thực tế của người dùng",\n'
            '  "requested_deliverables": [{"item": "đầu ra cụ thể", "source_quote": "trích nguyên văn từ yêu cầu"}],\n'
            '  "explicit_constraints": [{"item": "ràng buộc được nói rõ", "source_quote": "trích nguyên văn từ yêu cầu"}],\n'
            '  "assumptions": [{"item": "giả định tạm thời", "reason": "lý do và ảnh hưởng"}],\n'
            '  "default_decisions": [{"item": "lựa chọn chưa được chỉ định", "chosen_value": "mặc định đề xuất", "reason": "lý do"}],\n'
            '  "blocking_questions": ["chỉ câu hỏi thực sự ngăn cản công việc"],\n'
            '  "success_criteria": ["dấu hiệu có thể quan sát để xác nhận kết quả"],\n'
            '  "execution_strategy": "cách tiếp cận tổng quát và phụ thuộc quan trọng"\n'
            "}\n"
            "Không chọn Agent, không chọn Skill, không tìm công cụ và không lập nhóm ở giai đoạn này."
            + correction
        )

    @classmethod
    def build_capability_matching_prompt(
        cls,
        request: str,
        request_analysis: dict,
        agents: list[dict],
        skills: list[dict],
        language: str = "vi",
    ) -> str:
        agent_lines = []
        for agent in agents:
            agent_lines.append(
                f"- {agent.get('code')} | {agent.get('name')} | "
                f"bộ phận: {agent.get('department')} | vai trò: {agent.get('role')} | "
                f"Skill sở hữu: {', '.join(agent.get('skills', []))}"
            )
        skill_lines = [
            f"- {skill.get('code')} | {skill.get('name')} | "
            f"nhóm: {skill.get('category')} | Agent có thể sử dụng: "
            f"{', '.join(skill.get('available_to', []))}"
            for skill in skills
        ]
        analysis_brief = {
            "objective": request_analysis.get("objective"),
            "requested_deliverables": request_analysis.get("requested_deliverables", []),
            "explicit_constraints": request_analysis.get("explicit_constraints", []),
            "execution_strategy": request_analysis.get("execution_strategy", ""),
        }
        return (
            "Bạn đang hỗ trợ Project Manager lựa chọn năng lực cho một dự án đã được "
            "phân tích. Giai đoạn hiểu yêu cầu đã hoàn tất; nhiệm vụ hiện tại chỉ là "
            "đối chiếu công việc cần làm với năng lực thực tế của AVCO.\n\n"
            "YÊU CẦU GỐC:\n"
            f"{request}\n\n"
            "KẾT QUẢ PHÂN TÍCH ĐÃ ĐƯỢC KIỂM TRA:\n"
            f"{cls.render_value(analysis_brief)}\n\n"
            "DANH SÁCH AGENT HIỆN CÓ VÀ CÁC SKILL MỖI AGENT SỞ HỮU:\n"
            + ("\n".join(agent_lines) if agent_lines else "Không có Agent.")
            + "\n\nDANH SÁCH SKILL ĐẦY ĐỦ:\n"
            + ("\n".join(skill_lines) if skill_lines else "Không có Skill.")
            + "\n\n"
            "Hãy đọc nội dung công việc trước, sau đó mới so sánh với danh mục. "
            "Tên Skill chỉ mô tả năng lực có sẵn, không phải yêu cầu của người dùng "
            "và không được làm thay đổi mục tiêu dự án. Chọn những năng lực thực sự "
            "cần thiết; không chọn cả phòng ban chỉ vì có tên phù hợp. Mỗi Skill được "
            "chọn phải thuộc Agent được đề xuất. Nếu một năng lực không tồn tại, nêu "
            "đúng khoảng trống nhưng vẫn đề xuất cách tận dụng Agent gần nhất. "
            "Không tạo mã Agent hoặc Skill mới.\n\n"
            "Chỉ trả về JSON hợp lệ bằng "
            + ("tiếng Việt" if language == "vi" else "ngôn ngữ ứng dụng")
            + " theo cấu trúc:\n"
            "{\n"
            '  "required_capabilities": [{"capability": "năng lực cần có", "candidate_agent_codes": ["mã Agent có thật"], "candidate_skill_codes": ["Skill mà Agent đó sở hữu"]}],\n'
            '  "capability_gaps": ["năng lực hoặc công cụ thực sự chưa có"]\n'
            "}\n"
            "Không lập kế hoạch công việc ở bước này."
        )

    @staticmethod
    def handoff_instruction(next_agent_name: str = "Agent tiếp theo") -> str:
        return (
            "\n\nQUY TẮC BÀN GIAO GIỮA CÁC AI AGENT:\n"
            "Hãy hoàn thành sản phẩm chính trước. Cuối câu trả lời, thêm một mục riêng "
            "có tiêu đề 'BÀN GIAO CHO AGENT TIẾP THEO'. Viết mục này bằng ngôn ngữ tự nhiên, "
            "như một đồng nghiệp đang bàn giao công việc cho "
            + str(next_agent_name or "Agent tiếp theo")
            + ". Nêu rõ: (1) bạn đã hoàn thành những gì; (2) các quyết định và lý do; "
            "(3) dữ liệu, bằng chứng hoặc tệp đã thực sự tạo/kiểm tra; "
            "(4) giả định và vấn đề chưa giải quyết; (5) việc cụ thể người nhận cần tiếp tục. "
            "Không tuyên bố công cụ đã chạy nếu không có kết quả công cụ xác nhận. "
            "Giữ lại thông tin quan trọng, không chỉ viết một câu tóm tắt."
        )
