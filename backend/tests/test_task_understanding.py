import unittest

from app.core.agent_runtime import AgentRuntime
from app.core.capability_registry import CapabilityRegistry
from app.core.skill_engine import SkillEngine
from app.core.task_understanding import TaskUnderstanding


class TaskUnderstandingTests(unittest.TestCase):
    def setUp(self):
        self.analyzer = TaskUnderstanding()

    def test_website_request_is_classified_as_software_development(self):
        result = self.analyzer.analyze(
            "Tạo một website bán hàng có đăng nhập và quản lý đơn hàng."
        )

        self.assertEqual(result["primary_intent"], "software_development")
        self.assertIn("software_development", result["detected_intents"])
        self.assertIn("website_or_application", result["requested_artifacts"])

    def test_household_expense_request_is_classified_as_financial_analysis(self):
        result = self.analyzer.analyze(
            "Phân tích chi tiêu gia đình trong 12 tháng và đề xuất ngân sách."
        )

        self.assertEqual(result["primary_intent"], "financial_analysis")
        self.assertIn("financial_analysis_report", result["requested_artifacts"])

    def test_combined_request_can_have_multiple_domains(self):
        result = self.analyzer.analyze(
            "Tạo website quản lý chi tiêu gia đình và dashboard thống kê."
        )

        self.assertEqual(result["scope"], "multi_domain")
        self.assertIn("software_development", result["detected_intents"])
        self.assertIn("financial_analysis", result["detected_intents"])
        self.assertIn("data_analysis", result["detected_intents"])

    def test_video_is_one_capability_not_the_default_for_unknown_tasks(self):
        video = self.analyzer.analyze("Tạo video giới thiệu sản phẩm.")
        unknown = self.analyzer.analyze("Hãy giúp tôi giải quyết việc này.")

        self.assertEqual(video["primary_intent"], "creative_media")
        self.assertEqual(unknown["primary_intent"], "general")
        self.assertNotIn("creative_media", unknown["detected_intents"])

    def test_southern_lottery_request_is_classified_as_analysis_and_research(self):
        request = (
            "Phân tích xổ số kiến thiết miền Nam từ Minh Ngọc, liệt kê các đài "
            "và dùng thuật toán thống kê để dự đoán giải đặc biệt kỳ tiếp theo."
        )
        result = self.analyzer.analyze(request)

        self.assertEqual(result["primary_intent"], "lottery_analysis")
        self.assertIn("lottery_analysis", result["detected_intents"])
        self.assertIn("data_analysis", result["detected_intents"])
        self.assertIn("lottery_analysis_report", result["requested_artifacts"])

    def test_accented_and_unaccented_vietnamese_are_equivalent(self):
        accented = self.analyzer.analyze("Phân tích chi tiêu gia đình.")
        unaccented = self.analyzer.analyze("Phan tich chi tieu gia dinh.")

        self.assertEqual(
            accented["primary_intent"],
            unaccented["primary_intent"],
        )


class CapabilityRegistryTests(unittest.TestCase):
    def setUp(self):
        self.agents = AgentRuntime()
        self.skills = SkillEngine()
        self.analyzer = TaskUnderstanding()
        self.registry = CapabilityRegistry(
            self.agents,
            self.skills,
            normalizer=self.analyzer.normalize,
        )

    def test_registry_is_built_from_live_catalogs(self):
        analysis = self.analyzer.analyze(
            "Tạo website quản lý chi tiêu gia đình."
        )
        result = self.registry.snapshot(
            "Tạo website quản lý chi tiêu gia đình.",
            analysis,
        )

        self.assertEqual(result["agent_count"], len(self.agents.list()))
        self.assertEqual(result["skill_count"], len(self.skills.list()))
        self.assertTrue(result["catalog_is_advisory"])

        valid_agent_codes = {agent["code"] for agent in self.agents.list()}
        for candidate in result["ranked_agents"]:
            self.assertIn(candidate["code"], valid_agent_codes)

        for skill in result["relevant_skills"]:
            self.assertIn(skill["code"], {
                item["code"] for item in self.skills.list()
            })
            self.assertTrue(
                set(skill["available_to"]).issubset(valid_agent_codes)
            )

    def test_fallback_planning_candidates_use_owned_skills(self):
        from app.core.orchestrator import Orchestrator

        orchestrator = Orchestrator(model_router=None)
        plan = orchestrator._fallback_plan(
            "Phân tích chi tiêu gia đình và đề xuất ngân sách.",
            max_steps=5,
        )

        self.assertGreaterEqual(len(plan), 1)
        self.assertLessEqual(len(plan), 3)
        for item in plan:
            agent = orchestrator.agents.get(item["agent_code"])
            self.assertIn(item["skill_code"], agent.get("skills", []))
            self.assertTrue(item["instruction"].strip())


if __name__ == "__main__":
    unittest.main()
