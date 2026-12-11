import unittest

from app.core.agent_runtime import AgentRuntime
from app.core.capability_registry import CapabilityRegistry
from app.core.orchestrator import Orchestrator
from app.core.skill_engine import SkillEngine
from app.core.task_understanding import TaskUnderstanding


class TaskUnderstandingTests(unittest.TestCase):
    def setUp(self):
        self.analyzer = TaskUnderstanding()

    def test_unfamiliar_requests_are_not_preclassified_by_keyword_tables(self):
        requests = [
            "Tạo website bán hàng có đăng nhập và quản lý đơn hàng.",
            "Phân tích chi tiêu gia đình trong 12 tháng.",
            "Tạo video giới thiệu sản phẩm.",
            "Thiết kế ứng dụng iOS quản lý tài chính cá nhân.",
            "Hãy giúp tôi giải quyết một vấn đề hoàn toàn mới.",
        ]

        for request in requests:
            with self.subTest(request=request):
                result = self.analyzer.analyze(request)
                self.assertEqual(result["primary_intent"], "not_preclassified")
                self.assertEqual(result["detected_intents"], [])
                self.assertEqual(
                    result["classification_method"],
                    "project_manager_llm",
                )
                self.assertTrue(result["planner_guidance"])

    def test_request_understanding_guidance_isolated_from_capability_catalog(self):
        result = self.analyzer.analyze(
            "Build a software product with documentation and acceptance tests."
        )
        guidance = " ".join(result["planner_guidance"]).lower()

        self.assertIn("goal", guidance)
        self.assertIn("deliverables", guidance)
        self.assertIn("constraints", guidance)
        self.assertIn("separate semantic capability-matching stage", guidance)
        self.assertIn("do not include the capability catalog", guidance)
        self.assertNotIn("complete capability catalog", guidance)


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

    def test_registry_exposes_every_live_agent_and_skill(self):
        result = self.registry.snapshot(
            "Create a new type of application AVCO has never handled.",
            self.analyzer.analyze("Create a new type of application."),
        )

        valid_agent_codes = {agent["code"] for agent in self.agents.list()}
        valid_skill_codes = {skill["code"] for skill in self.skills.list()}

        self.assertEqual(result["agent_count"], len(valid_agent_codes))
        self.assertEqual(result["skill_count"], len(valid_skill_codes))
        self.assertEqual(
            {item["code"] for item in result["all_agents"]},
            valid_agent_codes,
        )
        self.assertEqual(
            {item["code"] for item in result["all_skills"]},
            valid_skill_codes,
        )
        self.assertTrue(result["catalog_is_complete"])
        self.assertTrue(result["catalog_is_advisory"])
        self.assertEqual(result["orphan_skill_count"], 0)
        self.assertEqual(result["selectable_skill_count"], result["skill_count"])

        for skill in result["all_skills"]:
            self.assertTrue(skill["available_to"])
            self.assertTrue(set(skill["available_to"]).issubset(valid_agent_codes))

    def test_ownerless_skills_are_reported_but_never_selectable(self):
        result = self.registry.snapshot(
            "Create an iOS personal finance application.",
            self.analyzer.analyze("Create an iOS personal finance application."),
        )

        selectable = result["available_skills"]
        orphans = result["orphan_skills"]
        selectable_codes = {item["code"] for item in selectable}
        orphan_codes = {item["code"] for item in orphans}
        valid_agent_codes = {item["code"] for item in self.agents.list()}

        self.assertEqual(result["selectable_skill_count"], len(selectable))
        self.assertEqual(result["orphan_skill_count"], len(orphans))
        self.assertEqual(result["orphan_skill_count"], 0)
        self.assertEqual(set(result["orphan_skill_codes"]), orphan_codes)
        self.assertFalse(selectable_codes & orphan_codes)
        self.assertTrue(all(item["available_to"] for item in selectable))
        self.assertTrue(all(
            set(item["available_to"]).issubset(valid_agent_codes)
            for item in selectable
        ))

    def test_explicit_and_category_routed_skill_ownership_are_auditable(self):
        result = self.registry.snapshot("Create an iOS app.")
        by_code = {item["code"]: item for item in result["all_skills"]}

        self.assertIn("executive_06", by_code["scope_definition"]["available_to"])
        self.assertEqual(
            by_code["scope_definition"]["ownership_basis"],
            "EXPLICIT_AGENT_CONFIG",
        )
        self.assertIn("research_08", by_code["ios_app_implementation"]["available_to"])
        self.assertEqual(
            by_code["ios_app_implementation"]["ownership_basis"],
            "EXPLICIT_AGENT_CONFIG",
        )
        self.assertEqual(
            by_code["data_visualization"]["available_to"],
            ["research_08"],
        )
        self.assertEqual(
            by_code["data_visualization"]["ownership_basis"],
            "EXPLICIT_AGENT_CONFIG",
        )
        self.assertEqual(
            by_code["integration_test_plan"]["available_to"],
            ["quality_01"],
        )
        self.assertEqual(
            by_code["integration_test_plan"]["ownership_basis"],
            "EXPLICIT_AGENT_CONFIG",
        )
        self.assertIn("research_07", by_code["typescript_function_spec"]["available_to"])
        self.assertEqual(
            by_code["typescript_function_spec"]["ownership_basis"],
            "CATEGORY_ROUTED",
        )
        self.assertEqual(
            result["skill_ownership_diagnostics"]["unassigned_skill_count"],
            0,
        )

    def test_capability_snapshot_is_independent_of_request_topic(self):
        video = self.registry.snapshot("Create a short product video.")
        finance = self.registry.snapshot(
            "Create an iOS personal finance application."
        )

        self.assertEqual(
            [item["code"] for item in video["all_agents"]],
            [item["code"] for item in finance["all_agents"]],
        )
        self.assertEqual(
            [item["code"] for item in video["all_skills"]],
            [item["code"] for item in finance["all_skills"]],
        )

    def test_fallback_plan_uses_only_a_neutral_generalist(self):
        orchestrator = Orchestrator(model_router=None)
        plan = orchestrator._fallback_plan(
            "Create an iOS personal finance application with detailed documentation.",
            max_steps=5,
        )

        self.assertEqual(len(plan), 1)
        agent = orchestrator.agents.get(plan[0]["agent_code"])
        self.assertEqual(agent["role"], "project_manager")
        self.assertIn(plan[0]["skill_code"], agent["skills"])
        self.assertEqual(plan[0]["skill_code"], "task_decomposition")


if __name__ == "__main__":
    unittest.main()
