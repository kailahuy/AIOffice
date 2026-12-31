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

    def test_quality_gate_accepts_latest_passing_repair_check(self):
        plan = [{
            "agent_code": "research_08",
            "title": "Implement web app",
            "execution_tools": ["workspace.run_check"],
        }]
        task = {
            "agent": {"code": "research_08"},
            "title": "Implement web app",
            "tool_trace": [{
                "tool": "workspace.run_check",
                "status": "FAIL",
                "result": {
                    "check": "node_build",
                    "status": "FAIL",
                    "stderr": "missing index.html",
                },
            }, {
                "tool": "workspace.run_check",
                "status": "PASS",
                "result": {
                    "check": "node_build",
                    "status": "PASS",
                },
            }],
        }

        blockers = Orchestrator._validate_workspace_execution(plan, [task])

        self.assertEqual(blockers, [])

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
                if "TÁI LẬP DANH MỤC ĐẦY ĐỦ" in prompt:
                    return (
                        json.dumps({
                            "complete_requirement_inventory": {
                                "requested_deliverables": [{
                                    "item": "iOS personal finance app",
                                    "source_quote": "Build an iOS app",
                                }],
                                "functional_requirements": [],
                                "explicit_constraints": [{
                                    "item": "iOS platform",
                                    "source_quote": "iOS",
                                }],
                            }
                        }),
                        "local",
                    )
                if "KIỂM TRA KHOẢNG TRỐNG" in prompt:
                    return (
                        json.dumps({
                            "missing_requested_deliverables": [{
                                "item": "Market sizing analysis",
                                "source_quote": "market sizing",
                            }],
                            "missing_functional_requirements": [],
                            "missing_explicit_constraints": [],
                        }),
                        "local",
                    )
                if "CÁC NHÓM NĂNG LỰC CÓ THẬT TRONG CATALOG" in prompt:
                    return (
                        json.dumps({
                            "selected_categories": [
                                {"category": "research_analysis", "reason": "The test uses research capabilities."},
                                {"category": "programming_automation", "reason": "The test concerns software implementation."},
                            ]
                        }),
                        "local",
                    )
                if "DANH SÁCH SKILL ỨNG VIÊN" in prompt:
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
                        "capability_gap_reviews": [{
                            "gap": "Native iOS implementation is not available in this test fixture.",
                            "decision": "KEEP",
                            "linked_requirement_quote": "Build an iOS app",
                            "reason": "The catalog lacks the native implementation capability in this test fixture.",
                        }],
                    }),
                    "local",
                )

        router = FakeRouter()
        orchestrator = Orchestrator(model_router=router)
        result = asyncio.run(
            orchestrator.analyze_request(
                request="Build an iOS app for personal finance, include market sizing and documentation.",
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
        self.assertEqual(len(router.calls), 6)
        self.assertTrue(all(call["json_mode"] for call in router.calls))

        # The first reasoning pass sees only the user's request, never the catalog.
        self.assertIn("Build an iOS app", router.calls[0]["prompt"])
        self.assertNotIn("available_agents", router.calls[0]["prompt"])
        self.assertNotIn("negative_prompt_design", router.calls[0]["prompt"])
        self.assertFalse(result["reasoning_stages"][0]["catalog_included"])

        # Coverage is independently audited before the catalog is exposed.
        self.assertIn("TÁI LẬP DANH MỤC ĐẦY ĐỦ", router.calls[1]["prompt"])
        self.assertNotIn("DANH SÁCH AGENT", router.calls[1]["prompt"])

        # Category retrieval runs after the independent coverage audit and before
        # the model sees the shortlisted Skill and eligible Agent catalog.
        self.assertIn("KIỂM TRA KHOẢNG TRỐNG", router.calls[2]["prompt"])
        self.assertIn("CÁC NHÓM NĂNG LỰC CÓ THẬT TRONG CATALOG", router.calls[3]["prompt"])
        self.assertIn("DANH SÁCH AGENT", router.calls[4]["prompt"])
        self.assertIn("DANH SÁCH SKILL ỨNG VIÊN", router.calls[4]["prompt"])
        self.assertIn("chỉ cần chọn skill_code", router.calls[4]["prompt"])
        self.assertIn("thẩm định độc lập", router.calls[5]["prompt"])
        self.assertTrue(any(
            row["source_quote"] == "market sizing"
            for row in result["request_analysis"]["requested_deliverables"]
        ))
        self.assertEqual(result["request_analysis"]["coverage_audit"]["passes_completed"], 2)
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



class ReasoningIntegrityTests(unittest.TestCase):
    def test_coverage_inventory_reconstructs_all_explicit_work_products(self):
        request = (
            "Build an iOS finance app with income, expenses, budgets, charts and reports. "
            "Analyze business requirements, define the features, design the architecture, "
            "list the deliverables and provide an implementation plan."
        )
        contract = {
            "requested_deliverables": [{
                "item": "iOS finance app",
                "source_quote": "Build an iOS finance app",
            }],
            "functional_requirements": [
                {"item": "income", "source_quote": "income"},
                {"item": "expenses", "source_quote": "expenses"},
                {"item": "budgets", "source_quote": "budgets"},
                {"item": "charts", "source_quote": "charts"},
                {"item": "reports", "source_quote": "reports"},
            ],
            "explicit_constraints": [],
            "rejected_unsubstantiated_requirements": [],
        }
        audit = {
            "complete_requirement_inventory": {
                "requested_deliverables": [
                    {"item": "Business requirements analysis", "source_quote": "Analyze business requirements"},
                    {"item": "Functional specification", "source_quote": "define the features"},
                    {"item": "Application architecture design", "source_quote": "design the architecture"},
                    {"item": "Deliverable inventory", "source_quote": "list the deliverables"},
                    {"item": "Implementation plan", "source_quote": "provide an implementation plan"},
                    {"item": "Duplicate app output", "source_quote": "iOS finance app"},
                ],
                "functional_requirements": [
                    {"item": "Income tracking", "source_quote": "income"},
                    {"item": "Expense tracking", "source_quote": "expenses"},
                    {"item": "Budget management", "source_quote": "budgets"},
                    {"item": "Charts", "source_quote": "charts"},
                    {"item": "Reports", "source_quote": "reports"},
                ],
                "explicit_constraints": [
                    {"item": "iOS platform", "source_quote": "iOS"},
                ],
            }
        }

        result = Orchestrator._merge_request_coverage_audit(request, contract, audit)
        merged = result["contract"]

        self.assertEqual(result["diagnostics"]["review_mode"], "COMPLETE_INVENTORY")
        self.assertEqual(result["diagnostics"]["accepted_inventory_count"], 6)
        self.assertEqual(len(merged["requested_deliverables"]), 6)
        self.assertEqual(len(merged["functional_requirements"]), 5)
        self.assertEqual(len(merged["explicit_constraints"]), 1)
        self.assertTrue(any(
            row["item"] == "Application architecture design"
            for row in merged["requested_deliverables"]
        ))

    def test_coverage_inventory_recovers_a_bad_quote_without_accepting_the_bad_quote(self):
        request = "Create an iOS personal finance app."
        contract = {
            "requested_deliverables": [{
                "item": "Personal finance app",
                "source_quote": "iOS personal finance app",
            }],
            "functional_requirements": [],
            "explicit_constraints": [],
            "rejected_unsubstantiated_requirements": [{
                "field": "explicit_constraints",
                "item": "Platform",
                "proposed_source_quote": "The app must run on iOS",
                "reason": "The model's quote is not contiguous in the request.",
            }],
        }
        audit = {
            "complete_requirement_inventory": {
                "requested_deliverables": [],
                "functional_requirements": [],
                "explicit_constraints": [{
                    "item": "iOS platform",
                    "source_quote": "iOS",
                }],
            }
        }

        result = Orchestrator._merge_request_coverage_audit(request, contract, audit)
        merged = result["contract"]

        self.assertEqual(merged["rejected_unsubstantiated_requirements"], [])
        self.assertEqual(len(merged["reconciled_requirements"]), 1)
        self.assertEqual(
            merged["reconciled_requirements"][0]["verified_source_quote"],
            "iOS",
        )
        self.assertEqual(
            result["diagnostics"]["reconciled_rejection_count"],
            1,
        )

    def test_unconfirmed_schedule_defaults_are_quarantined_and_optional_questions_are_not_blockers(self):
        request = "Build an iOS personal finance app with budgets and reports."
        contract = {
            "default_decisions": [
                {
                    "item": "Development duration",
                    "chosen_value": "Two years",
                    "reason": "The model selected a long schedule.",
                },
                {
                    "item": "UI framework",
                    "chosen_value": "SwiftUI",
                    "reason": "A reversible proposed implementation choice.",
                },
            ],
            "blocking_questions": [
                {"item": "Which team will build the app?"},
                {"item": "Any special security requirements?"},
                {
                    "item": "Which real bank API credentials should be used?",
                    "blocks_execution": True,
                    "blocked_deliverable": "Live bank integration",
                    "reason": "Credentials cannot be fabricated.",
                },
            ],
        }

        result = Orchestrator._sanitize_unconfirmed_defaults(request, contract)

        self.assertEqual(len(result["default_decisions"]), 1)
        self.assertEqual(result["default_decisions"][0]["status"], "PROPOSED")
        self.assertEqual(
            result["rejected_unconfirmed_default_decisions"][0]["chosen_value"],
            "Two years",
        )
        self.assertEqual(result["blocking_questions"], [])
        self.assertEqual(len(result["non_blocking_clarifications"]), 3)
        credentials_question = next(
            row for row in result["non_blocking_clarifications"]
            if "credentials" in row["item"].lower()
        )
        self.assertFalse(credentials_question["blocks_execution"])
        self.assertEqual(credentials_question["status"], "NON_BLOCKING")
        self.assertIn("was not requested", credentials_question["reason"])

    def test_default_account_model_question_is_not_a_blocking_question(self):
        result = Orchestrator._sanitize_unconfirmed_defaults(
            "Build an iOS personal finance application.",
            {
                "default_decisions": [{
                    "item": "Default account model",
                    "chosen_value": "A single personal account, extensible later",
                    "reason": "A reversible starting point.",
                }],
                "blocking_questions": [{
                    "item": "Lựa chọn giữa việc sử dụng tài khoản mặc định hoặc yêu cầu người dùng xác định",
                    "blocks_execution": True,
                    "blocked_deliverable": "Personal finance application",
                    "reason": "Why can't a default be used?",
                }],
            },
        )

        self.assertEqual(result["blocking_questions"], [])
        self.assertEqual(len(result["non_blocking_clarifications"]), 1)
        self.assertFalse(result["non_blocking_clarifications"][0]["blocks_execution"])
        self.assertEqual(result["non_blocking_clarifications"][0]["status"], "NON_BLOCKING")

    def test_coverage_audit_only_adds_missing_rows_with_exact_source_quotes(self):
        request = (
            "Build an iOS finance app. Also analyze business requirements, "
            "define the features, design the architecture and provide an implementation plan."
        )
        contract = {
            "requested_deliverables": [{
                "item": "iOS finance app",
                "source_quote": "iOS finance app",
                "basis": "EXPLICIT_USER_REQUEST",
            }],
            "functional_requirements": [{
                "item": "finance tracking",
                "source_quote": "finance app",
                "basis": "EXPLICIT_USER_REQUEST",
            }],
            "explicit_constraints": [{
                "item": "iOS platform",
                "source_quote": "iOS",
                "basis": "EXPLICIT_USER_REQUEST",
            }],
            "rejected_unsubstantiated_requirements": [],
            "verified_requirement_count": 3,
        }
        audit = {
            "missing_requested_deliverables": [
                {"item": "Business requirements analysis", "source_quote": "analyze business requirements"},
                {"item": "System architecture design", "source_quote": "design the architecture"},
                {"item": "Implementation plan", "source_quote": "provide an implementation plan"},
                {"item": "Video storyboard", "source_quote": "make a video storyboard"},
            ],
            "missing_functional_requirements": [
                {"item": "Feature definition", "source_quote": "define the features"},
            ],
            "missing_explicit_constraints": [],
        }

        result = Orchestrator._merge_request_coverage_audit(request, contract, audit)
        merged = result["contract"]
        deliverables = merged["requested_deliverables"]

        self.assertEqual(len(deliverables), 4)
        self.assertTrue(any(row["source_quote"] == "analyze business requirements" for row in deliverables))
        self.assertTrue(any(row["source_quote"] == "design the architecture" for row in deliverables))
        self.assertTrue(any(row["source_quote"] == "provide an implementation plan" for row in deliverables))
        self.assertEqual(len(merged["functional_requirements"]), 2)
        self.assertEqual(merged["verified_requirement_count"], 7)
        self.assertEqual(result["diagnostics"]["accepted_missing_count"], 4)
        self.assertEqual(result["diagnostics"]["rejected_count"], 1)
        self.assertEqual(result["diagnostics"]["quarantined_items"][0]["item"], "Video storyboard")

    def test_capability_gap_requires_review_and_exact_verified_requirement_quote(self):
        request = "Build an iOS personal finance application and document the architecture."
        analysis = {
            "requested_deliverables": [
                {"item": "Personal finance application", "source_quote": "iOS personal finance application"},
                {"item": "Architecture document", "source_quote": "document the architecture"},
            ],
            "functional_requirements": [],
            "explicit_constraints": [],
        }
        proposed = [
            "Native iOS implementation is unavailable.",
            "Video-design capability is unavailable.",
        ]
        reviews = [
            {
                "gap": proposed[0],
                "decision": "KEEP",
                "linked_requirement_quote": "iOS personal finance application",
                "reason": "No owned Skill implements the native application.",
            },
            {
                "gap": proposed[1],
                "decision": "KEEP",
                "linked_requirement_quote": "video design",
                "reason": "The model claims a missing video skill.",
            },
        ]

        accepted, diagnostics = Orchestrator._validate_capability_gap_reviews(
            request, analysis, proposed, reviews
        )

        self.assertEqual(accepted, [proposed[0]])
        self.assertEqual(diagnostics["status"], "PARTIAL")
        self.assertEqual(diagnostics["accepted_count"], 1)
        self.assertEqual(len(diagnostics["validation_errors"]), 1)

    def test_capability_status_does_not_call_partial_work_matched(self):
        status = Orchestrator._resolve_capability_matching_status(
            assignment_count=1,
            capability_gaps=["Native app implementation is unavailable."],
            validation_errors=[],
            relevance_review_status="PASSED",
            gap_review_status="PASSED",
        )
        self.assertEqual(status, "PARTIALLY_MATCHED")

        status = Orchestrator._resolve_capability_matching_status(
            assignment_count=1,
            capability_gaps=[],
            validation_errors=["One requested mapping was invalid."],
            relevance_review_status="PASSED",
            gap_review_status="NOT_REQUIRED",
        )
        self.assertEqual(status, "PARTIALLY_MATCHED")

        status = Orchestrator._resolve_capability_matching_status(
            assignment_count=2,
            capability_gaps=[],
            validation_errors=[],
            relevance_review_status="PASSED",
            gap_review_status="NOT_REQUIRED",
        )
        self.assertEqual(status, "MATCHED")

        status = Orchestrator._resolve_capability_matching_status(
            assignment_count=0,
            capability_gaps=["A missing capability."],
            validation_errors=[],
            relevance_review_status="PASSED",
            gap_review_status="PASSED",
        )
        self.assertEqual(status, "FALLBACK_GENERALIST")


class AdaptiveCapabilityRetrievalTests(unittest.TestCase):
    def test_category_retrieval_uses_runtime_categories_and_finds_native_app_skill(self):
        skills = [
            {
                "code": "ios_app_implementation",
                "name": "iOS App Implementation",
                "category": "programming_automation",
                "summary": "Implement native iOS application features in Swift.",
                "available_to": ["research_08"],
            },
            {
                "code": "workflow_design",
                "name": "Workflow Design",
                "category": "business_planning",
                "summary": "Design a practical work process.",
                "available_to": ["executive_03"],
            },
            {
                "code": "video_script",
                "name": "Video Script",
                "category": "video_production",
                "summary": "Write scripts for video production.",
                "available_to": ["production_01"],
            },
        ]

        profiles = Orchestrator._build_skill_category_profiles(skills)
        self.assertEqual(
            [item["category"] for item in profiles],
            ["business_planning", "programming_automation", "video_production"],
        )

        analysis = {
            "objective": "Build a native iOS application.",
            "requested_deliverables": [{
                "item": "iOS application",
                "source_quote": "iOS app",
            }],
            "functional_requirements": [],
            "explicit_constraints": [],
        }
        prompt = AgentCommunication.build_capability_category_selection_prompt(
            request="Build an iOS app.",
            request_analysis=analysis,
            category_profiles=profiles,
            language="en",
        )
        self.assertIn("programming_automation", prompt)
        self.assertIn("video_production", prompt)
        self.assertNotIn("\\n", prompt)

        candidates = Orchestrator._select_skill_candidates(
            skills=skills,
            categories=["programming_automation"],
            request="Build an iOS app.",
            request_analysis=analysis,
        )
        self.assertEqual(
            [item["code"] for item in candidates],
            ["ios_app_implementation"],
        )

    def test_coverage_audit_recovers_exact_item_phrase_when_model_quote_is_too_long(self):
        request = (
            "Hãy tự phân tích nghiệp vụ, xác định chức năng, kiến trúc, "
            "các đầu ra cần tạo và kế hoạch triển khai."
        )
        contract = {
            "requested_deliverables": [{
                "item": "Ứng dụng iOS",
                "source_quote": "ứng dụng iOS",
            }],
            "functional_requirements": [],
            "explicit_constraints": [],
            "rejected_unsubstantiated_requirements": [],
        }
        audit = {
            "complete_requirement_inventory": {
                "requested_deliverables": [{
                    "item": "xác định chức năng",
                    "source_quote": "hãy tự xác định chức năng",
                }],
                "functional_requirements": [],
                "explicit_constraints": [],
            }
        }

        result = Orchestrator._merge_request_coverage_audit(
            request,
            contract,
            audit,
        )
        rows = result["contract"]["requested_deliverables"]
        recovered = next(
            row for row in rows if row["item"] == "xác định chức năng"
        )
        self.assertEqual(recovered["source_quote"], "xác định chức năng")
        self.assertTrue(recovered["quote_recovered_from_item"])
        self.assertEqual(result["diagnostics"]["rejected_count"], 0)

    def test_reversible_programming_language_question_is_not_a_blocker(self):
        contract = {
            "default_decisions": [{
                "item": "Programming language",
                "chosen_value": "Swift",
            }],
            "blocking_questions": [{
                "item": "Ngôn ngữ lập trình nào sẽ được sử dụng để phát triển ứng dụng?",
                "blocks_execution": True,
                "blocked_deliverable": "Ứng dụng iOS",
                "reason": "The model says implementation cannot proceed without it.",
            }],
        }

        result = Orchestrator._sanitize_unconfirmed_defaults(
            "Build an iOS application.",
            contract,
        )
        self.assertEqual(result["blocking_questions"], [])
        self.assertEqual(len(result["non_blocking_clarifications"]), 1)
        self.assertEqual(
            result["non_blocking_clarifications"][0]["status"],
            "NON_BLOCKING",
        )

    def test_coverage_prompts_use_generic_atomic_work_item_audit(self):
        request = (
            "Prepare a software product. Analyze its requirements, define its modules, "
            "design the architecture and provide a delivery roadmap."
        )
        first_pass = AgentCommunication.build_request_coverage_audit_prompt(
            request=request,
            validated_contract={},
            language="en",
        )
        second_pass = AgentCommunication.build_request_coverage_gap_review_prompt(
            request=request,
            validated_contract={"requested_deliverables": []},
            language="en",
        )

        self.assertIn("động từ phối hợp", first_pass)
        self.assertNotIn("Hãy xây dựng ứng dụng", first_pass)
        self.assertIn("KIỂM TRA KHOẢNG TRỐNG", second_pass)
        self.assertIn('"missing_requested_deliverables"', second_pass)
        self.assertIn("mệnh đề công việc nguyên tử", second_pass)
        self.assertIn("\nYÊU CẦU GỐC", second_pass)
        self.assertNotIn("\\n", second_pass)

    def test_explicit_technical_constraint_keeps_matching_skill_in_top_k(self):
        distractors = [{
            "code": f"finance_skill_{index:02d}",
            "name": "Finance income expense budget report management",
            "category": "programming_automation",
            "summary": "Analyze budgets, reports, accounts and transactions.",
            "available_to": ["research_08"],
        } for index in range(1, 25)]
        native_skill = {
            "code": "ios_app_implementation",
            "name": "iOS App Implementation",
            "category": "programming_automation",
            "summary": "Implement native mobile application features.",
            "available_to": ["research_08"],
        }
        analysis = {
            "objective": "Build a personal finance application.",
            "requested_deliverables": [{
                "item": "Personal finance application",
                "source_quote": "personal finance application",
            }],
            "functional_requirements": [],
            "explicit_constraints": [{
                "item": "iOS platform",
                "source_quote": "iOS",
            }],
        }

        candidates = Orchestrator._select_skill_candidates(
            skills=distractors + [native_skill],
            categories=["programming_automation"],
            request=(
                "Build an iOS personal finance application with income, expenses, "
                "budgets, charts and reports."
            ),
            request_analysis=analysis,
            max_per_category=18,
        )

        self.assertIn("ios_app_implementation", [item["code"] for item in candidates])

    def test_imperative_coordinated_list_is_split_into_exact_deliverables(self):
        request = (
            "Hãy xây dựng một ứng dụng iOS chuyên quản lý tài chính cá nhân. "
            "Ứng dụng cần quản lý thu chi, ngân sách, thống kê, biểu đồ, tài khoản và báo cáo. "
            "Hãy tự phân tích nghiệp vụ, xác định chức năng, kiến trúc, các đầu ra cần tạo "
            "và kế hoạch triển khai."
        )
        contract = {
            "requested_deliverables": [{
                "item": "Ứng dụng iOS quản lý tài chính cá nhân",
                "source_quote": "Hãy xây dựng một ứng dụng iOS chuyên quản lý tài chính cá nhân",
            }],
            "functional_requirements": [{
                "item": "Quản lý thu chi",
                "source_quote": "quản lý thu chi",
            }],
            "explicit_constraints": [],
        }

        result = Orchestrator._extract_coordinated_request_deliverables(
            request=request,
            contract=contract,
        )
        rows = result["contract"]["requested_deliverables"]
        quotes = {row["source_quote"] for row in rows}

        self.assertEqual(result["diagnostics"]["added_count"], 5)
        self.assertTrue({
            "phân tích nghiệp vụ",
            "xác định chức năng",
            "kiến trúc",
            "các đầu ra cần tạo",
            "kế hoạch triển khai",
        }.issubset(quotes))
        self.assertNotIn("quản lý thu chi", quotes)
        self.assertTrue(all(row["source_quote"] in request for row in rows))

    def test_skill_code_in_category_result_resolves_to_catalog_category(self):
        selected, errors, recovered = Orchestrator._resolve_skill_categories(
            raw_selected_categories=[
                {"category": "data_analysis"},
                {"category": "budget_estimation"},
                {"category": "programming_automation"},
                {"category": "not_a_real_category"},
            ],
            available_categories=[
                "research_analysis",
                "business_planning",
                "programming_automation",
            ],
            skills=[
                {"code": "data_analysis", "category": "research_analysis"},
                {"code": "budget_estimation", "category": "business_planning"},
            ],
        )

        self.assertEqual(
            selected,
            ["research_analysis", "business_planning", "programming_automation"],
        )
        self.assertEqual(errors, ["Unknown capability category: not_a_real_category"])
        self.assertEqual(
            [row["model_value"] for row in recovered],
            ["data_analysis", "budget_estimation"],
        )

    def test_app_only_request_does_not_authorize_a_remote_backend_dependency(self):
        skill = {
            "code": "backend_api_implementation",
            "name": "Backend API Implementation",
            "summary": "Implement backend services and API endpoints.",
        }

        self.assertTrue(
            Orchestrator._skill_requires_unrequested_remote_dependency(
                skill,
                "Build an iOS personal finance application.",
            )
        )
        self.assertFalse(
            Orchestrator._skill_requires_unrequested_remote_dependency(
                skill,
                "Build an iOS application with a backend API and remote synchronization.",
            )
        )

    def test_unrequested_product_assumptions_are_marked_as_proposals(self):
        result = Orchestrator._sanitize_unconfirmed_defaults(
            "Build a personal finance app.",
            {
                "assumptions": [
                    {"item": "Automatically categorize transactions."},
                    {"item": "Suggest budget optimizations."},
                ],
                "blocking_questions": [{
                    "item": "Nhân viên quản lý tài khoản mặc định là gì?",
                    "blocks_execution": True,
                    "blocked_deliverable": "tài khoản",
                    "reason": "The employee role must be decided first.",
                }],
            },
        )

        self.assertTrue(all(
            row["status"] == "PROPOSED"
            for row in result["assumptions"]
        ))
        self.assertEqual(result["blocking_questions"], [])
        self.assertEqual(len(result["non_blocking_clarifications"]), 1)
        self.assertFalse(result["non_blocking_clarifications"][0]["blocks_execution"])

    def test_candidate_shortlist_finds_a_reusable_data_visualization_skill(self):
        chart_skill = {
            "code": "data_visualization",
            "name": "Biểu đồ & Data Visualization",
            "category": "programming_automation",
            "summary": "Build chart and graph components for apps.",
            "available_to": ["research_08"],
        }
        candidates = Orchestrator._select_skill_candidates(
            skills=[chart_skill, {
                "code": "backend_api_implementation",
                "name": "Backend API Implementation",
                "category": "programming_automation",
                "summary": "Implement server-side endpoints.",
                "available_to": ["research_08"],
            }],
            categories=["programming_automation"],
            request="Xây dựng ứng dụng iOS có biểu đồ và thống kê.",
            request_analysis={
                "objective": "Ứng dụng iOS quản lý thông tin.",
                "requested_deliverables": [],
                "functional_requirements": [{
                    "item": "Biểu đồ",
                    "source_quote": "biểu đồ",
                }],
                "explicit_constraints": [{
                    "item": "iOS",
                    "source_quote": "iOS",
                }],
            },
        )

        self.assertIn(
            "data_visualization",
            [item["code"] for item in candidates],
        )

    def test_request_coverage_and_capability_review_prompts_use_real_line_breaks(self):
        coverage_prompt = AgentCommunication.build_request_coverage_audit_prompt(
            request="Build an iOS app and provide an implementation plan.",
            validated_contract={},
            language="en",
        )
        review_prompt = AgentCommunication.build_capability_relevance_review_prompt(
            request="Build an iOS app.",
            request_analysis={
                "requested_deliverables": [],
                "functional_requirements": [],
                "explicit_constraints": [],
            },
            proposals=[],
            language="en",
        )

        self.assertIn("\nYÊU CẦU GỐC", coverage_prompt)
        self.assertIn("\nYÊU CẦU GỐC", review_prompt)
        self.assertNotIn("\\n", coverage_prompt)
        self.assertNotIn("\\n", review_prompt)


    def test_account_type_scope_question_is_non_blocking_and_external_api_is_optional(self):
        contract = {
            "assumptions": [{
                "item": "The app will integrate financial APIs to retrieve bank data.",
                "reason": "This is common for finance apps.",
            }],
            "blocking_questions": [{
                "item": "Ứng dụng cần hỗ trợ nhiều loại tài khoản ngân hàng?",
                "blocks_execution": True,
                "blocked_deliverable": "Quản lý tài khoản",
                "reason": "The account types are unspecified.",
            }],
        }

        result = Orchestrator._sanitize_unconfirmed_defaults(
            "Build an iOS personal finance app with account management.",
            contract,
        )

        self.assertEqual(result["blocking_questions"], [])
        self.assertEqual(len(result["non_blocking_clarifications"]), 1)
        self.assertFalse(result["non_blocking_clarifications"][0]["blocks_execution"])
        optional_integration = result["assumptions"][0]
        self.assertEqual(optional_integration["status"], "PROPOSED_OPTIONAL")
        self.assertTrue(optional_integration["requires_user_confirmation"])

    def test_quarantined_ungrounded_capability_gap_does_not_downgrade_valid_assignments(self):
        proposed = ["Project workflow design capability is unavailable."]
        diagnostics = {
            "status": "PARTIAL",
            "candidate_count": 1,
            "accepted_count": 0,
            "quarantined_gaps": proposed,
            "validation_errors": [
                "Capability gap lacks an exact quote from a verified requirement."
            ],
        }

        effective_status = Orchestrator._effective_capability_gap_review_status(
            proposed_gaps=proposed,
            accepted_gaps=[],
            diagnostics=diagnostics,
        )
        matching_status = Orchestrator._resolve_capability_matching_status(
            assignment_count=4,
            capability_gaps=[],
            validation_errors=[],
            relevance_review_status="PASSED",
            gap_review_status=effective_status,
        )

        self.assertEqual(effective_status, "PASSED")
        self.assertEqual(matching_status, "MATCHED")
        self.assertEqual(diagnostics["status"], "PARTIAL")

    def test_full_inventory_system_prompt_does_not_conflict_with_complete_inventory_contract(self):
        system_prompt = AgentCommunication.build_request_coverage_audit_system_prompt(
            "You are Project Manager."
        )
        audit_prompt = AgentCommunication.build_request_coverage_audit_prompt(
            request=(
                "Build an iOS app. Analyze business requirements, define features, "
                "design architecture, list deliverables and provide an implementation plan."
            ),
            validated_contract={
                "requested_deliverables": [{
                    "item": "iOS app",
                    "source_quote": "Build an iOS app",
                }],
            },
            language="en",
        )

        self.assertIn("FULL-INVENTORY", system_prompt)
        self.assertIn("including items that already appear", system_prompt)
        self.assertNotIn("Return only missing", system_prompt)
        self.assertIn("danh mục đầy đủ", audit_prompt.lower())
        self.assertIn("implementation plan", audit_prompt.lower())

    def test_request_analysis_prompt_does_not_assume_external_integrations(self):
        prompt = AgentCommunication.build_request_analysis_prompt(
            "Build a personal finance application.",
            language="en",
        )

        self.assertIn("không tự giả định", prompt.lower())
        self.assertIn("đề xuất tùy chọn", prompt.lower())
        self.assertIn("loại/nhóm tài khoản", prompt.lower())
        self.assertIn("credential", prompt.lower())


    def test_explicit_bank_api_integration_keeps_missing_credentials_as_a_blocker(self):
        request = (
            "Build an iOS personal finance app and integrate it with the user's bank API."
        )
        contract = {
            "blocking_questions": [{
                "item": "Which real bank API credentials should be used?",
                "blocks_execution": True,
                "blocked_deliverable": "Bank API integration",
                "reason": "Credentials cannot be fabricated.",
            }],
        }

        result = Orchestrator._sanitize_unconfirmed_defaults(request, contract)

        self.assertEqual(len(result["blocking_questions"]), 1)
        self.assertEqual(
            result["blocking_questions"][0]["blocked_deliverable"],
            "Bank API integration",
        )
        self.assertEqual(result["non_blocking_clarifications"], [])


    def test_plan_parser_rejects_agent_skill_pairs_not_owned_by_the_agent(self):
        orchestrator = Orchestrator(model_router=None)
        tasks = [
            {
                "agent_code": "quality_07",
                "skill_code": "data_visualization",
                "title": "Invalid security ownership",
                "instruction": "Implement chart components in the application.",
            },
            {
                "agent_code": "research_08",
                "skill_code": "integration_test_plan",
                "title": "Invalid engineering ownership",
                "instruction": "Prepare the integration test plan.",
            },
            {
                "agent_code": "research_08",
                "skill_code": "data_visualization",
                "title": "Implement application charts",
                "instruction": "Implement the requested chart components in the app.",
            },
            {
                "agent_code": "quality_01",
                "skill_code": "integration_test_plan",
                "title": "Prepare integration tests",
                "instruction": "Prepare the integration test plan for the application.",
            },
        ]

        plan = orchestrator._parse_plan(
            json.dumps({"tasks": tasks}),
            max_steps=5,
        )

        self.assertEqual(
            [(item["agent_code"], item["skill_code"]) for item in plan],
            [
                ("research_08", "data_visualization"),
                ("quality_01", "integration_test_plan"),
            ],
        )


if __name__ == "__main__":
    unittest.main()
