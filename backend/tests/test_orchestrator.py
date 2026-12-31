import asyncio
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

from app.core.orchestrator import Orchestrator
from app.core.workspace import WorkspaceService
from app.core.lottery_analysis import (
    build_analysis,
    parse_minhngoc_page,
    province_history_urls,
    predict_special_prize,
    province_walk_forward,
    parse_weekday_archive,
    schedule_for_date,
)


class OrchestratorQualityGateTests(unittest.TestCase):
    def setUp(self):
        self.orchestrator = Orchestrator(model_router=None)
        self.request = (
            "Lập kế hoạch video quảng cáo cà phê đóng chai dài 30 giây. "
            "Cần nghiên cứu, marketing, kịch bản, sản xuất và kiểm duyệt."
        )

    def test_software_deliverable_detection_requires_real_source_artifacts(self):
        request = "Build an iOS personal finance application using Swift."
        self.assertTrue(self.orchestrator._requires_workspace_artifacts(request, {
            "requested_deliverables": [{"item": "iOS finance app"}]
        }))
        self.assertFalse(self.orchestrator._requires_workspace_artifacts(
            "Analyze the market opportunity for personal finance apps.",
            {"requested_deliverables": [{"item": "Market analysis report"}]},
        ))

    def test_software_implementation_step_gets_workspace_write_and_audit_tools(self):
        plan = [{
            "agent_code": "research_08",
            "skill_code": "ios_app_implementation",
            "title": "Implement native iOS finance app",
            "instruction": "Create the Swift app.",
            "execution_tools": [],
        }]
        self.orchestrator.workspace.available_checks = MagicMock(return_value=[
            {"name": "swift_test", "available": True},
            {"name": "ios_build", "available": False},
        ])
        updated, contract = self.orchestrator._ensure_workspace_artifact_tools(
            plan,
            request="Build an iOS personal finance application using Swift and create automated tests.",
            request_contract={"requested_deliverables": [{"item": "iOS finance application"}]},
            capability_matching={},
            max_steps=8,
            language="en",
        )
        tools = updated[0]["execution_tools"]
        self.assertTrue(contract["required"])
        self.assertIn("workspace.write_files", tools)
        self.assertIn("workspace.list_files", tools)
        self.assertIn("workspace.read_file", tools)
        self.assertIn("workspace.run_check", tools)
        self.assertTrue(contract["tests_required"])
        self.assertIn("swift_test", contract["recommended_checks"])
        self.assertIn("MANDATORY SOURCE DELIVERY", updated[0]["instruction"])

    def test_implementation_step_is_recovered_from_validated_capability_match(self):
        plan = [{
            "agent_code": "executive_03",
            "skill_code": "task_decomposition",
            "title": "Coordinate the project",
            "instruction": "Coordinate the requested work.",
            "execution_tools": [],
        }]
        self.orchestrator.workspace.available_checks = MagicMock(return_value=[])
        updated, contract = self.orchestrator._ensure_workspace_artifact_tools(
            plan,
            request="Build an iOS personal finance application using Swift.",
            request_contract={"requested_deliverables": [{"item": "iOS app"}]},
            capability_matching={
                "required_capabilities": [{
                    "candidate_agent_codes": ["research_08"],
                    "candidate_skill_codes": ["ios_app_implementation"],
                }]
            },
            max_steps=8,
            language="vi",
        )
        self.assertTrue(contract["implementation_step_added"])
        implementation = next(
            step for step in updated if step["skill_code"] == "ios_app_implementation"
        )
        self.assertEqual(implementation["agent_code"], "research_08")
        self.assertIn("workspace.write_files", implementation["execution_tools"])

    def test_implementation_step_is_recovered_when_planner_falls_back(self):
        plan = [{
            "agent_code": "executive_03",
            "skill_code": "task_decomposition",
            "title": "General task analysis and recovery",
            "instruction": "Create a website.",
            "execution_tools": [],
        }]
        self.orchestrator.workspace.available_checks = MagicMock(return_value=[
            {"name": "node_test", "available": True},
            {"name": "node_build", "available": True},
        ])

        updated, contract = self.orchestrator._ensure_workspace_artifact_tools(
            plan,
            request=(
                "Build a responsive React TypeScript Vite e-commerce website "
                "with automated tests."
            ),
            request_contract={
                "requested_deliverables": [{"item": "React TypeScript website"}],
            },
            capability_matching={},
            max_steps=8,
            language="en",
        )

        implementation = next(
            step for step in updated
            if step["skill_code"] == "frontend_app_implementation"
        )
        self.assertTrue(contract["implementation_step_added"])
        self.assertEqual(implementation["agent_code"], "research_08")
        self.assertIn("workspace.write_files", implementation["execution_tools"])
        self.assertIn("workspace.run_check", implementation["execution_tools"])
        self.assertIn("node_build", contract["recommended_checks"])
        self.assertNotIn(
            "task_decomposition",
            {step["skill_code"] for step in updated},
        )

    def test_data_url_fallback_uses_research_and_data_agents(self):
        plan = self.orchestrator._fallback_plan(
            "Analyze 180 historical lottery rows from "
            "https://www.example.test/lottery.html and create CSV statistics.",
            5,
        )

        self.assertEqual(
            [step["agent_code"] for step in plan],
            ["research_01", "research_05"],
        )
        self.assertEqual(plan[0]["skill_code"], "web_research_brief")
        self.assertEqual(plan[1]["skill_code"], "data_analysis")
        self.assertTrue(plan[0]["research_queries"])

    def test_minhngoc_parser_requires_three_complete_provinces(self):
        parsed = parse_minhngoc_page(
            "TRỰC TIẾP XỔ SỐ Miền Nam - 30/12/2026 "
            "Đồng Nai L: X "
            + " ".join(["123456"] * 18)
            + " Cần Thơ L: X "
            + " ".join(["234567"] * 18)
            + " Sóc Trăng L: X "
            + " ".join(["345678"] * 18)
            + " Normal 2 số"
        )
        self.assertTrue(parsed["complete"])
        self.assertEqual(parsed["date"], "30/12/2026")
        self.assertEqual(len(parsed["provinces"]), 3)
        csv_text, report = build_analysis(parsed)
        self.assertIn("Giải tám,123456", csv_text)
        self.assertIn("Giải tư,123456", csv_text)
        self.assertTrue(report["complete"])

    def test_province_history_targets_tomorrow_schedule_and_backtests(self):
        current = __import__("datetime").datetime(2026, 12, 30)
        tomorrow = __import__("datetime").datetime(2026, 12, 31)
        self.assertEqual(
            schedule_for_date(tomorrow),
            ("An Giang", "Bình Thuận", "Tây Ninh"),
        )
        urls = province_history_urls("Tây Ninh", current, 10)
        self.assertEqual(len(urls), 10)
        self.assertIn("/tay-ninh/", urls[0])

        draws = [
            {
                "date": f"2026-{index:02d}-01",
                "numbers": ["01"],
                "two_digits": ["01", "02"],
                "prizes": ["Giải tám", "Giải bảy"],
            }
            for index in range(1, 11)
        ]
        stats = province_walk_forward(draws)
        self.assertEqual(stats["draw_count"], 10)
        self.assertEqual(
            stats["confidence"],
            "INSUFFICIENT_FOR_STRONG_FORECAST",
        )
        self.assertLessEqual(len(stats["forecast_candidates"]), 10)

    def test_weekday_archive_extracts_three_provinces_per_draw(self):
        numbers = " ".join(["123456"] * 18)
        text = (
            "Thứ năm 24/12/2026 Giải tám Giải bảy Giải sáu Giải năm "
            "Giải tư Giải ba Giải nhì Giải nhất Giải Đặc Biệt "
            f"Tây Ninh XSTN - 12K4 {numbers} "
            f"An Giang XSAG - AG-12K4 {numbers} "
            f"Bình Thuận XSBTH - 12K4 {numbers} "
            "Normal 2 số 3"
        )
        parsed = parse_weekday_archive(
            text,
            ("Tây Ninh", "An Giang", "Bình Thuận"),
        )
        self.assertEqual(len(parsed["Tây Ninh"]), 1)
        self.assertEqual(len(parsed["An Giang"]), 1)
        self.assertEqual(len(parsed["Bình Thuận"]), 1)

    def test_special_prize_predictor_returns_six_digits(self):
        draws = [
            {
                "prizes": ["Giải ĐB"],
                "numbers": [number],
            }
            for number in (
                "123456", "123457", "123458", "123459", "223456"
            )
        ]
        prediction = predict_special_prize(draws)
        self.assertRegex(prediction["prediction"], r"^\d{6}$")
        self.assertIn("mean_position_hit_rate", prediction)

    def test_software_checks_follow_actual_workspace_manifest(self):
        self.orchestrator.workspace.list_files = MagicMock(return_value={
            "directory": ".",
            "items": [
                {"path": "package.json", "type": "file"},
                {"path": "src/App.tsx", "type": "file"},
            ],
            "count": 2,
            "truncated": False,
        })

        checks = self.orchestrator._software_checks_for_request(
            "Build a React app with automated tests.",
            99,
        )

        self.assertEqual(checks, ["node_install", "node_build", "node_test"])

    def test_workspace_acceptance_matrix_blocks_shell_only_vietshop(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            orchestrator = Orchestrator(model_router=None)
            orchestrator.workspace = WorkspaceService(Path(temp_dir))
            orchestrator.workspace.write_file(
                51,
                "package.json",
                json.dumps({"scripts": {"build": "vite build"}}),
            )
            orchestrator.workspace.write_file(
                51,
                "src/App.tsx",
                "export default function App(){return <h1>VietShop</h1>}",
            )
            validation = orchestrator._validate_workspace_artifacts(
                request=(
                    "Build a React TypeScript Vite e-commerce website with "
                    "cart, checkout, voucher, orders, search and automated tests."
                ),
                request_contract={},
                plan=[{
                    "agent_code": "research_08",
                    "skill_code": "frontend_app_implementation",
                }],
                specialist_results=[],
                project_id=51,
            )

        self.assertEqual(validation["status"], "REVIEW_REQUIRED")
        self.assertTrue(any(
            check["name"] == "web_entry_html"
            and check["status"] == "FAIL"
            for check in validation["acceptance_checks"]
        ))
        self.assertTrue(any(
            check["name"] == "ecommerce_cart"
            and check["status"] == "FAIL"
            for check in validation["acceptance_checks"]
        ))

    def test_task_profile_requires_expert_software_delivery(self):
        profile = self.orchestrator._task_profile(
            "Build a SwiftUI iOS personal finance app with budget, goals, "
            "receipt photos, tests and Xcode build.",
            {
                "requested_deliverables": [{"item": "iOS app"}],
                "functional_requirements": [
                    {"item": f"feature {index}"} for index in range(10)
                ],
                "explicit_constraints": [{"item": "SwiftUI iOS"}],
            },
        )

        self.assertEqual(profile["domain"], "software_delivery")
        self.assertEqual(profile["complexity"], "complex")
        self.assertEqual(profile["quality_threshold"], 0.95)
        self.assertIn("ios", profile["platforms"])
        self.assertIn("test_engineer", profile["required_experts"])
        self.assertIn("build_pass", profile["hard_checks"])

    def test_task_profile_treats_regulated_advice_as_human_handoff(self):
        profile = self.orchestrator._task_profile(
            "Analyze medical tax and investment options for a patient.",
        )
        self.assertEqual(profile["domain"], "regulated_advisory")
        self.assertIn(
            "human_professional_handoff",
            profile["required_experts"],
        )
        self.assertEqual(profile["quality_threshold"], 1.0)

    def test_software_repair_loop_uses_real_check_failure_then_rechecks(self):
        orchestrator = Orchestrator(model_router=None)
        orchestrator.workspace.list_files = MagicMock(return_value={
            "directory": ".",
            "items": [
                {"path": "package.json", "type": "file", "size_bytes": 100},
                {"path": "src/App.tsx", "type": "file", "size_bytes": 500},
            ],
            "count": 2,
            "truncated": False,
        })
        failed = [{
            "tool": "workspace.run_check",
            "status": "FAIL",
            "result": {
                "check": "node_build",
                "status": "FAIL",
                "stderr": "Cannot resolve entry module index.html",
            },
        }]
        passed = [{
            "tool": "workspace.run_check",
            "status": "PASS",
            "result": {
                "check": "node_build",
                "status": "PASS",
            },
        }]
        orchestrator._run_software_checks = MagicMock(
            side_effect=[failed, passed, passed]
        )
        orchestrator.tool_execution.execute = AsyncMock(return_value=(
            "Added index.html and repaired the app.",
            "local",
            [{
                "tool": "workspace.write_files",
                "status": "PASS",
                "result": {"written": True, "written_count": 1},
            }],
        ))

        result, provider, trace = asyncio.run(
            orchestrator._repair_software_artifacts(
                request="Build a React website with automated tests.",
                request_contract={},
                step={
                    "title": "Implement React app",
                    "execution_tools": [
                        "workspace.write_files",
                        "workspace.read_file",
                        "workspace.run_check",
                    ],
                },
                skill={"code": "frontend_app_implementation"},
                agent={"code": "research_08"},
                provider="local",
                language="en",
                project_id=77,
                prior_result="Initial implementation.",
                prior_trace=[],
                system_prompt="Implement the app.",
            )
        )

        self.assertIn("node_build: PASS", result)
        self.assertEqual(provider, "local")
        self.assertTrue(orchestrator.tool_execution.execute.await_count >= 1)
        self.assertTrue(any(
            item.get("result", {}).get("check") == "node_build"
            and item.get("result", {}).get("status") == "PASS"
            for item in trace
        ))

    def test_workspace_artifact_gate_blocks_text_only_software_result(self):
        self.orchestrator.workspace.list_files = MagicMock(return_value={
            "directory": ".",
            "items": [],
            "count": 0,
            "truncated": False,
        })
        plan = [{
            "agent_code": "research_08",
            "skill_code": "ios_app_implementation",
            "title": "Implement native iOS finance app",
            "instruction": "Create source code.",
            "execution_tools": ["workspace.write_files"],
        }]
        validation = self.orchestrator._validate_workspace_artifacts(
            request="Build an iOS personal finance application using Swift and create automated tests.",
            request_contract={"requested_deliverables": [{"item": "iOS finance application"}]},
            plan=plan,
            specialist_results=[{
                "agent": {"code": "research_08", "department": "research"},
                "title": "Implement native iOS finance app",
                "result": "The app has been designed.",
            }],
            project_id=42,
        )
        self.assertEqual(validation["status"], "REVIEW_REQUIRED")
        self.assertTrue(any("No source-code file" in item for item in validation["blocking_issues"]))
        self.assertTrue(any("No automated tests" in item for item in validation["blocking_issues"]))

    def test_workspace_artifact_gate_accepts_real_swift_package_and_test_files(self):
        self.orchestrator.workspace.list_files = MagicMock(return_value={
            "directory": ".",
            "items": [
                {"path": "Package.swift", "type": "file", "size_bytes": 300},
                {"path": "Sources/ExpenseApp/App.swift", "type": "file", "size_bytes": 1200},
                {"path": "Tests/ExpenseAppTests/ExpenseAppTests.swift", "type": "file", "size_bytes": 800},
            ],
            "count": 3,
            "truncated": False,
        })
        plan = [{
            "agent_code": "research_08",
            "skill_code": "ios_app_implementation",
            "title": "Implement native iOS finance app",
            "instruction": "Create source code and tests.",
            "execution_tools": ["workspace.write_files"],
        }]
        validation = self.orchestrator._validate_workspace_artifacts(
            request="Build an iOS personal finance application using Swift and create automated tests.",
            request_contract={"requested_deliverables": [{"item": "iOS finance application"}]},
            plan=plan,
            specialist_results=[],
            project_id=42,
        )
        self.assertEqual(validation["status"], "PASS")
        self.assertEqual(len(validation["source_files"]), 2)
        self.assertEqual(len(validation["test_files"]), 1)

    def test_final_timeline_is_revalidated_after_claim_repair(self):
        # The first LLM timeline repair passed, but a later claim-safety rewrite
        # left gaps. The final pre-render pass must normalize the altered rows.
        rewritten_output = (
            "SCENE 01 | TIME_RANGE: 0-5 seconds | VISUAL: Opening bottle shot | "
            "VO: A quiet start to the day.\n"
            "SCENE 02 | TIME_RANGE: 8-12 seconds | VISUAL: Coffee being poured | "
            "VO: Take a moment for yourself.\n"
            "SCENE 03 | TIME_RANGE: 14-21 seconds | VISUAL: Closing product shot | "
            "VO: Find your own coffee moment.\n"
            "TOTAL_DURATION_SECONDS: 21\n"
            "SCENE_TIMELINE_VALIDATION_STATUS: PASS\n"
            "SCENE_TIMELINE_NORMALIZATION_STATUS: LLM_REPAIRED"
        )

        output, report, status = self.orchestrator._finalize_production_timeline(
            rewritten_output,
            30,
            "LLM_REPAIRED",
        )

        self.assertEqual(report["status"], "PASS", report)
        self.assertEqual(report["rows"][0]["start"], 0)
        self.assertEqual(report["rows"][-1]["end"], 30)
        self.assertEqual(status, "DETERMINISTIC_NORMALIZED")
        self.assertIn("SCENE_TIMELINE_VALIDATION_STATUS: PASS", output)
        self.assertIn("SCENE_TIMELINE_NORMALIZATION_STATUS: DETERMINISTIC_NORMALIZED", output)
        self.assertNotIn("TOTAL_DURATION_SECONDS: 21", output)

    def test_final_timeline_does_not_repair_missing_visual_or_vo(self):
        incomplete_output = (
            "SCENE 01 | TIME_RANGE: 0-10 seconds | VISUAL: Opening shot | "
            "VO: Welcome.\n"
            "SCENE 02 | TIME_RANGE: 10-21 seconds | VISUAL: Closing shot"
        )

        output, report, status = self.orchestrator._finalize_production_timeline(
            incomplete_output,
            30,
            "LLM_REPAIRED",
        )

        self.assertEqual(report["status"], "FAIL")
        self.assertEqual(status, "FAILED")
        self.assertIn("missing VO field", " ".join(report["errors"]))
        self.assertIn("SCENE_TIMELINE_VALIDATION_STATUS: FAIL", output)

    def test_video_request_does_not_force_a_hardcoded_team(self):
        proposed_plan = [{
            "agent_code": "production_01",
            "skill_code": "video_timeline",
            "title": "Create the requested production timeline",
            "instruction": "Create only the timeline required by this request.",
        }]

        plan, source = self.orchestrator._enforce_required_coverage(
            proposed_plan, self.request, max_steps=5
        )

        self.assertEqual(plan, proposed_plan)
        self.assertEqual(source, "project_manager")

    def test_non_ad_business_videos_use_the_production_pipeline(self):
        self.assertTrue(
            self.orchestrator._is_video_ad_request(
                "Tạo video giới thiệu doanh nghiệp bất động sản dài 60 giây."
            )
        )
        self.assertTrue(
            self.orchestrator._is_video_ad_request(
                "Create a skincare product demo video, 30 seconds."
            )
        )
        self.assertFalse(
            self.orchestrator._is_video_ad_request(
                "How do I export an existing video file?"
            )
        )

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
                "result": (
                    "Shot 1: 3 seconds. Shot 2: 7 seconds. "
                    "TOTAL_DURATION_SECONDS: 60"
                )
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
            []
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
                "result": (
                    "Shot 1: 3 seconds. Shot 2: 7 seconds. "
                    "TOTAL_DURATION_SECONDS: 30"
                )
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
            [],
            final_result="Kết quả cuối: video 30 giây."
        )

        self.assertTrue(gate["approved"])
        self.assertEqual(gate["status"], "APPROVED")


    def test_total_duration_parser_ignores_shot_lengths(self):
        self.assertEqual(
            self.orchestrator._extract_declared_total_durations_seconds(
                "Shot 1: 3 seconds. Shot 2: 7 seconds. Shot 3: 11 seconds."
            ),
            []
        )
        self.assertEqual(
            self.orchestrator._extract_declared_total_durations_seconds(
                "Shot 1: 3 seconds. TOTAL_DURATION_SECONDS: 30"
            ),
            [30]
        )
        self.assertEqual(
            self.orchestrator._extract_declared_total_durations_seconds(
                "TỔNG THỜI LƯỢNG VIDEO: 30 giây"
            ),
            [30]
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

    def test_request_contract_only_accepts_exact_user_quoted_deliverables_and_constraints(self):
        request = (
            "Analyze quarterly sales data and include exactly three recommendations."
        )
        contract = self.orchestrator._validate_request_contract(
            request,
            {
                "objective": "Analyze sales performance.",
                "requested_deliverables": [
                    {
                        "item": "A sales performance analysis",
                        "source_quote": "Analyze quarterly sales data",
                    },
                    {
                        "item": "A project schedule",
                        "source_quote": "Finish the project in two weeks",
                    },
                ],
                "explicit_constraints": [
                    {
                        "item": "Exactly three recommendations",
                        "source_quote": "exactly three recommendations",
                    },
                    {
                        "item": "Total execution time under one hour",
                        "source_quote": "under one hour",
                    },
                ],
                "assumptions": [{"item": "Use the supplied quarterly dataset"}],
                "default_decisions": [{
                    "item": "Currency",
                    "chosen_value": "Use the dataset's currency",
                    "reason": "Avoid mixing units",
                }],
            },
        )

        self.assertEqual(len(contract["requested_deliverables"]), 1)
        self.assertEqual(len(contract["explicit_constraints"]), 1)
        self.assertEqual(
            contract["explicit_constraints"][0]["source_quote"],
            "exactly three recommendations",
        )
        self.assertEqual(len(contract["rejected_unsubstantiated_requirements"]), 2)
        self.assertTrue(contract["assumptions"])
        self.assertTrue(contract["default_decisions"])

    def test_distinct_functional_requirements_cannot_reuse_one_broad_source_quote(self):
        request = (
            "Build an iOS personal finance application. It must support income and "
            "expense tracking, monthly budgets, and reports."
        )
        contract = self.orchestrator._validate_request_contract(
            request,
            {
                "objective": "Build an iOS personal finance application.",
                "requested_deliverables": [{
                    "item": "An iOS personal finance application",
                    "source_quote": "Build an iOS personal finance application",
                }],
                "functional_requirements": [
                    {"item": "Income and expense tracking", "source_quote": "Build an iOS personal finance application"},
                    {"item": "Monthly budgets", "source_quote": "Build an iOS personal finance application"},
                    {"item": "Reports", "source_quote": "Build an iOS personal finance application"},
                ],
                "explicit_constraints": [{"item": "iOS", "source_quote": "iOS"}],
            },
        )

        self.assertEqual(
            [row["item"] for row in contract["functional_requirements"]],
            ["Income and expense tracking"],
        )
        rejected = contract["rejected_unsubstantiated_requirements"]
        self.assertEqual(len(rejected), 2)
        self.assertTrue(all(row["field"] == "functional_requirements" for row in rejected))
        self.assertTrue(all("reuses the same broad source_quote" in row["reason"] for row in rejected))

    def test_request_quote_validation_tolerates_unicode_accents_and_punctuation(self):
        request = (
            "Hãy xây dựng một ứng dụng iOS chuyên quản lý tài chính cá nhân. "
            "Ứng dụng cần quản lý thu chi, ngân sách, thống kê, biểu đồ, tài khoản và báo cáo."
        )
        contract = self.orchestrator._validate_request_contract(
            request,
            {
                "objective": "Xây dựng ứng dụng iOS quản lý tài chính cá nhân.",
                "requested_deliverables": [{
                    "item": "Ứng dụng iOS quản lý tài chính cá nhân",
                    "source_quote": "Hay xay dung mot ung dung iOS chuyen quan ly tai chinh ca nhan",
                }],
                "explicit_constraints": [{
                    "item": "Quản lý thu chi, ngân sách và báo cáo",
                    "source_quote": "Ứng dụng cần quản lý thu chi ngân sách thống kê biểu đồ tài khoản và báo cáo",
                }],
            },
        )

        self.assertEqual(len(contract["requested_deliverables"]), 1)
        self.assertEqual(len(contract["explicit_constraints"]), 1)
        self.assertFalse(contract["rejected_unsubstantiated_requirements"])

    def test_personal_finance_functions_are_verified_as_separate_requirements(self):
        request = (
            "Hãy xây dựng một ứng dụng iOS chuyên quản lý tài chính cá nhân. "
            "Ứng dụng cần quản lý thu chi, ngân sách, thống kê, biểu đồ, tài khoản và báo cáo. "
            "Hãy tự phân tích nghiệp vụ, xác định chức năng, kiến trúc, các đầu ra cần tạo "
            "và kế hoạch triển khai."
        )
        contract = self.orchestrator._validate_request_contract(
            request,
            {
                "objective": "Xây dựng ứng dụng iOS quản lý tài chính cá nhân.",
                "requested_deliverables": [
                    {
                        "item": "Ứng dụng iOS quản lý tài chính cá nhân",
                        "source_quote": "ứng dụng iOS chuyên quản lý tài chính cá nhân",
                    },
                    {"item": "Phân tích nghiệp vụ", "source_quote": "phân tích nghiệp vụ"},
                    {"item": "Xác định chức năng", "source_quote": "xác định chức năng"},
                    {"item": "Thiết kế kiến trúc", "source_quote": "kiến trúc"},
                    {"item": "Liệt kê các đầu ra cần tạo", "source_quote": "các đầu ra cần tạo"},
                    {"item": "Lập kế hoạch triển khai", "source_quote": "kế hoạch triển khai"},
                ],
                "functional_requirements": [
                    {"item": "Quản lý thu chi", "source_quote": "quản lý thu chi"},
                    {"item": "Quản lý ngân sách", "source_quote": "ngân sách"},
                    {"item": "Thống kê", "source_quote": "thống kê"},
                    {"item": "Biểu đồ", "source_quote": "biểu đồ"},
                    {"item": "Quản lý tài khoản", "source_quote": "tài khoản"},
                    {"item": "Báo cáo", "source_quote": "báo cáo"},
                ],
                "explicit_constraints": [{
                    "item": "Nền tảng iOS",
                    "source_quote": "iOS",
                }],
            },
        )

        self.assertEqual(len(contract["requested_deliverables"]), 6)
        self.assertEqual(len(contract["functional_requirements"]), 6)
        self.assertEqual(len(contract["explicit_constraints"]), 1)
        self.assertFalse(contract["rejected_unsubstantiated_requirements"])
        self.assertEqual(contract["verified_requirement_count"], 13)

    def test_invalid_function_quote_is_quarantined_without_invalidating_grounded_request(self):
        class FakeRouter:
            def __init__(self):
                self.calls = 0

            async def generate(self, prompt, provider="auto", system="", json_mode=False):
                self.calls += 1
                return (
                    json.dumps({
                        "objective": "Build an iOS personal finance application.",
                        "requested_deliverables": [{
                            "item": "An iOS personal finance application",
                            "source_quote": "Build an iOS personal finance application",
                        }],
                        "functional_requirements": [
                            {
                                "item": "Income and expense management",
                                "source_quote": "income and expenses",
                            },
                            {
                                "item": "Multi-currency support",
                                "source_quote": "multi-currency support",
                            },
                        ],
                        "explicit_constraints": [{
                            "item": "iOS platform",
                            "source_quote": "iOS",
                        }],
                        "assumptions": [],
                        "default_decisions": [],
                        "blocking_questions": [],
                        "success_criteria": [],
                        "execution_strategy": "Analyze, design, implement and test.",
                    }),
                    "local",
                )

        router = FakeRouter()
        self.orchestrator.models = router
        result = asyncio.run(
            self.orchestrator._analyze_request_for_project(
                request=(
                    "Build an iOS personal finance application with income and expenses."
                ),
                provider="local",
                language="en",
            )
        )

        self.assertEqual(result["status"], "ANALYZED")
        self.assertEqual(router.calls, 4)
        self.assertEqual(result["coverage_diagnostics"]["status"], "INVALID_RESPONSE")
        self.assertEqual(result["coverage_diagnostics"]["passes_completed"], 2)
        self.assertEqual(
            result["request_analysis"]["validation"]["grounding_status"],
            "PARTIAL",
        )
        self.assertEqual(
            len(result["request_contract"]["functional_requirements"]),
            1,
        )
        self.assertEqual(
            len(result["request_contract"]["rejected_unsubstantiated_requirements"]),
            1,
        )
        self.assertEqual(
            result["grounding_diagnostics"]["validation_status"],
            "PARTIAL",
        )
        self.assertEqual(
            result["grounding_diagnostics"]["verified_counts"]["functional_requirements"],
            1,
        )

    def test_explicit_swift_language_is_recovered_as_a_constraint_not_an_assumption(self):
        request = "Build an iOS personal finance application using Swift."
        contract = self.orchestrator._validate_request_contract(
            request,
            {
                "objective": "Build an iOS personal finance application using Swift.",
                "requested_deliverables": [{
                    "item": "iOS personal finance application",
                    "source_quote": "iOS personal finance application",
                }],
                "explicit_constraints": [{
                    "item": "iOS platform",
                    "source_quote": "iOS",
                }],
                "assumptions": [{
                    "item": "Programming language Swift is used",
                    "reason": "A technical suggestion.",
                }],
            },
        )

        recovered = self.orchestrator._recover_explicit_platform_constraints(
            request, contract
        )

        self.assertEqual(
            [row["source_quote"] for row in recovered["explicit_constraints"]],
            ["iOS", "Swift"],
        )
        self.assertEqual(recovered["assumptions"], [])
        self.assertEqual(recovered["verified_requirement_count"], 3)
        self.assertTrue(any(
            row.get("status") == "RECLASSIFIED_AS_EXPLICIT_TECHNICAL_CONSTRAINT"
            for row in recovered["reconciled_requirements"]
        ))

    def test_invalid_platform_quote_is_recovered_from_exact_request_token(self):
        request = "Hãy xây dựng một ứng dụng iOS chuyên quản lý tài chính cá nhân."
        contract = self.orchestrator._validate_request_contract(
            request,
            {
                "objective": "Xây dựng ứng dụng tài chính cá nhân.",
                "requested_deliverables": [{
                    "item": "Ứng dụng iOS",
                    "source_quote": "một ứng dụng iOS chuyên quản lý tài chính cá nhân",
                }],
                "explicit_constraints": [{
                    "item": "Nền tảng",
                    "source_quote": "Ứng dụng cần được xây dựng cho nền tảng iOS",
                }],
            },
        )

        recovered = self.orchestrator._recover_explicit_platform_constraints(
            request, contract
        )

        self.assertEqual(
            [row["source_quote"] for row in recovered["explicit_constraints"]],
            ["iOS"],
        )
        self.assertFalse(recovered["rejected_unsubstantiated_requirements"])
        self.assertEqual(
            recovered["reconciled_requirements"][0]["verified_source_quote"],
            "iOS",
        )
        self.assertEqual(recovered["verified_requirement_count"], 2)

    def test_unrequested_storage_service_access_is_not_a_blocking_question(self):
        request = "Build an iOS personal finance application with income and expenses."
        sanitized = self.orchestrator._sanitize_unconfirmed_defaults(
            request,
            {
                "blocking_questions": [{
                    "item": "Cần xác minh quyền truy cập vào dịch vụ lưu trữ dữ liệu",
                    "blocks_execution": True,
                    "blocked_deliverable": "Ứng dụng iOS quản lý tài chính",
                    "reason": "Không có thông tin về quyền truy cập vào dịch vụ lưu trữ dữ liệu.",
                }],
            },
        )

        self.assertEqual(sanitized["blocking_questions"], [])
        self.assertEqual(len(sanitized["non_blocking_clarifications"]), 1)
        question = sanitized["non_blocking_clarifications"][0]
        self.assertFalse(question["blocks_execution"])
        self.assertEqual(question["status"], "NON_BLOCKING")
        self.assertIn("local on-device persistence", question["default_resolution"])

    def test_quality_gate_ignores_a_blocker_not_grounded_in_the_user_request(self):
        request = "Analyze quarterly sales data and show revenue trends."
        tasks = [
            {
                "agent": {"code": "research_01", "department": "research"},
                "result": "The supplied sales data was analyzed and revenue trends were summarized.",
            },
            {
                "agent": {"code": "quality_04", "department": "quality"},
                "result": json.dumps({
                    "decision": "REVIEW_REQUIRED",
                    "blocking_issues": [{
                        "issue": "Total project duration was not specified.",
                        "basis": "EXPLICIT_REQUIREMENT",
                        "request_quote": "total project duration",
                        "evidence_quote": None,
                    }],
                    "checks": [],
                }),
            },
        ]

        gate = self.orchestrator._evaluate_quality_gate(
            request, tasks, [{"agent_code": "research_01"}]
        )

        self.assertTrue(gate["approved"], gate["blocking_issues"])
        self.assertFalse(gate["blocking_issues"])
        self.assertEqual(len(gate["unsubstantiated_qa_blockers"]), 1)

    def test_quality_gate_keeps_a_blocker_tied_to_an_explicit_user_constraint(self):
        request = "Analyze quarterly sales data and include exactly three recommendations."
        tasks = [
            {
                "agent": {"code": "research_01", "department": "research"},
                "result": "The report contains one recommendation.",
            },
            {
                "agent": {"code": "quality_04", "department": "quality"},
                "result": json.dumps({
                    "decision": "REVIEW_REQUIRED",
                    "blocking_issues": [{
                        "issue": "The report contains only one recommendation.",
                        "basis": "EXPLICIT_REQUIREMENT",
                        "request_quote": "exactly three recommendations",
                        "evidence_quote": None,
                    }],
                    "checks": [],
                }),
            },
        ]

        gate = self.orchestrator._evaluate_quality_gate(
            request, tasks, [{"agent_code": "research_01"}]
        )

        self.assertFalse(gate["approved"])
        self.assertTrue(any(
            "only one recommendation" in issue.lower()
            for issue in gate["blocking_issues"]
        ))

    def test_quality_gate_keeps_an_evidence_integrity_issue_with_an_exact_output_quote(self):
        request = "Create compliant advertising copy for a product."
        claim = "Guaranteed to cure every illness."
        tasks = [
            {
                "agent": {"code": "creative_03", "department": "creative"},
                "result": f"Headline: {claim}",
            },
            {
                "agent": {"code": "quality_04", "department": "quality"},
                "result": json.dumps({
                    "decision": "REVIEW_REQUIRED",
                    "blocking_issues": [{
                        "issue": "Unsupported medical claim appears in the headline.",
                        "basis": "EVIDENCE_INTEGRITY",
                        "request_quote": None,
                        "evidence_quote": claim,
                    }],
                    "checks": [],
                }),
            },
        ]

        gate = self.orchestrator._evaluate_quality_gate(
            request, tasks, [{"agent_code": "creative_03"}]
        )

        self.assertFalse(gate["approved"])
        self.assertTrue(any(
            "unsupported medical claim" in issue.lower()
            for issue in gate["blocking_issues"]
        ))

    def test_plan_parser_allows_one_agent_to_own_multiple_sequential_work_items(self):
        agent = self.orchestrator.agents.get("research_01")
        skill_code = agent["skills"][0]
        raw = json.dumps({
            "tasks": [
                {
                    "agent_code": "research_01",
                    "skill_code": skill_code,
                    "title": "Collect source documents",
                    "instruction": "Collect the original source documents.",
                },
                {
                    "agent_code": "research_01",
                    "skill_code": skill_code,
                    "title": "Extract comparable facts",
                    "instruction": "Use the collected documents to extract comparable facts.",
                },
            ],
        })

        plan = self.orchestrator._parse_plan(raw, max_steps=5)

        self.assertEqual(len(plan), 2)
        self.assertEqual(
            [item["agent_code"] for item in plan],
            ["research_01", "research_01"],
        )
        self.assertNotEqual(plan[0]["title"], plan[1]["title"])

    def test_plan_parser_keeps_project_manager_research_queries(self):
        raw = json.dumps({
            "tasks": [{
                "agent_code": "research_01",
                "skill_code": "web_research_brief",
                "title": "Compare primary sources",
                "instruction": "Research each requested point.",
                "research_queries": [
                    "official annual report revenue",
                    "regulatory policy update official source",
                ],
            }],
        })
        plan = self.orchestrator._parse_plan(raw, max_steps=5)

        self.assertEqual(len(plan), 1)
        self.assertEqual(
            plan[0]["research_queries"],
            [
                "official annual report revenue",
                "regulatory policy update official source",
            ],
        )

    def test_project_manager_autonomously_selects_a_generic_workflow_and_research_tools(self):
        request = (
            "Compare revenue growth among three cloud providers using their latest "
            "annual reports. Provide a concise recommendation."
        )
        plan_payload = {
            "request_analysis": {
                "objective": "Compare revenue growth and recommend a provider.",
                "requested_deliverables": [
                    {
                        "item": "A comparative analysis of revenue growth",
                        "source_quote": "Compare revenue growth among three cloud providers",
                    },
                    {
                        "item": "A concise recommendation",
                        "source_quote": "Provide a concise recommendation",
                    },
                ],
                "explicit_constraints": [],
                "assumptions": [{"item": "Use the latest complete annual report available for each provider."}],
                "default_decisions": [{
                    "item": "Comparison period",
                    "chosen_value": "Latest complete annual reporting year common to the providers",
                    "reason": "Allows like-for-like comparison.",
                }],
                "blocking_questions": [],
                "success_criteria": ["Use comparable revenue figures and cite sources."],
                "execution_strategy": "Research official filings, compare growth and independently verify.",
            },
            "tasks": [
                {
                    "agent_code": "research_01",
                    "skill_code": "web_research_brief",
                    "title": "Compare official annual-report revenue disclosures",
                    "instruction": "Read annual reports and extract comparable total revenue figures for the three providers.",
                    "input_summary": "Original request and research scope.",
                    "expected_output": "A comparison table with revenue, reporting year, source URLs and calculation notes.",
                    "research_queries": [
                        "official annual report cloud provider revenue growth",
                        "investor relations annual report total revenue cloud provider",
                    ],
                },
                {
                    "agent_code": "quality_04",
                    "skill_code": "output_validation",
                    "title": "Verify revenue comparisons and citations",
                    "instruction": "Check that the comparison uses source-backed figures and preserves comparability.",
                    "input_summary": "Research comparison and source pages.",
                    "expected_output": "An evidence-based quality review.",
                },
            ],
        }
        research_payload = {
            "status": "ok",
            "queries": [
                {"query": "official annual report cloud provider revenue growth", "status": "ok"},
                {"query": "investor relations annual report total revenue cloud provider", "status": "ok"},
            ],
            "result_count": 1,
            "items": [{
                "source_id": "R1",
                "title": "Official annual report",
                "url": "https://example.com/annual-report",
                "snippet": "Revenue summary",
                "evidence_status": "NEEDS_EVIDENCE",
            }],
            "opened_pages": [{
                "source_id": "R1",
                "url": "https://example.com/annual-report",
                "status": "FETCHED",
                "title": "Annual report",
                "text": "Audited annual report revenue disclosure and reporting period.",
                "characters": 65,
                "sha256": "a" * 64,
            }],
            "opened_page_count": 1,
        }
        captured = {"research_input": None, "queries": None}

        async def fake_skill_execute(
            skill_code,
            input_data,
            model_router,
            provider="auto",
            system=None,
            json_mode=False,
        ):
            if skill_code == "task_decomposition":
                return json.dumps(plan_payload), "local"
            if skill_code == "web_research_brief":
                captured["research_input"] = input_data
                captured["queries"] = input_data["web_research_results"]["queries"]
                return (
                    "Revenue comparison based on official annual reports [R1]. "
                    "Reporting periods and calculation assumptions are stated.",
                    "local",
                )
            if skill_code == "output_validation":
                return json.dumps({
                    "decision": "PASS",
                    "blocking_issues": [],
                    "checks": [{"name": "Evidence and consistency", "status": "PASS"}],
                }), "local"
            raise AssertionError(f"Unexpected skill execution: {skill_code}")

        async def run():
            self.orchestrator.skills.execute = AsyncMock(side_effect=fake_skill_execute)
            self.orchestrator._select_skill_candidates = (
                lambda skills, categories, request, request_analysis, max_per_category=18: [
                    skill for skill in skills
                    if str(skill.get("category") or "uncategorized") in categories
                ]
            )
            async def fake_model_generate(prompt, provider="auto", system="", json_mode=False):
                if "YÊU CẦU GỐC CỦA NGƯỜI DÙNG" in prompt:
                    return (
                        json.dumps({
                            "objective": "Compare revenue growth among three cloud providers and recommend one.",
                            "requested_deliverables": [
                                {
                                    "item": "A comparative analysis of revenue growth",
                                    "source_quote": "Compare revenue growth among three cloud providers",
                                },
                                {
                                    "item": "A concise recommendation",
                                    "source_quote": "Provide a concise recommendation",
                                },
                            ],
                            "explicit_constraints": [],
                            "assumptions": [{
                                "item": "Use the latest complete annual report available for each provider."
                            }],
                            "default_decisions": [{
                                "item": "Comparison period",
                                "chosen_value": "Latest complete annual reporting year common to the providers",
                                "reason": "Allows like-for-like comparison.",
                            }],
                            "blocking_questions": [],
                            "success_criteria": ["Use comparable revenue figures and cite sources."],
                            "execution_strategy": "Research official filings, compare growth and independently verify.",
                        }),
                        "local",
                    )
                if "TÁI LẬP DANH MỤC ĐẦY ĐỦ" in prompt:
                    return (
                        json.dumps({
                            "complete_requirement_inventory": {
                                "requested_deliverables": [
                                    {
                                        "item": "A comparative analysis of revenue growth",
                                        "source_quote": "Compare revenue growth among three cloud providers",
                                    },
                                    {
                                        "item": "A concise recommendation",
                                        "source_quote": "Provide a concise recommendation",
                                    },
                                ],
                                "functional_requirements": [],
                                "explicit_constraints": [],
                            }
                        }),
                        "local",
                    )
                if "CÁC NHÓM NĂNG LỰC CÓ THẬT TRONG CATALOG" in prompt:
                    return (
                        json.dumps({
                            "selected_categories": [
                                {"category": "research_analysis", "reason": "Research is required."},
                                {"category": "qa_security", "reason": "Independent validation is required."},
                            ]
                        }),
                        "local",
                    )
                if "DANH SÁCH SKILL ỨNG VIÊN" in prompt:
                    return (
                        json.dumps({
                            "assignments": [
                                {
                                    "capability": "Research official annual-report disclosures",
                                    "skill_code": "web_research_brief",
                                    "reason": "Produces the requested source-backed research.",
                                },
                                {
                                    "capability": "Independently review the evidence and conclusions",
                                    "skill_code": "output_validation",
                                    "reason": "Validates the requested evidence and conclusions.",
                                },
                            ],
                            "capability_gaps": [],
                        }),
                        "local",
                    )
                if "người thẩm định độc lập" in prompt:
                    return (
                        json.dumps({
                            "reviews": [
                                {
                                    "skill_code": "web_research_brief",
                                    "decision": "KEEP",
                                    "linked_deliverable": "Comparative revenue analysis",
                                    "reason": "The task requires researching official annual reports.",
                                },
                                {
                                    "skill_code": "output_validation",
                                    "decision": "KEEP",
                                    "linked_deliverable": "Evidence-backed recommendation",
                                    "reason": "The task requires independent validation of the evidence.",
                                },
                            ],
                            "capability_gaps": [],
                        }),
                        "local",
                    )
                if "kiểm toán viên độc lập" in prompt.lower():
                    return (
                        json.dumps({
                            "decision": "APPROVE",
                            "critical_issues": [],
                            "observations": [],
                            "repair_instructions": [],
                        }),
                        "local",
                    )
                return "Final recommendation based on the compared evidence.", "local"

            self.orchestrator.models = SimpleNamespace(
                generate=AsyncMock(side_effect=fake_model_generate)
            )
            self.orchestrator.web_research.search_and_open = MagicMock(
                return_value=research_payload
            )
            self.orchestrator._run_team_meeting = AsyncMock(return_value=None)
            events = []
            return await self.orchestrator.run_multi_agent(
                request,
                provider="local",
                on_task_event=lambda status, item: events.append((status, item)),
                project_id=77,
                language="en",
            ), events

        result, events = asyncio.run(run())

        self.assertEqual(result["status"], "COMPLETED")
        self.assertEqual(result["plan_source"], "project_manager")
        self.assertEqual(
            [item["agent_code"] for item in result["plan"]],
            ["research_01", "quality_04"],
        )
        contract = result["request_contract"]
        self.assertEqual(len(contract["requested_deliverables"]), 2)
        self.assertEqual(contract["explicit_constraints"], [])
        self.assertTrue(contract["assumptions"])
        self.assertTrue(contract["default_decisions"])
        research_input = captured["research_input"]
        self.assertEqual(
            research_input["expected_output"],
            "A comparison table with revenue, reporting year, source URLs and calculation notes.",
        )
        self.assertEqual(len(captured["queries"]), 2)
        self.assertIn(
            "Audited annual report revenue disclosure",
            research_input["web_research_results"]["opened_pages"][0]["text"],
        )
        research_task = next(
            item for item in result["tasks"]
            if item.get("stage") == "execution" and item.get("agent", {}).get("code") == "research_01"
        )
        self.assertEqual(research_task["execution_trace"]["status"], "COMPLETED")
        self.assertEqual(
            research_task["execution_trace"]["research_trace"]["opened_page_count"],
            1,
        )
        self.assertTrue(any(
            status == "completed" and item.get("execution_trace")
            for status, item in events
        ))

    def test_failed_qa_check_blocks_even_when_decision_says_pass(self):
        verdict = self.orchestrator._parse_quality_verdict(
            '{"decision":"PASS","blocking_issues":[],"checks":'
            '[{"name":"duration","status":"FAIL","detail":"Expected 30 seconds"}]}'
        )

        self.assertIsNotNone(verdict)
        self.assertEqual(verdict["decision"], "PASS")
        self.assertTrue(verdict["blocking_issues"])
        self.assertIn("duration", verdict["blocking_issues"][0])

    def test_quality_gate_rejects_json_without_verdict_schema(self):
        raw = '{"task_overview":"review completed","video_timeline":[]}'
        self.assertIsNone(self.orchestrator._parse_quality_verdict(raw))

    def test_quality_gate_accepts_contiguous_inclusive_scene_ranges(self):
        tasks = [
            {
                "agent": {"code": "research_01", "department": "research"},
                "result": "Research checklist: market data NEEDS_EVIDENCE."
            },
            {
                "agent": {"code": "marketing_01", "department": "marketing"},
                "result": "Proposed campaign message."
            },
            {
                "agent": {"code": "creative_04", "department": "creative"},
                "result": "30-second creative script."
            },
            {
                "agent": {"code": "production_01", "department": "production"},
                "result": (
                    "Timeline:\n"
                    "1. Opening (0-4 seconds)\n"
                    "2. Product (5-9 seconds)\n"
                    "3. Lifestyle (10-14 seconds)\n"
                    "4. Detail (15-19 seconds)\n"
                    "5. Moment (20-24 seconds)\n"
                    "6. End card (25-29 seconds)"
                )
            },
            {
                "agent": {"code": "quality_04", "department": "quality"},
                "result": '{"decision":"PASS","blocking_issues":[],"checks":[]}'
            }
        ]

        gate = self.orchestrator._evaluate_quality_gate(
            self.request,
            tasks,
            []
        )

        self.assertTrue(gate["approved"])
        self.assertEqual(gate["duration_validation_source"], "contiguous_scene_intervals")

    def test_timeline_duration_parser_supports_end_exclusive_ranges(self):
        timeline = (
            "00:00-00:05\n"
            "00:05-00:10\n"
            "00:10-00:20\n"
            "00:20-00:30"
        )
        self.assertEqual(
            self.orchestrator._extract_timeline_duration_from_ranges(timeline),
            30
        )

    def test_timeline_duration_parser_rejects_gaps_and_nonzero_start(self):
        self.assertIsNone(
            self.orchestrator._extract_timeline_duration_from_ranges(
                "0-4 seconds\n6-9 seconds\n10-29 seconds"
            )
        )
        self.assertIsNone(
            self.orchestrator._extract_timeline_duration_from_ranges(
                "1-5 seconds\n6-29 seconds"
            )
        )

    def test_explicitly_forbidden_product_claim_blocks_pass(self):
        request = (
            "Tạo quảng cáo video cà phê 30 giây. Không được tự khẳng định "
            "cà phê premium, organic, finest beans, tốt cho sức khỏe, "
            "hương vị vượt trội hoặc được nhiều khách hàng tin dùng vì chưa có bằng chứng."
        )
        tasks = [
            {
                "agent": {"code": "marketing_01", "department": "marketing"},
                "result": "Known attributes: This is a premium bottled coffee."
            },
            {
                "agent": {"code": "creative_04", "department": "creative"},
                "result": "Closing line: premium, every sip."
            },
            {
                "agent": {"code": "production_01", "department": "production"},
                "result": "TOTAL_DURATION_SECONDS: 30"
            },
            {
                "agent": {"code": "quality_04", "department": "quality"},
                "result": '{"decision":"PASS","blocking_issues":[],"checks":[]}'
            }
        ]

        gate = self.orchestrator._evaluate_quality_gate(
            request, tasks, []
        )
        self.assertFalse(gate["approved"])
        self.assertTrue(
            any("premium" in issue for issue in gate["blocking_issues"])
        )

    def test_forbidden_claim_in_needs_evidence_list_is_not_public_claim(self):
        request = (
            "Create an ad. Do not claim organic or premium because no proof is available."
        )
        tasks = [
            {
                "agent": {"code": "marketing_01", "department": "marketing"},
                "result": "Premium product attribute: NEEDS_EVIDENCE"
            },
            {
                "agent": {"code": "production_01", "department": "production"},
                "result": "TOTAL_DURATION_SECONDS: 30"
            }
        ]
        self.assertEqual(
            self.orchestrator._find_forbidden_claim_violations(request, tasks),
            []
        )

    def test_negated_claim_warnings_are_not_false_positives(self):
        request = (
            "Không được khẳng định cà phê premium, organic hoặc tốt cho sức khỏe "
            "vì chưa có bằng chứng."
        )
        tasks = [
            {
                "agent": {"code": "marketing_01", "department": "marketing"},
                "result": (
                    "Avoid making unsupported claims about premium, organic, "
                    "finest beans, health benefits, or customer testimonials."
                )
            },
            {
                "agent": {"code": "production_01", "department": "production"},
                "result": (
                    "No claims about premium, organic, finest beans, health benefits, "
                    "or customer testimonials unless evidence exists."
                )
            }
        ]
        self.assertEqual(
            self.orchestrator._find_forbidden_claim_violations(request, tasks),
            []
        )

    def test_evidence_checklist_does_not_hide_a_separate_premium_claim(self):
        request = (
            "Tạo kế hoạch quảng cáo video cà phê đóng chai dài chính xác 30 giây. "
            "Không được tự khẳng định cà phê premium, organic, finest beans, "
            "tốt cho sức khỏe, hương vị vượt trội hoặc được nhiều khách hàng tin dùng "
            "vì chưa có bằng chứng."
        )
        tasks = [
            {
                "agent": {"code": "marketing_01", "department": "marketing"},
                "result": (
                    "- Claims about premium, organic, finest beans, health benefits, "
                    "and customer preferences need evidence and verification."
                )
            },
            {
                "agent": {"code": "creative_04", "department": "creative"},
                "result": (
                    "- 10-15 seconds: Close-up of the coffee bottle, highlighting "
                    "its premium design and packaging.\n"
                    "- Claims about premium, organic, finest beans, and health benefits "
                    "need evidence and verification."
                )
            },
            {
                "agent": {"code": "production_01", "department": "production"},
                "result": "TOTAL_DURATION_SECONDS: 30"
            }
        ]

        violations = self.orchestrator._find_forbidden_claim_violations(
            request, tasks
        )

        self.assertEqual(len(violations), 1)
        self.assertIn("premium", violations[0])
        self.assertIn("premium design", violations[0])
        self.assertNotIn("Claims about premium", violations[0])
        self.assertNotIn("organic", violations[0])
        self.assertNotIn("finest beans", violations[0])
        self.assertNotIn("tot cho suc khoe", violations[0])

    def test_unrelated_negation_does_not_suppress_another_forbidden_claim(self):
        request = (
            "Không được khẳng định cà phê premium hoặc organic vì chưa có bằng chứng."
        )
        tasks = [
            {
                "agent": {"code": "marketing_01", "department": "marketing"},
                "result": "The coffee is not organic, but it has a premium design."
            }
        ]

        violations = self.orchestrator._find_forbidden_claim_violations(
            request, tasks
        )

        self.assertTrue(any("premium" in issue for issue in violations))
        self.assertFalse(any("Tuyên bố bị cấm 'organic'" in issue for issue in violations))

    def test_avoid_using_terms_without_evidence_is_not_a_claim_violation(self):
        request = (
            "Không được khẳng định cà phê premium, organic hoặc tốt cho sức khỏe "
            "vì chưa có bằng chứng."
        )
        warning = (
            'Avoid using terms like "premium," "organic," and "good for health" '
            "without evidence."
        )
        tasks = [
            {"agent": {"code": "marketing_01", "department": "marketing"}, "result": warning},
            {"agent": {"code": "creative_04", "department": "creative"}, "result": warning},
            {"agent": {"code": "production_01", "department": "production"}, "result": warning}
        ]

        self.assertEqual(
            self.orchestrator._find_forbidden_claim_violations(request, tasks),
            []
        )

    def test_warning_sentence_does_not_hide_a_separate_positive_claim(self):
        request = (
            "Không được khẳng định cà phê premium hoặc organic vì chưa có bằng chứng."
        )
        tasks = [
            {
                "agent": {"code": "creative_04", "department": "creative"},
                "result": (
                    'Avoid using terms like "premium" and "organic" without evidence. '
                    "Our bottled coffee has a premium design."
                )
            }
        ]

        violations = self.orchestrator._find_forbidden_claim_violations(
            request, tasks
        )

        self.assertTrue(any("premium" in issue for issue in violations))
        self.assertFalse(any("Tuyên bố bị cấm 'organic'" in issue for issue in violations))

    def test_deterministic_duration_overrides_web_search_qa_objection(self):
        request = "Create a 30-second video advertisement for bottled coffee."
        duration_objection = (
            "Duration verification: While the timeline and script indicate 30 seconds, "
            "the absence of a web search tool means we cannot independently validate this duration."
        )
        tasks = [
            {
                "agent": {"code": "research_01", "department": "research"},
                "result": "List of data to verify: NEEDS_EVIDENCE."
            },
            {
                "agent": {"code": "marketing_01", "department": "marketing"},
                "result": "Proposed concept: a quiet coffee moment."
            },
            {
                "agent": {"code": "creative_04", "department": "creative"},
                "result": "Script: a person opens a bottled coffee and takes a sip."
            },
            {
                "agent": {"code": "production_01", "department": "production"},
                "result": "TOTAL_DURATION_SECONDS: 30"
            },
            {
                "agent": {"code": "quality_04", "department": "quality"},
                "result": json.dumps({
                    "decision": "PASS",
                    "blocking_issues": [duration_objection],
                    "checks": []
                })
            }
        ]

        gate = self.orchestrator._evaluate_quality_gate(
            request, tasks, []
        )

        self.assertTrue(gate["approved"])
        self.assertEqual(gate["duration_validation_source"], "explicit_total_marker")
        self.assertFalse(any("web search" in issue.lower() for issue in gate["blocking_issues"]))

    def test_valid_duration_does_not_hide_unrelated_unsupported_claim(self):
        request = "Create a 30-second video advertisement for bottled coffee."
        tasks = [
            {
                "agent": {"code": "research_01", "department": "research"},
                "result": "Data checklist: NEEDS_EVIDENCE."
            },
            {
                "agent": {"code": "marketing_01", "department": "marketing"},
                "result": "Proposed campaign concept."
            },
            {
                "agent": {"code": "creative_04", "department": "creative"},
                "result": "Voice-over: perfect blend of convenience and quality."
            },
            {
                "agent": {"code": "production_01", "department": "production"},
                "result": "TOTAL_DURATION_SECONDS: 30"
            },
            {
                "agent": {"code": "quality_04", "department": "quality"},
                "result": json.dumps({
                    "decision": "PASS",
                    "blocking_issues": [{
                        "issue": "Unsupported public-facing claim: perfect blend of convenience and quality.",
                        "basis": "EVIDENCE_INTEGRITY",
                        "evidence_quote": "perfect blend of convenience and quality"
                    }],
                    "checks": []
                })
            }
        ]

        gate = self.orchestrator._evaluate_quality_gate(
            request, tasks, []
        )

        self.assertFalse(gate["approved"])
        self.assertTrue(
            any("perfect blend of convenience and quality" in issue.lower()
                for issue in gate["blocking_issues"])
        )

    def test_actual_forbidden_product_assertion_still_blocks(self):
        request = (
            "Không được khẳng định cà phê premium hoặc organic vì chưa có bằng chứng."
        )
        tasks = [
            {
                "agent": {"code": "marketing_01", "department": "marketing"},
                "result": "Our premium bottled coffee is organic."
            }
        ]
        violations = self.orchestrator._find_forbidden_claim_violations(
            request, tasks
        )
        self.assertTrue(violations)
        self.assertTrue(any("premium" in issue for issue in violations))
        self.assertTrue(any("organic" in issue for issue in violations))

    def test_forbidden_claim_extractor_handles_vietnamese_and_english(self):
        request = (
            "Không được khẳng định cà phê premium, organic, finest beans "
            "hoặc tốt cho sức khỏe vì chưa có thông tin chứng minh."
        )
        self.assertEqual(
            self.orchestrator._extract_explicitly_forbidden_claims(request),
            ["premium", "organic", "finest beans", "tot cho suc khoe"]
        )

    def test_invalid_quality_json_does_not_pass(self):
        tasks = [
            {
                "agent": {"code": "creative_04", "department": "creative"},
                "result": "Kịch bản video quảng cáo dài 30 giây."
            },
            {
                "agent": {"code": "production_01", "department": "production"},
                "result": "TOTAL_DURATION_SECONDS: 30"
            },
            {
                "agent": {"code": "quality_04", "department": "quality"},
                "result": "Looks good. Approved!"
            }
        ]

        gate = self.orchestrator._evaluate_quality_gate(
            self.request,
            tasks,
            []
        )

        self.assertFalse(gate["approved"])
        self.assertEqual(gate["qa_decision"], "INVALID")



class CapabilityMatchingTests(unittest.TestCase):
    def setUp(self):
        self.orchestrator = Orchestrator(model_router=None)
        self.orchestrator.models = MagicMock()
        self.orchestrator.models.generate = AsyncMock()

    def _run_matching(self):
        category_response = (
            json.dumps({
                "selected_categories": [
                    {"category": "research_analysis", "reason": "The tests use research Skills."},
                    {"category": "marketing_seo", "reason": "The tests include a tangential SEO Skill."},
                    {"category": "qa_security", "reason": "The tests include validation Skills."},
                ]
            }),
            "local",
        )
        queued_responses = list(self.orchestrator.models.generate.side_effect)
        self.orchestrator.models.generate.side_effect = [
            category_response,
            *queued_responses,
        ]
        # These matcher tests focus on owner/schema/relevance validation. Include
        # every Skill from the model-selected categories so lexical shortlist
        # behavior is tested separately by AdaptiveCapabilityRetrievalTests.
        self.orchestrator._select_skill_candidates = (
            lambda skills, categories, request, request_analysis, max_per_category=18: [
                skill for skill in skills
                if str(skill.get("category") or "uncategorized") in categories
            ]
        )
        return asyncio.run(
            self.orchestrator._match_request_capabilities(
                request=(
                    "Build an iOS personal finance application with income, expenses, "
                    "budgets, analytics, charts, accounts and reports."
                ),
                request_analysis={
                    "objective": "Build an iOS personal finance application.",
                    "requested_deliverables": [{
                        "item": "iOS finance application",
                        "source_quote": "iOS personal finance application",
                    }],
                    "explicit_constraints": [],
                    "execution_strategy": "Analyze the requirements and plan delivery.",
                },
                provider="local",
                language="en",
            )
        )

    def test_test_plan_skill_is_not_substituted_for_automated_test_implementation(self):
        self.orchestrator.models.generate.side_effect = [
            (
                json.dumps({
                    "selected_categories": [{
                        "category": "programming_automation",
                        "reason": "The request requires native app implementation and tests.",
                    }]
                }),
                "local",
            ),
            (
                json.dumps({
                    "assignments": [
                        {
                            "capability": "Implement the native iOS application and its automated tests",
                            "skill_code": "ios_app_implementation",
                            "reason": "This Skill writes app code and tests in the project.",
                        },
                        {
                            "capability": "Prepare an integration test plan",
                            "skill_code": "integration_test_plan",
                            "reason": "A test plan is useful for QA.",
                        },
                    ],
                    "capability_gaps": [],
                }),
                "local",
            ),
            (
                json.dumps({
                    "reviews": [{
                        "skill_code": "ios_app_implementation",
                        "decision": "KEEP",
                        "linked_deliverable": "Native iOS application and automated tests",
                        "reason": "It directly creates source code and executable tests.",
                    }],
                    "capability_gaps": [],
                    "capability_gap_reviews": [],
                }),
                "local",
            ),
        ]
        self.orchestrator._select_skill_candidates = (
            lambda skills, categories, request, request_analysis, max_per_category=18: [
                skill for skill in skills
                if skill.get("code") in {"ios_app_implementation", "integration_test_plan"}
            ]
        )

        result = asyncio.run(
            self.orchestrator._match_request_capabilities(
                request=(
                    "Build an iOS personal finance application using Swift "
                    "and create automated tests."
                ),
                request_analysis={
                    "objective": "Build an iOS personal finance application.",
                    "requested_deliverables": [{
                        "item": "iOS personal finance application",
                        "source_quote": "Build an iOS personal finance application",
                    }],
                    "functional_requirements": [{
                        "item": "Automated tests",
                        "source_quote": "automated tests",
                    }],
                    "explicit_constraints": [{
                        "item": "Swift",
                        "source_quote": "Swift",
                    }],
                    "execution_strategy": "Implement the app and executable tests.",
                },
                provider="local",
                language="en",
            )
        )

        self.assertEqual(result["status"], "MATCHED")
        self.assertEqual(result["selected_skill_codes"], ["ios_app_implementation"])
        self.assertEqual(
            result["diagnostics"]["skipped_plan_only_skills"][0]["skill_code"],
            "integration_test_plan",
        )

    def test_unrequested_backend_api_skill_is_skipped_without_invalidating_other_assignments(self):
        category_response = (
            json.dumps({
                "selected_categories": [
                    {"category": "programming_automation", "reason": "The request requires app implementation."},
                ]
            }),
            "local",
        )
        self.orchestrator.models.generate.side_effect = [
            (
                json.dumps({
                    "assignments": [
                        {
                            "capability": "Implement the native iOS application",
                            "skill_code": "ios_app_implementation",
                            "reason": "The user explicitly requested an iOS application.",
                        },
                        {
                            "capability": "Build a backend API",
                            "skill_code": "backend_api_implementation",
                            "reason": "A backend API is commonly useful for finance apps.",
                        },
                    ],
                    "capability_gaps": [],
                }),
                "local",
            ),
            (
                json.dumps({
                    "reviews": [{
                        "skill_code": "ios_app_implementation",
                        "decision": "KEEP",
                        "linked_deliverable": "Native iOS application",
                        "reason": "Directly produces the requested iOS application.",
                    }],
                    "capability_gaps": [],
                    "capability_gap_reviews": [],
                }),
                "local",
            ),
        ]
        self.orchestrator._select_skill_candidates = (
            lambda skills, categories, request, request_analysis, max_per_category=18: [
                skill for skill in skills
                if skill.get("code") in {"ios_app_implementation", "backend_api_implementation"}
            ]
        )
        original_generate = self.orchestrator.models.generate
        queued = list(self.orchestrator.models.generate.side_effect)
        self.orchestrator.models.generate.side_effect = [category_response, *queued]

        result = asyncio.run(
            self.orchestrator._match_request_capabilities(
                request="Build an iOS personal finance application.",
                request_analysis={
                    "objective": "Build an iOS personal finance application.",
                    "requested_deliverables": [{
                        "item": "iOS application",
                        "source_quote": "iOS personal finance application",
                    }],
                    "functional_requirements": [],
                    "explicit_constraints": [{"item": "iOS platform", "source_quote": "iOS"}],
                },
                provider="local",
                language="en",
            )
        )

        self.assertEqual(result["status"], "MATCHED")
        self.assertEqual(result["selected_skill_codes"], ["ios_app_implementation"])
        self.assertEqual(
            result["diagnostics"]["unrequested_optional_dependencies"][0]["skill_code"],
            "backend_api_implementation",
        )

    def test_capability_gap_is_resolved_when_skill_already_exists_in_catalog(self):
        request_analysis = {
            "requested_deliverables": [{
                "item": "Execution plan",
                "source_quote": "implementation plan",
            }],
            "functional_requirements": [],
            "explicit_constraints": [],
        }
        available_skills = [
            {
                "code": "resource_allocation",
                "name": "Resource Allocation",
                "available_to": ["executive_01"],
            },
            {
                "code": "project_closure",
                "name": "Project Closure",
                "available_to": ["executive_01"],
            },
        ]

        accepted, diagnostics = self.orchestrator._validate_capability_gap_reviews(
            request="Create an implementation plan.",
            request_analysis=request_analysis,
            proposed_gaps=["resource_allocation", "project_closure"],
            raw_reviews=[],
            available_skills=available_skills,
        )

        self.assertEqual(accepted, [])
        self.assertEqual(diagnostics["status"], "PASSED")
        self.assertEqual(diagnostics["review_required_count"], 0)
        self.assertEqual(
            {item["skill_code"] for item in diagnostics["resolved_by_catalog"]},
            {"resource_allocation", "project_closure"},
        )

    def test_gap_reviews_for_skills_already_found_in_catalog_are_ignored(self):
        request = "Build an iOS personal finance application with reports."
        analysis = {
            "requested_deliverables": [{
                "item": "Personal finance application",
                "source_quote": "Build an iOS personal finance application",
            }],
            "functional_requirements": [{
                "item": "Reports",
                "source_quote": "reports",
            }],
            "explicit_constraints": [{"item": "iOS", "source_quote": "iOS"}],
        }
        available_skills = [
            {
                "code": "dependency_audit",
                "name": "Dependency Audit",
                "available_to": ["research_08"],
            },
            {
                "code": "budget_estimation",
                "name": "Budget Estimation",
                "available_to": ["executive_03"],
            },
        ]
        reviews = [
            {"gap": "dependency_audit", "decision": "REJECT", "reason": "Available."},
            {"gap": "budget_estimation", "decision": "REJECT", "reason": "Available."},
        ]

        accepted, diagnostics = self.orchestrator._validate_capability_gap_reviews(
            request=request,
            request_analysis=analysis,
            proposed_gaps=["dependency_audit", "budget_estimation"],
            raw_reviews=reviews,
            available_skills=available_skills,
        )

        self.assertEqual(accepted, [])
        self.assertEqual(diagnostics["status"], "PASSED")
        self.assertEqual(diagnostics["review_required_count"], 0)
        self.assertEqual(diagnostics["validation_errors"], [])
        self.assertEqual(len(diagnostics["resolved_by_catalog"]), 2)
        self.assertEqual(len(diagnostics["ignored_resolved_gap_reviews"]), 2)

    def test_capability_matching_resolves_skill_owners_and_reviews_relevance(self):
        self.orchestrator.models.generate.side_effect = [
            (
                json.dumps({
                    "assignments": [{
                        "capability": "Analyze and interpret financial data",
                        "skill_code": "data_analysis",
                        "reason": "Produces the requested financial analytics.",
                    }],
                    "capability_gaps": [],
                }),
                "local",
            ),
            (
                json.dumps({
                    "reviews": [{
                        "skill_code": "data_analysis",
                        "decision": "KEEP",
                        "linked_deliverable": "Financial statistics and charts",
                        "reason": "Analysis is required to calculate and present the requested financial summaries.",
                    }],
                    "capability_gaps": [],
                }),
                "local",
            ),
        ]

        result = self._run_matching()

        self.assertEqual(result["status"], "MATCHED")
        self.assertIn("research_03", result["selected_agent_codes"])
        self.assertEqual(result["selected_skill_codes"], ["data_analysis"])
        self.assertFalse(result["diagnostics"]["fallback_used"])
        self.assertEqual(result["diagnostics"]["attempt_count"], 1)
        self.assertEqual(result["diagnostics"]["relevance_review"]["status"], "PASSED")
        self.assertEqual(result["diagnostics"]["relevance_review"]["accepted_count"], 1)
        self.assertEqual(self.orchestrator.models.generate.await_count, 3)

    def test_unproposed_relevance_review_rows_do_not_invalidate_valid_assignments(self):
        self.orchestrator.models.generate.side_effect = [
            (
                json.dumps({
                    "assignments": [{
                        "capability": "Analyze and interpret financial data",
                        "skill_code": "data_analysis",
                        "reason": "Produces the requested financial analytics.",
                    }],
                    "capability_gaps": [],
                }),
                "local",
            ),
            (
                json.dumps({
                    "reviews": [
                        {
                            "skill_code": "data_analysis",
                            "decision": "KEEP",
                            "linked_deliverable": "Requested statistics and charts",
                            "reason": "This Skill directly supports the requested analysis output.",
                        },
                        {
                            "skill_code": "ios_app_implementation",
                            "decision": "KEEP",
                            "linked_deliverable": "Native iOS application",
                            "reason": "This row was not part of the validated proposal set.",
                        },
                    ],
                    "capability_gaps": [],
                    "capability_gap_reviews": [],
                }),
                "local",
            ),
        ]

        result = self._run_matching()

        self.assertEqual(result["status"], "MATCHED")
        self.assertEqual(result["selected_skill_codes"], ["data_analysis"])
        review = result["diagnostics"]["relevance_review"]
        self.assertEqual(review["status"], "PASSED")
        self.assertEqual(review["accepted_count"], 1)
        self.assertEqual(len(review["ignored_unexpected_reviews"]), 1)
        self.assertEqual(
            review["ignored_unexpected_reviews"][0]["skill_code"],
            "ios_app_implementation",
        )

    def test_duplicate_same_decision_relevance_reviews_are_deduplicated(self):
        review = {
            "skill_code": "data_analysis",
            "decision": "KEEP",
            "linked_deliverable": "Financial analytics",
            "reason": "Directly supports the requested analytics.",
        }
        self.orchestrator.models.generate.side_effect = [
            (
                json.dumps({
                    "assignments": [{
                        "capability": "Analyze financial data",
                        "skill_code": "data_analysis",
                        "reason": "Produces the requested financial analytics.",
                    }],
                    "capability_gaps": [],
                }),
                "local",
            ),
            (
                json.dumps({
                    "reviews": [review, dict(review)],
                    "capability_gaps": [],
                    "capability_gap_reviews": [],
                }),
                "local",
            ),
        ]

        result = self._run_matching()

        self.assertEqual(result["status"], "MATCHED")
        self.assertEqual(result["selected_skill_codes"], ["data_analysis"])
        review_diagnostics = result["diagnostics"]["relevance_review"]
        self.assertEqual(review_diagnostics["status"], "PASSED")
        self.assertEqual(review_diagnostics["reviewed_count"], 1)
        self.assertEqual(review_diagnostics["accepted_count"], 1)
        self.assertEqual(
            review_diagnostics["ignored_duplicate_reviews"][0]["resolution"],
            "DEDUPLICATED_SAME_DECISION",
        )

    def test_conflicting_duplicate_review_quarantines_only_its_skill(self):
        self.orchestrator.models.generate.side_effect = [
            (
                json.dumps({
                    "assignments": [
                        {
                            "capability": "Analyze financial data",
                            "skill_code": "data_analysis",
                            "reason": "Produces the requested financial analytics.",
                        },
                        {
                            "capability": "Prepare SEO content",
                            "skill_code": "seo_content_brief",
                            "reason": "This assignment is included to test review isolation.",
                        },
                    ],
                    "capability_gaps": [],
                }),
                "local",
            ),
            (
                json.dumps({
                    "reviews": [
                        {
                            "skill_code": "data_analysis",
                            "decision": "KEEP",
                            "linked_deliverable": "Financial analytics",
                            "reason": "Directly supports the requested analytics.",
                        },
                        {
                            "skill_code": "seo_content_brief",
                            "decision": "KEEP",
                            "linked_deliverable": "SEO content",
                            "reason": "One of two contradictory review rows.",
                        },
                        {
                            "skill_code": "seo_content_brief",
                            "decision": "REJECT",
                            "linked_deliverable": "",
                            "reason": "The request does not ask for SEO content.",
                        },
                    ],
                    "capability_gaps": [],
                    "capability_gap_reviews": [],
                }),
                "local",
            ),
        ]

        result = self._run_matching()

        self.assertEqual(result["status"], "PARTIALLY_MATCHED")
        self.assertEqual(result["selected_skill_codes"], ["data_analysis"])
        review_diagnostics = result["diagnostics"]["relevance_review"]
        self.assertEqual(review_diagnostics["status"], "PARTIAL")
        self.assertEqual(review_diagnostics["accepted_count"], 1)
        self.assertEqual(review_diagnostics["rejected_count"], 1)
        self.assertTrue(any(
            item.get("resolution") == "CONFLICT_QUARANTINED_FOR_THIS_SKILL"
            for item in review_diagnostics["ignored_duplicate_reviews"]
        ))

    def test_capability_matching_retries_unknown_skill_once(self):
        self.orchestrator.models.generate.side_effect = [
            (
                json.dumps({
                    "assignments": [{
                        "capability": "Application testing",
                        "skill_code": "not_a_real_skill",
                    }],
                    "capability_gaps": [],
                }),
                "local",
            ),
            (
                json.dumps({
                    "assignments": [{
                        "capability": "Analyze and interpret financial data",
                        "skill_code": "data_analysis",
                        "reason": "Produces the requested financial analytics.",
                    }],
                    "capability_gaps": [],
                }),
                "local",
            ),
            (
                json.dumps({
                    "reviews": [{
                        "skill_code": "data_analysis",
                        "decision": "KEEP",
                        "linked_deliverable": "Financial statistics and charts",
                        "reason": "Analysis is required for these requested outputs.",
                    }],
                    "capability_gaps": [],
                }),
                "local",
            ),
        ]

        result = self._run_matching()

        self.assertEqual(result["status"], "MATCHED")
        self.assertEqual(result["diagnostics"]["attempt_count"], 2)
        self.assertTrue(result["diagnostics"]["retry_performed"])
        self.assertEqual(result["selected_skill_codes"], ["data_analysis"])
        self.assertEqual(self.orchestrator.models.generate.await_count, 4)

    def test_independent_reviewer_rejects_tangential_skills(self):
        self.orchestrator.models.generate.side_effect = [
            (
                json.dumps({
                    "assignments": [
                        {
                            "capability": "SEO content",
                            "skill_code": "seo_content_brief",
                            "reason": "Improve the product website's search ranking.",
                        },
                        {
                            "capability": "Customer sentiment analysis",
                            "skill_code": "sentiment_analysis",
                            "reason": "Analyze customer opinions.",
                        },
                    ],
                    "capability_gaps": [],
                }),
                "local",
            ),
            (
                json.dumps({
                    "reviews": [
                        {
                            "skill_code": "seo_content_brief",
                            "decision": "REJECT",
                            "linked_deliverable": "",
                            "reason": "The user asked for an iOS finance app, not SEO content.",
                        },
                        {
                            "skill_code": "sentiment_analysis",
                            "decision": "REJECT",
                            "linked_deliverable": "",
                            "reason": "Sentiment analysis is not needed to create the requested app features.",
                        },
                    ],
                    "capability_gaps": [],
                }),
                "local",
            ),
        ]

        result = self._run_matching()

        self.assertEqual(result["status"], "FALLBACK_GENERALIST")
        self.assertEqual(result["selected_agent_codes"], ["executive_03"])
        self.assertEqual(result["selected_skill_codes"], ["task_decomposition"])
        review = result["diagnostics"]["relevance_review"]
        self.assertEqual(review["status"], "PASSED")
        self.assertEqual(review["reviewed_count"], 2)
        self.assertEqual(review["accepted_count"], 0)
        self.assertEqual(review["rejected_count"], 2)

    def test_capability_matching_falls_back_instead_of_accepting_irrelevant_legacy_skills(self):
        unrelated_response = (
            json.dumps({
                "required_capabilities": [
                    {
                        "capability": "Create SEO content",
                        "candidate_agent_codes": ["marketing_01"],
                        "candidate_skill_codes": ["seo_content_brief"],
                    },
                    {
                        "capability": "Analyze customer sentiment",
                        "candidate_agent_codes": ["research_06"],
                        "candidate_skill_codes": ["sentiment_analysis"],
                    },
                ],
                "capability_gaps": [],
            }),
            "local",
        )
        self.orchestrator.models.generate.side_effect = [
            unrelated_response,
            unrelated_response,
        ]

        result = self._run_matching()

        self.assertEqual(result["status"], "FALLBACK_GENERALIST")
        self.assertEqual(result["selected_agent_codes"], ["executive_03"])
        self.assertEqual(result["selected_skill_codes"], ["task_decomposition"])
        self.assertTrue(result["diagnostics"]["fallback_used"])
        self.assertEqual(result["diagnostics"]["attempt_count"], 2)
        self.assertIn("required_capabilities", result["diagnostics"]["raw_response_preview"])
        self.assertTrue(any(
            "required_capabilities" in item
            for item in result["diagnostics"]["validation_errors"]
        ))

    def test_legacy_candidate_schema_is_rejected_and_retried(self):
        self.orchestrator.models.generate.side_effect = [
            (
                json.dumps({
                    "required_capabilities": [{
                        "capability": "Create SEO content",
                        "candidate_agent_codes": ["marketing_01"],
                        "candidate_skill_codes": ["seo_content_brief"],
                    }],
                    "capability_gaps": [],
                }),
                "local",
            ),
            (
                json.dumps({
                    "assignments": [{
                        "capability": "Analyze and interpret financial data",
                        "skill_code": "data_analysis",
                        "reason": "Produces analysis needed for the application's requested financial analytics.",
                    }],
                    "capability_gaps": [
                        "Native iOS/Swift implementation is not represented in the current catalog."
                    ],
                }),
                "local",
            ),
            (
                json.dumps({
                    "reviews": [{
                        "skill_code": "data_analysis",
                        "decision": "KEEP",
                        "linked_deliverable": "Financial statistics and charts",
                        "reason": "The app explicitly requires statistics and charts.",
                    }],
                    "capability_gap_reviews": [{
                        "gap": "Native iOS/Swift implementation is not represented in the current catalog.",
                        "decision": "KEEP",
                        "linked_requirement_quote": "iOS personal finance application",
                        "reason": "The selected analytics Skill does not implement the requested native iOS application.",
                    }],
                    "capability_gaps": [],
                }),
                "local",
            ),
        ]

        result = self._run_matching()

        self.assertEqual(result["status"], "PARTIALLY_MATCHED")
        self.assertEqual(
            result["capability_gaps"],
            ["Native iOS/Swift implementation is not represented in the current catalog."],
        )
        self.assertIn("research_03", result["selected_agent_codes"])
        self.assertEqual(result["selected_skill_codes"], ["data_analysis"])
        self.assertTrue(result["diagnostics"]["retry_performed"])
        self.assertEqual(result["diagnostics"]["attempt_count"], 2)
        self.assertIn("assignments", result["diagnostics"]["payload_keys"])


class CapabilityMatchingPromptTests(unittest.TestCase):
    def test_prompt_keeps_complete_catalog_without_repeating_skill_ownership(self):
        from app.core.agent_communication import AgentCommunication

        prompt = AgentCommunication.build_capability_matching_prompt(
            request="Create an application.",
            request_analysis={"objective": "Create an application."},
            agents=[{
                "code": "research_03",
                "name": "Research Analyst",
                "department": "research",
                "role": "analyst",
                "skills": ["data_analysis"],
            }],
            skills=[{
                "code": "data_analysis",
                "name": "Data Analysis",
                "category": "analytics",
                "available_to": ["research_03"],
            }],
        )

        self.assertIn("research_03", prompt)
        self.assertIn("data_analysis", prompt)
        self.assertIn('"assignments"', prompt)
        self.assertIn("Agent sở hữu: research_03", prompt)
        self.assertIn("Backend sẽ tự tra Agent sở hữu", prompt)
        self.assertIn("không cố tạo assignment", prompt)
        self.assertIn('"skill_code"', prompt)
        self.assertNotIn('"agent_code"', prompt)
        self.assertNotIn("Skill sở hữu: data_analysis", prompt)



class TeamMeetingTests(unittest.TestCase):
    def setUp(self):
        self.orchestrator = Orchestrator(model_router=None)

    def test_planned_agents_hold_a_round_table_and_emit_lifecycle_events(self):
        class FakeRouter:
            async def generate(self, prompt, provider="auto", system="", json_mode=False):
                return ("Ý kiến chuyên môn và đầu vào cần bàn giao.", "local")

        self.orchestrator.models = FakeRouter()
        events = []
        plan = [
            {
                "agent_code": "research_01",
                "skill_code": "web_research_brief",
                "title": "Nghiên cứu thị trường",
                "instruction": "Tìm hiểu thị trường và đối thủ."
            },
            {
                "agent_code": "creative_04",
                "skill_code": "video_script",
                "title": "Viết kịch bản",
                "instruction": "Viết nội dung video."
            }
        ]

        async def run_meeting():
            return await self.orchestrator._run_team_meeting(
                request="Làm video quảng cáo",
                plan=plan,
                provider="local",
                project_id=42,
                on_office_event=lambda name, agents, detail: events.append(
                    (name, [agent["code"] for agent in agents], detail)
                )
            )

        meeting = asyncio.run(run_meeting())

        self.assertEqual(meeting["status"], "COMPLETED")
        self.assertEqual(
            [row["agent_code"] for row in meeting["participants"]],
            ["executive_03", "research_01", "creative_04"]
        )
        self.assertEqual(len(meeting["contributions"]), 3)
        self.assertTrue(meeting["minutes"])
        self.assertEqual(
            [item[0] for item in events],
            [
                "MEETING_STARTED",
                "MEETING_SPEAKING", "MEETING_CONTRIBUTION",
                "MEETING_SPEAKING", "MEETING_CONTRIBUTION",
                "MEETING_SPEAKING", "MEETING_CONTRIBUTION",
                "MEETING_ENDED"
            ]
        )
        self.assertEqual(events[0][2]["room_id"], "main_meeting_room")
        self.assertIn("research_01", events[-1][2]["participant_codes"])

    def test_parse_plan_preserves_agent_input_and_expected_deliverable(self):
        raw_plan = json.dumps({
            "tasks": [{
                "agent_code": "research_01",
                "skill_code": "web_research_brief",
                "title": "Thu thập thông số và bằng chứng chất lượng",
                "instruction": "Đối chiếu thông số với nguồn của nhà sản xuất.",
                "input_summary": "Tên model, yêu cầu người dùng và tài liệu hãng.",
                "expected_output": "Bảng thông số có link nguồn và trạng thái xác minh.",
                "estimated_duration_minutes": 42
            }]
        }, ensure_ascii=False)

        plan = self.orchestrator._parse_plan(raw_plan, 4)

        self.assertEqual(len(plan), 1)
        self.assertEqual(
            plan[0]["input_summary"],
            "Tên model, yêu cầu người dùng và tài liệu hãng."
        )
        self.assertEqual(
            plan[0]["expected_output"],
            "Bảng thông số có link nguồn và trạng thái xác minh."
        )
        self.assertEqual(plan[0]["estimated_duration_minutes"], 42)

    def test_meeting_is_skipped_for_single_specialist(self):
        class UnexpectedRouter:
            async def generate(self, *args, **kwargs):
                raise AssertionError("No LLM call is expected for a one-person plan")

        self.orchestrator.models = UnexpectedRouter()
        result = asyncio.run(
            self.orchestrator._run_team_meeting(
                request="Tác vụ đơn giản",
                plan=[{
                    "agent_code": "creative_04",
                    "skill_code": "video_script",
                    "title": "Viết một nội dung",
                    "instruction": "Thực hiện một tác vụ."
                }],
                provider="local"
            )
        )
        self.assertIsNone(result)


if __name__ == "__main__":
    unittest.main()
