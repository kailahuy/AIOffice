import unittest

from app.core.orchestrator import Orchestrator


class OrchestratorQualityGateTests(unittest.TestCase):
    def setUp(self):
        self.orchestrator = Orchestrator(model_router=None)
        self.request = (
            "Lập kế hoạch video quảng cáo cà phê đóng chai dài 30 giây. "
            "Cần nghiên cứu, marketing, kịch bản, sản xuất và kiểm duyệt."
        )

    def test_video_ad_team_is_enforced(self):
        plan, source = self.orchestrator._enforce_required_coverage(
            [], self.request, max_steps=5
        )

        self.assertEqual(
            [item["agent_code"] for item in plan],
            [
                "research_01",
                "marketing_01",
                "creative_04",
                "production_01",
                "quality_04"
            ]
        )
        self.assertEqual(
            {self.orchestrator.agents.get(item["agent_code"])["department"]
             for item in plan},
            {"research", "marketing", "creative", "production", "quality"}
        )
        self.assertEqual(source, "project_manager+mandatory_coverage")

    def test_duration_parser_supports_seconds_and_minutes(self):
        self.assertEqual(
            self.orchestrator._extract_duration_seconds("video dài 30 giây"),
            30
        )
        self.assertEqual(
            self.orchestrator._extract_duration_seconds("duration: 2 minutes"),
            120
        )
        self.assertEqual(
            self.orchestrator._extract_duration_seconds("a 30-second commercial"),
            30
        )

    def test_quality_gate_blocks_wrong_duration(self):
        tasks = [
            {
                "agent": {"code": "creative_04", "department": "creative"},
                "result": "Kịch bản video quảng cáo dài 30 giây."
            },
            {
                "agent": {"code": "production_01", "department": "production"},
                "result": "Timeline video có tổng thời lượng 60 seconds."
            },
            {
                "agent": {"code": "quality_04", "department": "quality"},
                "result": (
                    '{"decision":"PASS","blocking_issues":[],"checks":[]}'
                )
            }
        ]

        gate = self.orchestrator._evaluate_quality_gate(
            self.request,
            tasks,
            list(self.orchestrator.VIDEO_AD_STEPS)
        )

        self.assertFalse(gate["approved"])
        self.assertEqual(gate["status"], "REVIEW_REQUIRED")
        self.assertTrue(
            any("60" in issue and "30" in issue
                for issue in gate["blocking_issues"])
        )

    def test_quality_gate_approves_matching_duration(self):
        tasks = [
            {
                "agent": {"code": "research_01", "department": "research"},
                "result": "Chỉ nêu giả định; số liệu cần được xác minh."
            },
            {
                "agent": {"code": "marketing_01", "department": "marketing"},
                "result": "Đề xuất thông điệp tiện lợi; chưa khẳng định thành phần."
            },
            {
                "agent": {"code": "creative_04", "department": "creative"},
                "result": "Kịch bản quảng cáo video 30 giây."
            },
            {
                "agent": {"code": "production_01", "department": "production"},
                "result": "Timeline gồm các cảnh, tổng cộng 30 seconds."
            },
            {
                "agent": {"code": "quality_04", "department": "quality"},
                "result": (
                    '{"decision":"PASS","blocking_issues":[],"checks":'
                    '[{"name":"duration","status":"PASS","detail":"30 seconds"}]}'
                )
            }
        ]

        gate = self.orchestrator._evaluate_quality_gate(
            self.request,
            tasks,
            list(self.orchestrator.VIDEO_AD_STEPS),
            final_result="Kết quả cuối: video 30 giây."
        )

        self.assertTrue(gate["approved"])
        self.assertEqual(gate["status"], "APPROVED")


    def test_duration_parser_returns_all_values_for_consistency_checks(self):
        self.assertEqual(
            self.orchestrator._extract_all_durations_seconds(
                "Kịch bản 30 giây nhưng timeline 60 seconds."
            ),
            [30, 60]
        )

    def test_generic_project_also_gets_quality_gate_last(self):
        generic_request = "Viết một bản mô tả sản phẩm ngắn."
        plan = [{
            "agent_code": "creative_03",
            "skill_code": "product_description",
            "title": "Product description",
            "instruction": "Write a product description."
        }]

        result = self.orchestrator._ensure_quality_gate(
            plan, generic_request, max_steps=5
        )

        self.assertEqual(len(result), 2)
        self.assertEqual(result[-1]["agent_code"], "quality_04")
        self.assertEqual(result[-1]["skill_code"], "output_validation")

    def test_invalid_quality_json_does_not_pass(self):
        tasks = [
            {
                "agent": {"code": "creative_04", "department": "creative"},
                "result": "Kịch bản video quảng cáo dài 30 giây."
            },
            {
                "agent": {"code": "production_01", "department": "production"},
                "result": "Timeline tổng cộng 30 giây."
            },
            {
                "agent": {"code": "quality_04", "department": "quality"},
                "result": "Looks good. Approved!"
            }
        ]

        gate = self.orchestrator._evaluate_quality_gate(
            self.request,
            tasks,
            list(self.orchestrator.VIDEO_AD_STEPS)
        )

        self.assertFalse(gate["approved"])
        self.assertEqual(gate["qa_decision"], "INVALID")


if __name__ == "__main__":
    unittest.main()
