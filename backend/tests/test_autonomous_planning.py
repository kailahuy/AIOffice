import asyncio
import json
import unittest

from app.core.agent_communication import AgentCommunication
from app.core.agent_runtime import AgentRuntime
from app.core.capability_registry import CapabilityRegistry
from app.core.orchestrator import Orchestrator
from app.core.skill_engine import SkillEngine
from app.core.task_understanding import TaskUnderstanding


class AutonomousPlanningFoundationTests(unittest.TestCase):
    def setUp(self):
        self.agents = AgentRuntime()
        self.skills = SkillEngine()
        self.understanding = TaskUnderstanding()
        self.registry = CapabilityRegistry(
            self.agents,
            self.skills,
            normalizer=self.understanding.normalize,
        )

    def test_task_understanding_does_not_classify_new_topics_by_keywords(self):
        request = (
            "Design an iOS app for personal expense management and prepare "
            "the complete requirements documentation."
        )

        result = self.understanding.analyze(request)

        self.assertEqual(result["classification_method"], "project_manager_llm")
        self.assertEqual(result["detected_intents"], [])
        self.assertEqual(result["primary_intent"], "not_preclassified")
        self.assertTrue(result["planner_guidance"])

    def test_capability_registry_exposes_all_agents_and_skills_for_any_request(self):
        request = (
            "Create a new kind of personal finance application that AVCO "
            "has never handled before."
        )

        snapshot = self.registry.snapshot(request, self.understanding.analyze(request))

        self.assertEqual(snapshot["agent_count"], len(self.agents.list()))
        self.assertEqual(snapshot["skill_count"], len(self.skills.list()))
        self.assertEqual(len(snapshot["all_agents"]), len(self.agents.list()))
        self.assertEqual(len(snapshot["all_skills"]), len(self.skills.list()))
        self.assertTrue(snapshot["catalog_is_complete"])
        self.assertIn("not a keyword ranking", snapshot["selection_policy"])

    def test_agent_fallback_is_independent_of_request_subject(self):
        video_agent = self.agents.choose("Create a 30-second product video.")
        finance_agent = self.agents.choose(
            "Build an iOS personal finance application."
        )

        self.assertEqual(video_agent["code"], finance_agent["code"])
        self.assertEqual(video_agent["role"], "project_manager")

    def test_video_plan_is_not_replaced_with_a_fixed_department_template(self):
        orchestrator = Orchestrator(model_router=None)
        proposed = [{
            "agent_code": "production_01",
            "skill_code": "video_timeline",
            "title": "Prepare the timeline",
            "instruction": "Prepare only the requested timeline.",
        }]

        result, source = orchestrator._enforce_required_coverage(
            proposed,
            "Create a product introduction video.",
            max_steps=5,
        )

        self.assertEqual(result, proposed)
        self.assertEqual(source, "project_manager")

    def test_plan_parser_preserves_temporary_task_specialization(self):
        orchestrator = Orchestrator(model_router=None)
        raw = json.dumps({
            "tasks": [{
                "agent_code": "research_01",
                "skill_code": "web_research_brief",
                "title": "Analyze the requested application domain",
                "instruction": "Analyze the user-provided requirements and data model.",
                "task_role": "Personal finance application analyst",
                "specialization_instructions": "Model transactions, budgets, recurring expenses and privacy requirements.",
            }],
        })

        plan = orchestrator._parse_plan(raw, max_steps=5)

        self.assertEqual(len(plan), 1)
        self.assertEqual(
            plan[0]["task_role"],
            "Personal finance application analyst",
        )
        self.assertIn(
            "recurring expenses",
            plan[0]["specialization_instructions"],
        )

    def test_plan_parser_filters_execution_tools_against_the_shared_catalog(self):
        orchestrator = Orchestrator(model_router=None)
        raw = json.dumps({
            "tasks": [{
                "agent_code": "research_01",
                "skill_code": "web_research_brief",
                "title": "Create and verify project artifacts",
                "instruction": "Create the requested project files and verify them.",
                "execution_tools": [
                    "workspace.write_file",
                    "workspace.run_check",
                    "workspace.delete_everything",
                ],
            }],
        })

        plan = orchestrator._parse_plan(raw, max_steps=5)

        self.assertEqual(len(plan), 1)
        self.assertEqual(
            plan[0]["execution_tools"],
            ["workspace.write_file", "workspace.run_check"],
        )

    def test_quality_agent_receives_workspace_read_tools_for_file_deliverables(self):
        orchestrator = Orchestrator(model_router=None)
        plan = [{
            "agent_code": "production_01",
            "skill_code": "video_timeline",
            "title": "Create source artifacts",
            "instruction": "Create the requested files.",
            "execution_tools": ["workspace.write_files"],
        }]

        normalized = orchestrator._ensure_quality_gate(
            plan,
            "Create the requested project files.",
            max_steps=5,
        )

        quality_step = normalized[-1]
        self.assertEqual(quality_step["agent_code"], "quality_04")
        self.assertEqual(
            quality_step["execution_tools"],
            ["workspace.list_files", "workspace.read_file"],
        )
        self.assertIn("inspect the actual project workspace", quality_step["instruction"])

    def test_quality_gate_requires_actual_workspace_file_writes(self):
        orchestrator = Orchestrator(model_router=None)
        plan = [{
            "agent_code": "research_01",
            "title": "Create the requested source files",
            "execution_tools": [
                "workspace.write_file",
                "workspace.read_file",
            ],
        }]
        task = {
            "agent": {"code": "research_01"},
            "title": "Create the requested source files",
            "execution_tools": [
                "workspace.write_file",
                "workspace.read_file",
            ],
            "tool_trace": [{
                "tool": "workspace.write_file",
                "status": "COMPLETED",
                "result": {"path": "src/main.swift", "written": True},
            }, {
                "tool": "workspace.read_file",
                "status": "COMPLETED",
                "result": {"path": "src/main.swift", "size_bytes": 16},
            }],
        }

        blockers = orchestrator._validate_workspace_execution(plan, [task])

        self.assertEqual(blockers, [])

    def test_quality_gate_accepts_a_confirmed_batch_file_write(self):
        plan = [{
            "agent_code": "research_01",
            "title": "Generate a small project",
            "execution_tools": ["workspace.write_files"],
        }]
        task = {
            "agent": {"code": "research_01"},
            "title": "Generate a small project",
            "tool_trace": [{
                "tool": "workspace.write_files",
                "status": "PASS",
                "result": {
                    "written": True,
                    "written_count": 3,
                    "requested_count": 3,
                },
            }],
        }

        blockers = Orchestrator._validate_workspace_execution(plan, [task])

        self.assertEqual(blockers, [])

    def test_quality_gate_blocks_unexecuted_or_failed_workspace_tools(self):
        orchestrator = Orchestrator(model_router=None)
        plan = [{
            "agent_code": "research_01",
            "title": "Build the application",
            "execution_tools": [
                "workspace.write_file",
                "workspace.run_check",
            ],
        }]
        task = {
            "agent": {"code": "research_01"},
            "title": "Build the application",
            "tool_trace": [{
                "tool": "workspace.write_file",
                "status": "ERROR",
                "result": {"status": "ERROR", "error": "permission denied"},
            }, {
                "tool": "workspace.run_check",
                "status": "FAIL",
                "result": {"status": "FAIL", "return_code": 1},
            }],
        }

        blockers = orchestrator._validate_workspace_execution(plan, [task])

        self.assertEqual(len(blockers), 2)
        self.assertTrue(any("confirmed workspace file write" in item for item in blockers))
        self.assertTrue(any("did not PASS" in item for item in blockers))

    def test_quality_gate_blocks_when_assigned_tool_was_never_called(self):
        plan = [{
            "agent_code": "research_01",
            "title": "Create the application",
            "execution_tools": ["workspace.write_file"],
        }]
        task = {
            "agent": {"code": "research_01"},
            "title": "Create the application",
            "tool_trace": [],
        }

        blockers = Orchestrator._validate_workspace_execution(plan, [task])

        self.assertTrue(any("no tool execution was recorded" in item for item in blockers))

    def test_understand_preview_separates_request_understanding_from_capability_matching(self):
        class FakeRouter:
            def __init__(self):
                self.calls = []

            async def generate(self, prompt, provider="auto", system="", json_mode=False):
                self.calls.append({
                    "prompt": prompt,
                    "system": system,
                    "json_mode": json_mode,
                })
                if len(self.calls) == 1:
                    return (
                        json.dumps({
                            "objective": "Create an iOS personal finance application.",
                            "requested_deliverables": [{
                                "item": "An iOS application",
                                "source_quote": "Build an iOS app",
                            }],
                            "explicit_constraints": [],
                            "assumptions": [],
                            "default_decisions": [{
                                "item": "Persistence",
                                "chosen_value": "Local-first storage",
                                "reason": "A sensible privacy-aware starting point.",
                            }],
                            "blocking_questions": [],
                            "success_criteria": ["A working application and its documentation."],
                            "execution_strategy": "Analyze, design, implement, test and document.",
                        }),
                        "local",
                    )
                if "DANH SÁCH SKILL ĐẦY ĐỦ" in prompt:
                    return (
                        json.dumps({
                            "assignments": [{
                                "capability": "Research the personal finance product context",
                                "skill_code": "market_sizing",
                                "reason": "Supports the requested product-context research.",
                            }],
                            "capability_gaps": ["Native iOS implementation is not available in this test fixture."],
                        }),
                        "local",
                    )
                return (
                    json.dumps({
                        "reviews": [{
                            "skill_code": "market_sizing",
                            "decision": "KEEP",
                            "linked_deliverable": "Product context research",
                            "reason": "The task includes product-context research.",
                        }],
                        "capability_gaps": [],
                    }),
                    "local",
                )

        router = FakeRouter()
        orchestrator = Orchestrator(model_router=router)
        result = asyncio.run(
            orchestrator.analyze_request(
                request="Build an iOS app for personal finance with documentation.",
                provider="local",
                language="en",
            )
        )

        self.assertEqual(result["status"], "ANALYZED")
        self.assertEqual(result["provider"], "local")
        self.assertTrue(result["catalog"]["is_complete"])
        self.assertGreater(result["catalog"]["agent_count"], 0)
        self.assertGreater(result["catalog"]["skill_count"], 0)
        self.assertIn("personal finance", result["request_analysis"]["objective"].lower())
        self.assertEqual(len(router.calls), 3)
        self.assertTrue(all(call["json_mode"] for call in router.calls))

        # The first reasoning pass sees only the user's request, never the catalog.
        self.assertIn("Build an iOS app", router.calls[0]["prompt"])
        self.assertNotIn("available_agents", router.calls[0]["prompt"])
        self.assertNotIn("negative_prompt_design", router.calls[0]["prompt"])
        self.assertFalse(result["reasoning_stages"][0]["catalog_included"])

        # The second pass is explicitly about matching capabilities after understanding.
        self.assertIn("DANH SÁCH AGENT", router.calls[1]["prompt"])
        self.assertIn("DANH SÁCH SKILL ĐẦY ĐỦ", router.calls[1]["prompt"])
        self.assertIn("chỉ cần chọn skill_code", router.calls[1]["prompt"])
        self.assertIn("thẩm định độc lập", router.calls[2]["prompt"])
        self.assertEqual(result["reasoning_stages"][1]["stage"], "capability_matching")
        self.assertEqual(
            result["capability_matching_diagnostics"]["relevance_review"]["status"],
            "PASSED",
        )

        for capability in result["request_analysis"]["required_capabilities"]:
            for agent_code in capability["candidate_agent_codes"]:
                assigned_skills = set(capability["candidate_skill_codes"])
                owned_skills = set(orchestrator.agents.get(agent_code).get("skills", []))
                self.assertTrue(assigned_skills.issubset(owned_skills))

    def test_understand_preview_does_not_report_an_unverified_analysis_as_success(self):
        class FakeRouter:
            def __init__(self):
                self.calls = 0

            async def generate(self, prompt, provider="auto", system="", json_mode=False):
                self.calls += 1
                return (
                    json.dumps({
                        "objective": "Design a negative prompt for image generation.",
                        "requested_deliverables": [{
                            "item": "Negative prompt design",
                            "source_quote": "image_generation",
                        }],
                        "explicit_constraints": [],
                        "assumptions": [],
                        "default_decisions": [],
                        "blocking_questions": [],
                        "success_criteria": [],
                        "execution_strategy": "Review image-generation prompt patterns.",
                    }),
                    "local",
                )

        router = FakeRouter()
        orchestrator = Orchestrator(model_router=router)
        result = asyncio.run(
            orchestrator.analyze_request(
                request="Build an iOS app for personal finance.",
                provider="local",
                language="en",
            )
        )

        self.assertEqual(result["status"], "ANALYSIS_INVALID")
        self.assertEqual(router.calls, 2)
        self.assertFalse(
            result["request_analysis"]["validation"]["all_explicit_quotes_verified"]
        )
        self.assertIn(
            "Negative prompt design",
            result["request_analysis"]["rejected_unsubstantiated_requirements"][0]["item"],
        )
        self.assertEqual(
            result["grounding_diagnostics"]["attempt_count"],
            2,
        )
        self.assertTrue(result["grounding_diagnostics"]["retry_performed"])
        self.assertFalse(
            result["grounding_diagnostics"]["validation"]["all_explicit_quotes_verified"]
        )
        self.assertTrue(
            result["grounding_diagnostics"]["raw_response_preview"]
        )
        self.assertEqual(
            result["reasoning_stages"][0]["rejected_item_count"],
            1,
        )

    def test_agent_prompts_render_context_as_natural_language_and_include_handoff(self):
        rendered = AgentCommunication.render_value({
            "original_request": "Build a personal finance application.",
            "previous_agent_results": [{
                "agent": "Requirements Analyst",
                "result": "Transactions include income and expenses.",
            }],
        })
        handoff = AgentCommunication.handoff_instruction("iOS Developer")

        self.assertIn("Original Request", rendered)
        self.assertIn("Requirements Analyst", rendered)
        self.assertIn("Transactions include income and expenses", rendered)
        self.assertNotIn("{'original_request'", rendered)
        self.assertIn("BÀN GIAO CHO AGENT TIẾP THEO", handoff)
        self.assertIn("iOS Developer", handoff)
        self.assertIn("các quyết định", handoff.lower())
        self.assertIn("vấn đề chưa giải quyết", handoff.lower())

    def test_plan_auditor_approves_a_complete_plan_without_rewriting_it(self):
        class FakeRouter:
            async def generate(self, prompt, provider="auto", system="", json_mode=False):
                return (
                    json.dumps({
                        "decision": "APPROVE",
                        "critical_issues": [],
                        "observations": ["One specialist is sufficient."],
                        "repair_instructions": [],
                    }),
                    "local",
                )

        orchestrator = Orchestrator(model_router=FakeRouter())
        plan = [{
            "agent_code": "research_01",
            "skill_code": "web_research_brief",
            "title": "Research the requested information",
            "instruction": "Collect the source-backed information requested.",
        }]

        result, audit, providers = asyncio.run(
            orchestrator._audit_and_repair_plan(
                request="Research the official documentation.",
                request_contract={
                    "requested_deliverables": [],
                    "explicit_constraints": [],
                },
                plan=plan,
                provider="local",
                language="en",
                max_steps=5,
            )
        )

        self.assertEqual(result, plan)
        self.assertEqual(audit["decision"], "APPROVE")
        self.assertFalse(audit["revision_attempted"])
        self.assertEqual(providers, ["local"])

    def test_plan_auditor_can_trigger_a_general_repair(self):
        class FakeRouter:
            def __init__(self):
                self.calls = 0

            async def generate(self, prompt, provider="auto", system="", json_mode=False):
                self.calls += 1
                if self.calls == 1:
                    return (
                        json.dumps({
                            "decision": "REVISE",
                            "critical_issues": ["The expected comparison table is missing."],
                            "observations": [],
                            "repair_instructions": ["Add the requested comparison table."],
                        }),
                        "local",
                    )

                return (
                    json.dumps({
                        "request_analysis": {
                            "objective": "Prepare the requested research comparison.",
                            "requested_deliverables": [],
                            "explicit_constraints": [],
                            "assumptions": [],
                            "default_decisions": [],
                            "blocking_questions": [],
                            "success_criteria": [],
                        },
                        "tasks": [{
                            "agent_code": "research_01",
                            "skill_code": "web_research_brief",
                            "title": "Prepare the comparison table",
                            "instruction": "Collect the sources and produce the comparison table.",
                        }],
                    }),
                    "local",
                )

        router = FakeRouter()
        orchestrator = Orchestrator(model_router=router)
        plan = [{
            "agent_code": "research_01",
            "skill_code": "web_research_brief",
            "title": "Collect information",
            "instruction": "Collect the requested information.",
        }]

        result, audit, providers = asyncio.run(
            orchestrator._audit_and_repair_plan(
                request="Compare the requested items in a table.",
                request_contract={
                    "requested_deliverables": [],
                    "explicit_constraints": [],
                },
                plan=plan,
                provider="local",
                language="en",
                max_steps=5,
            )
        )

        self.assertTrue(audit["revision_attempted"])
        self.assertTrue(audit["revision_succeeded"])
        self.assertEqual(result[0]["title"], "Prepare the comparison table")
        self.assertEqual(providers, ["local", "local"])


    def test_skill_engine_sends_a_natural_language_work_brief(self):
        class FakeRouter:
            def __init__(self):
                self.prompt = ""
                self.system = ""

            async def generate(self, prompt, provider="auto", system="", json_mode=False):
                self.prompt = prompt
                self.system = system
                return "completed", "local"

        router = FakeRouter()
        engine = SkillEngine()
        result, provider = asyncio.run(
            engine.execute(
                "task_decomposition",
                {
                    "original_request": "Build a personal finance application.",
                    "assigned_task": "Design the transaction domain model.",
                    "previous_agent_results": [{
                        "agent": "Requirements Analyst",
                        "result": "Transactions include income and expenses.",
                    }],
                },
                router,
                provider="local",
                system="You are a software analyst.",
            )
        )

        self.assertEqual(result, "completed")
        self.assertEqual(provider, "local")
        self.assertIn("Build a personal finance application.", router.prompt)
        self.assertIn("Design the transaction domain model.", router.prompt)
        self.assertIn("Requirements Analyst", router.prompt)
        self.assertNotIn("{'original_request'", router.prompt)
        self.assertIn("AI-TO-AI COMMUNICATION STANDARD", router.system)

if __name__ == "__main__":
    unittest.main()
