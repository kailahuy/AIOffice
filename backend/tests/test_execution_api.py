import unittest
import tempfile
import json
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db import Base
from app.main import _build_resume_state, _local_vn_time, _serialize_project_events, _serialize_project_tasks, download_project_job_logs, download_single_job_log, download_project_report, download_project_excel_report, download_project_pdf_report, get_active_operation, get_company_operations, get_project_execution
from app.models import AgentEvent, Project, Task


class ExecutionApiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.engine = create_engine(
            "sqlite://",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )
        Base.metadata.create_all(bind=cls.engine)
        cls.Session = sessionmaker(bind=cls.engine, autoflush=False, autocommit=False)

    @classmethod
    def tearDownClass(cls):
        Base.metadata.drop_all(bind=cls.engine)
        cls.engine.dispose()

    def setUp(self):
        self.db = self.Session()
        # Each test gets isolated state. The in-memory SQLite engine is shared
        # at class scope, so old RUNNING projects must not leak across tests.
        self.db.query(AgentEvent).delete(synchronize_session=False)
        self.db.query(Task).delete(synchronize_session=False)
        self.db.query(Project).delete(synchronize_session=False)
        self.db.commit()
        self.project = Project(
            title="Product quality assessment",
            request="Assess the quality of product XYZ.",
            status="RUNNING",
        )
        self.db.add(self.project)
        self.db.flush()

        self.task = Task(
            project_id=self.project.id,
            title="Verify manufacturer specifications",
            description="Compare manufacturer specifications with independent evidence.",
            department="research",
            agent_code="research_01",
            status="COMPLETED",
            result="Verified dimensions and warranty from the official product manual.",
        )
        self.db.add(self.task)
        self.db.flush()

        metadata = {
            "project_id": self.project.id,
            "task_id": self.task.id,
            "title": self.task.title,
            "department": "research",
            "skill": "web_research_brief",
            "provider": "local",
            "stage": "execution",
            "action": "Compare the product specifications with source documents.",
            "input_summary": "Product model, user requirements and manufacturer manual.",
            "expected_output": "A sourced specification table with verification labels.",
            "handoff_to": {
                "agent_code": "quality_04",
                "agent_name": "Quality Reviewer",
                "department": "quality",
            },
            "step_number": 1,
            "total_steps": 4,
        }
        self.db.add(AgentEvent(
            agent_code="research_01",
            event_type="TASK_STARTED",
            detail=metadata,
        ))
        self.db.add(AgentEvent(
            agent_code="research_01",
            event_type="TASK_COMPLETED",
            detail=metadata,
        ))
        self.db.commit()

    def tearDown(self):
        self.db.close()

    def test_task_endpoint_serializer_exposes_action_and_handoff_contract(self):
        tasks = _serialize_project_tasks(self.project.id, self.db)
        self.assertEqual(len(tasks), 1)
        task = tasks[0]
        self.assertEqual(task["action"], "Compare the product specifications with source documents.")
        self.assertEqual(task["input_summary"], "Product model, user requirements and manufacturer manual.")
        self.assertEqual(task["expected_output"], "A sourced specification table with verification labels.")
        self.assertEqual(task["handoff_to"]["agent_code"], "quality_04")
        self.assertEqual(task["step_number"], 1)
        self.assertEqual(task["total_steps"], 4)
        self.assertTrue(task["result"])

    def test_single_job_log_contains_exact_input_output_and_research_trace(self):
        execution_trace = {
            "schema_version": "avco.job.v1",
            "job_id": f"{self.project.id}:execution:1:research_01",
            "project_id": self.project.id,
            "stage": "execution",
            "agent_code": "research_01",
            "step_number": 1,
            "status": "COMPLETED",
            "input_snapshot": {
                "original_request": "Review quarterly revenue trends.",
                "web_research_results": {"status": "ok", "items": [{"url": "https://example.com"}]},
            },
            "research_trace": {
                "source": "https://example.com/quarterly-revenue",
                "station_count": 21,
                "analyzed_station_count": 21,
                "total_draw_count": 180,
            },
            "output": {
                "sha256": "a" * 64,
                "characters": 40,
                "preview": "Verified 21 stations and analyzed historical draws.",
            },
            "duration_ms": 1234.5,
            "provider": "local",
        }
        for event in self.db.query(AgentEvent).filter(
            AgentEvent.detail["task_id"].as_integer() == self.task.id
        ).all():
            detail = dict(event.detail or {})
            detail["execution_trace"] = execution_trace
            event.detail = detail
        self.db.commit()

        response = download_single_job_log(
            self.project.id, self.task.id, self.db
        )
        payload = json.loads(response.body.decode("utf-8"))

        self.assertEqual(payload["schema_version"], "avco.job-log.v1")
        self.assertEqual(payload["input_snapshot"]["original_request"], "Review quarterly revenue trends.")
        self.assertEqual(payload["output"], self.task.result)
        self.assertEqual(payload["research_trace"]["station_count"], 21)
        self.assertEqual(payload["job"]["execution_trace"]["duration_ms"], 1234.5)
        self.assertTrue(any(
            event["event_type"] == "TASK_COMPLETED"
            for event in payload["events"]
        ))

    def test_project_log_export_contains_all_job_traces_and_download_url(self):
        execution_trace = {
            "schema_version": "avco.job.v1",
            "job_id": "test-job",
            "stage": "execution",
            "agent_code": "research_01",
            "status": "COMPLETED",
            "input_snapshot": {"original_request": "Test request"},
            "output": {"sha256": "b" * 64, "characters": 10, "preview": "Test output"},
        }
        completed_event = self.db.query(AgentEvent).filter(
            AgentEvent.event_type == "TASK_COMPLETED",
            AgentEvent.detail["task_id"].as_integer() == self.task.id,
        ).first()
        detail = dict(completed_event.detail or {})
        detail["execution_trace"] = execution_trace
        completed_event.detail = detail
        self.db.commit()

        task = next(
            item for item in _serialize_project_tasks(self.project.id, self.db)
            if item["id"] == self.task.id
        )
        self.assertEqual(
            task["log_url"],
            f"/api/projects/{self.project.id}/tasks/{self.task.id}/log.json",
        )
        self.assertEqual(task["execution_trace"]["job_id"], "test-job")

        response = download_project_job_logs(self.project.id, self.db)
        payload = json.loads(response.body.decode("utf-8"))
        self.assertEqual(payload["schema_version"], "avco.project-job-logs.v1")
        self.assertEqual(payload["project"]["id"], self.project.id)
        self.assertEqual(payload["tasks"][0]["execution_trace"]["job_id"], "test-job")

    def test_project_business_report_exports_are_real_documents(self):
        excel_response = download_project_excel_report(self.project.id, self.db)
        pdf_response = download_project_pdf_report(self.project.id, self.db)

        self.assertEqual(
            excel_response.media_type,
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )
        self.assertTrue(excel_response.body.startswith(b"PK"))
        self.assertEqual(pdf_response.media_type, "application/pdf")
        self.assertTrue(pdf_response.body.startswith(b"%PDF"))

    def test_report_timestamp_is_formatted_in_vietnam_timezone(self):
        utc_value = datetime(2026, 12, 8, 3, 0, 0, tzinfo=timezone.utc)
        self.assertEqual(_local_vn_time(utc_value), "08/12/2026 10:00:00")
        self.assertEqual(
            _local_vn_time("2026-12-08T03:00:00+00:00"),
            "08/12/2026 10:00:00",
        )

    def test_task_and_activity_timeline_uses_persisted_start_end_timestamps(self):
        started_at = datetime(2026, 12, 8, 3, 0, 0, tzinfo=timezone.utc)
        ended_at = datetime(2026, 12, 8, 3, 2, 5, tzinfo=timezone.utc)
        timed_task = Task(
            project_id=self.project.id,
            title="Measure product thermal performance",
            description="Review thermal performance measurements.",
            department="quality",
            agent_code="quality_02",
            status="COMPLETED",
            result="Peak temperature was recorded in the test report.",
            created_at=started_at,
        )
        self.db.add(timed_task)
        self.db.flush()
        common = {
            "project_id": self.project.id,
            "task_id": timed_task.id,
            "agent_name": "Performance QA",
            "title": timed_task.title,
            "department": "quality",
            "stage": "execution",
            "action": "Review thermal test measurements and compare them with acceptance limits.",
            "estimated_duration_minutes": 15,
        }
        self.db.add(AgentEvent(
            agent_code="quality_02",
            event_type="TASK_STARTED",
            detail=common,
            created_at=started_at,
        ))
        self.db.add(AgentEvent(
            agent_code="quality_02",
            event_type="TASK_COMPLETED",
            detail=common,
            created_at=ended_at,
        ))
        self.db.commit()

        task = next(
            item for item in _serialize_project_tasks(self.project.id, self.db)
            if item["id"] == timed_task.id
        )
        self.assertEqual(task["started_at"], "2026-12-08T03:00:00+00:00")
        self.assertEqual(task["ended_at"], "2026-12-08T03:02:05+00:00")
        self.assertEqual(task["duration_seconds"], 125)
        self.assertEqual(task["estimated_duration_minutes"], 15)

        activity = next(
            event for event in _serialize_project_events(self.project.id, self.db)
            if event["event_type"] == "TASK_COMPLETED"
            and event["detail"].get("task_id") == timed_task.id
        )
        self.assertEqual(activity["duration_seconds"], 125)
        self.assertEqual(activity["location"], "Phòng kiểm định chất lượng")
        self.assertEqual(activity["created_at"], "2026-12-08T03:02:05+00:00")

    def test_project_execution_endpoint_returns_progress_and_task_chain(self):
        synthesis = Task(
            project_id=self.project.id,
            title="Tổng hợp kết quả và bàn giao báo cáo cuối",
            description="Tổng hợp kết quả Research và Quality Gate.",
            department="executive",
            agent_code="executive_03",
            status="COMPLETED",
            result="Final report: product quality is conditionally acceptable.",
        )
        self.db.add(synthesis)
        self.db.flush()
        synthesis_metadata = {
            "project_id": self.project.id,
            "task_id": synthesis.id,
            "title": synthesis.title,
            "department": "executive",
            "agent_name": "Project Manager",
            "stage": "synthesis",
            "action": "Tổng hợp kết quả và bàn giao báo cáo cuối.",
            "input_summary": "Research và Quality Review.",
            "expected_output": "Báo cáo tổng hợp.",
            "handoff_to": "Người giao việc",
        }
        self.db.add(AgentEvent(
            agent_code="executive_03",
            event_type="TASK_STARTED",
            detail=synthesis_metadata,
        ))
        self.db.add(AgentEvent(
            agent_code="executive_03",
            event_type="TASK_COMPLETED",
            detail=synthesis_metadata,
        ))
        self.db.add(AgentEvent(
            agent_code="research_01",
            event_type="MEETING_ENDED",
            detail={
                "project_id": self.project.id,
                "meeting_id": "test-meeting",
                "room_id": "main_meeting_room",
                "status": "COMPLETED",
                "minutes": "Research presented verified specifications. Quality reviewed the evidence.",
                "participants": [
                    {"agent_code": "executive_03", "name": "Project Manager", "department": "executive"},
                    {"agent_code": "research_01", "name": "Research Director", "department": "research"},
                ],
                "agenda": ["Confirm the goal", "Review evidence", "Agree handoff"],
            },
        ))
        self.db.add(AgentEvent(
            agent_code="executive_03",
            event_type="PROJECT_COMPLETED",
            detail={
                "project_id": self.project.id,
                "quality_gate": {
                    "approved": True,
                    "status": "APPROVED",
                    "blocking_issues": [],
                },
            },
        ))
        self.db.commit()

        snapshot = get_project_execution(self.project.id, self.db)
        self.assertEqual(snapshot["project"]["id"], self.project.id)
        self.assertEqual(snapshot["progress"]["completed"], 2)
        self.assertEqual(snapshot["progress"]["outputs"], 2)
        self.assertEqual(snapshot["tasks"][0]["agent_code"], "research_01")
        self.assertEqual(snapshot["tasks"][0]["handoff_to"]["agent_code"], "quality_04")
        self.assertEqual(snapshot["meeting"]["status"], "COMPLETED")
        self.assertIn("verified specifications", snapshot["meeting"]["minutes"])
        self.assertTrue(snapshot["quality_gate"]["approved"])
        self.assertIn("Final report", snapshot["final_output"]["result"])

    def test_resume_state_reuses_plan_completed_agent_results_and_meeting(self):
        plan = {
            "plan_source": "project_manager",
            "tasks": [{
                "agent_code": "research_01",
                "skill_code": "web_research_brief",
                "title": "Verify product specifications",
                "instruction": "Use manufacturer sources.",
            }],
        }
        planning = Task(
            project_id=self.project.id,
            title="Planning and assignment",
            description="Create a saved execution plan.",
            department="executive",
            agent_code="executive_03",
            status="COMPLETED",
            result=json.dumps(plan),
        )
        self.db.add(planning)
        self.db.flush()
        self.db.add(AgentEvent(
            agent_code="executive_03",
            event_type="TASK_COMPLETED",
            detail={
                "project_id": self.project.id,
                "task_id": planning.id,
                "stage": "planning",
                "provider": "local",
            },
        ))
        self.db.add(AgentEvent(
            agent_code="research_01",
            event_type="MEETING_ENDED",
            detail={
                "project_id": self.project.id,
                "meeting_id": "checkpoint-meeting",
                "status": "COMPLETED",
                "minutes": "The team agreed on the research handoff.",
                "participants": [{"agent_code": "research_01"}],
                "contributions": [{"agent_code": "research_01", "text": "Ready"}],
            },
        ))
        self.db.commit()

        checkpoint = _build_resume_state(self.project.id, self.db)

        self.assertEqual(checkpoint["plan"], plan["tasks"])
        self.assertEqual(checkpoint["plan_source"], "project_manager")
        self.assertEqual(checkpoint["planning_provider"], "local")
        self.assertEqual(checkpoint["completed_steps"]["1"]["result"], self.task.result)
        self.assertEqual(checkpoint["team_meeting"]["minutes"], "The team agreed on the research handoff.")
        self.assertEqual(checkpoint["team_meeting"]["meeting_id"], "checkpoint-meeting")

    def test_resume_state_retries_unverified_workspace_and_quality_steps(self):
        implementation = Task(
            project_id=self.project.id,
            title="Create source files",
            description="Implement the requested website.",
            department="research",
            agent_code="research_08",
            status="COMPLETED",
            result="Tool protocol response without a confirmed write.",
        )
        quality = Task(
            project_id=self.project.id,
            title="Quality Gate",
            description="Review the project.",
            department="quality",
            agent_code="quality_04",
            status="COMPLETED",
            result='{"decision":"REVIEW_REQUIRED"}',
        )
        self.db.add_all([implementation, quality])
        self.db.flush()
        common = {
            "project_id": self.project.id,
            "stage": "execution",
            "provider": "local",
            "execution_tools": [
                "workspace.write_files",
                "workspace.run_check",
            ],
            "tool_trace": [{
                "tool": "workspace.list_files",
                "status": "COMPLETED",
                "result": {"items": []},
            }],
        }
        self.db.add_all([
            AgentEvent(
                agent_code="research_08",
                event_type="TASK_COMPLETED",
                detail={
                    **common,
                    "task_id": implementation.id,
                    "step_number": 2,
                    "title": implementation.title,
                },
            ),
            AgentEvent(
                agent_code="quality_04",
                event_type="TASK_COMPLETED",
                detail={
                    **common,
                    "task_id": quality.id,
                    "step_number": 3,
                    "title": quality.title,
                },
            ),
        ])
        self.db.commit()

        checkpoint = _build_resume_state(self.project.id, self.db)

        self.assertNotIn("2", checkpoint["completed_steps"])
        self.assertNotIn("3", checkpoint["completed_steps"])

    def test_company_operations_aggregates_active_assignments_across_projects(self):
        self.task.status = 'RUNNING'
        self.task.result = None
        project_b = Project(
            title='Build campaign website',
            request='Build a campaign website with registration workflow.',
            status='RUNNING',
        )
        self.db.add(project_b)
        self.db.flush()
        task_b = Task(
            project_id=project_b.id,
            title='Create campaign landing page',
            description='Implement the responsive landing page.',
            department='creative',
            agent_code='creative_01',
            status='RUNNING',
        )
        self.db.add(task_b)
        self.db.flush()
        self.db.add(AgentEvent(
            agent_code='creative_01',
            event_type='TASK_STARTED',
            detail={
                'project_id': project_b.id,
                'task_id': task_b.id,
                'agent_name': 'Creative Director',
                'title': task_b.title,
                'department': 'creative',
                'stage': 'execution',
                'action': 'Implement the landing page and user form.',
            },
        ))
        self.db.commit()

        snapshot = get_company_operations(self.db)

        self.assertEqual(snapshot['summary']['active_project_count'], 2)
        self.assertEqual(snapshot['summary']['active_agent_count'], 2)
        self.assertEqual(snapshot['summary']['active_department_count'], 2)
        self.assertEqual(snapshot['summary']['assignment_count'], 2)
        self.assertEqual({row['project_id'] for row in snapshot['assignments']}, {self.project.id, project_b.id})
        self.assertEqual({row['agent_code'] for row in snapshot['assignments']}, {'research_01', 'creative_01'})
        self.assertEqual({row['department'] for row in snapshot['assignments']}, {'research', 'creative'})

    def test_company_operations_lists_future_team_members_as_queued(self):
        plan = {
            'tasks': [
                {'step_number': 1, 'agent_code': 'research_01', 'title': 'Research current requirements', 'instruction': 'Collect source evidence.'},
                {'step_number': 2, 'agent_code': 'marketing_01', 'title': 'Prepare the campaign plan', 'instruction': 'Prepare a structured campaign plan.'},
                {'step_number': 3, 'agent_code': 'creative_01', 'title': 'Create the landing page design', 'instruction': 'Prepare the page design.'},
            ],
            'plan_source': 'project_manager',
            'output_language': 'en',
        }
        planning = Task(
            project_id=self.project.id,
            title='Planning and assignment',
            description='Create the project plan.',
            department='executive',
            agent_code='executive_03',
            status='COMPLETED',
            result=json.dumps(plan),
        )
        self.db.add(planning)
        self.db.flush()
        self.db.add(AgentEvent(
            agent_code='executive_03',
            event_type='PLAN_CREATED',
            detail={
                'project_id': self.project.id,
                'task_id': planning.id,
                'agent_name': 'Project Manager',
                'title': planning.title,
                'department': 'executive',
                'stage': 'planning',
            },
        ))
        self.db.commit()

        snapshot = get_company_operations(self.db)
        project = next(row for row in snapshot['projects'] if row['id'] == self.project.id)
        queued = [row for row in project['assignments'] if row['status'] == 'QUEUED']

        self.assertEqual(project['assigned_agent_count'], 2)
        self.assertEqual(project['queued_agent_count'], 2)
        self.assertEqual(project['active_agent_count'], 0)
        self.assertEqual({row['agent_code'] for row in queued}, {'marketing_01', 'creative_01'})

    def test_active_operation_returns_current_owner_action_and_handoff(self):
        planning_task = Task(
            project_id=self.project.id,
            title="Lập kế hoạch và phân công",
            description="Phân tích yêu cầu và chọn Agents.",
            department="executive",
            agent_code="executive_03",
            status="COMPLETED",
            result='{"tasks":[{"step":1},{"step":2},{"step":3}]}',
        )
        self.db.add(planning_task)
        self.db.flush()
        self.db.add(AgentEvent(
            agent_code="executive_03",
            event_type="PLAN_CREATED",
            detail={
                "project_id": self.project.id,
                "task_id": planning_task.id,
                "agent_name": "Project Manager",
                "title": planning_task.title,
                "department": "executive",
                "stage": "planning",
            },
        ))
        active_task = Task(
            project_id=self.project.id,
            title="Review durability and failure risks",
            description="Assess durability evidence and identify product risks.",
            department="quality",
            agent_code="quality_01",
            status="RUNNING",
            result=None,
        )
        self.db.add(active_task)
        self.db.flush()
        self.db.add(AgentEvent(
            agent_code="quality_01",
            event_type="TASK_STARTED",
            detail={
                "project_id": self.project.id,
                "task_id": active_task.id,
                "agent_name": "QA Director",
                "title": active_task.title,
                "department": "quality",
                "stage": "execution",
                "action": "Compare the product durability evidence against the requested acceptance criteria.",
                "input_summary": "Research evidence and Product Analyst findings.",
                "expected_output": "A risk register with severity and supporting evidence.",
                "handoff_to": {
                    "agent_code": "executive_03",
                    "agent_name": "Project Manager",
                    "department": "executive",
                },
                "step_number": 3,
                "total_steps": 5,
            },
        ))
        self.db.commit()

        operation = get_active_operation(self.db)
        self.assertEqual(operation["project"]["id"], self.project.id)
        self.assertEqual(operation["current"]["agent_code"], "quality_01")
        self.assertEqual(operation["current"]["agent_name"], "QA Director")
        self.assertEqual(
            operation["current"]["action"],
            "Compare the product durability evidence against the requested acceptance criteria.",
        )
        self.assertEqual(operation["current"]["step_number"], 3)
        self.assertEqual(
            operation["current"]["handoff_to"]["agent_name"],
            "Project Manager",
        )
        self.assertEqual(operation["progress"]["total"], 5)

    def test_project_execution_reports_only_existing_rendered_mp4(self):
        with tempfile.TemporaryDirectory() as artifact_dir:
            rendered_file = Path(artifact_dir) / "quality-review.mp4"
            rendered_file.write_bytes(b"test-mp4-artifact")
            production_task = Task(
                project_id=self.project.id,
                title="Render product review video",
                description="Render the approved product review video.",
                department="production",
                agent_code="production_01",
                status="COMPLETED",
                result="VIDEO_RENDER_FILE: quality-review.mp4",
            )
            self.db.add(production_task)
            self.db.commit()

            with patch("app.main.settings.video_artifacts_dir", artifact_dir):
                snapshot = get_project_execution(self.project.id, self.db)

        self.assertTrue(snapshot["video_available"])
        self.assertEqual(snapshot["video_url"], f"/api/projects/{self.project.id}/video")

    def test_failed_project_keeps_agent_contract_and_failure_reason(self):
        self.project.status = "FAILED"
        failed_task = Task(
            project_id=self.project.id,
            title="Assess product durability",
            description="Review durability specifications and known defects.",
            department="quality",
            agent_code="quality_01",
            status="FAILED",
            result=None,
        )
        self.db.add(failed_task)
        self.db.flush()
        failed_metadata = {
            "project_id": self.project.id,
            "task_id": failed_task.id,
            "title": failed_task.title,
            "agent_name": "QA Director",
            "department": "quality",
            "stage": "execution",
            "action": "Review durability specifications and identify failure risks.",
            "input_summary": "Manufacturer specifications and Research findings.",
            "expected_output": "A risk register with evidence and severity.",
            "handoff_to": "Project Manager",
            "step_number": 2,
            "total_steps": 4,
        }
        self.db.add(AgentEvent(
            agent_code="quality_01",
            event_type="TASK_STARTED",
            detail=failed_metadata,
        ))
        self.db.add(AgentEvent(
            agent_code="quality_01",
            event_type="TASK_FAILED",
            detail={
                **failed_metadata,
                "reason": "Local model timed out while preparing the risk assessment.",
            },
        ))
        self.db.add(AgentEvent(
            agent_code="executive_03",
            event_type="PROJECT_FAILED",
            detail={
                "project_id": self.project.id,
                "reason": "TimeoutError: local model timed out.",
                "exception_type": "TimeoutError",
                "completed_task_count": 1,
            },
        ))
        self.db.commit()

        snapshot = get_project_execution(self.project.id, self.db)
        self.assertEqual(snapshot["failure"]["exception_type"], "TimeoutError")
        self.assertIn("local model timed out", snapshot["failure"]["reason"])
        failed = next(task for task in snapshot["tasks"] if task["id"] == failed_task.id)
        self.assertEqual(failed["action"], failed_metadata["action"])
        self.assertEqual(failed["expected_output"], failed_metadata["expected_output"])
        self.assertEqual(failed["step_number"], 2)

        report = download_project_report(self.project.id, self.db).body.decode("utf-8")
        self.assertIn("Trạng thái lỗi", report)
        self.assertIn("TimeoutError", report)
        self.assertIn("local model timed out", report)

    def test_report_download_contains_each_persisted_agent_output(self):
        self.project.status = "COMPLETED"
        self.db.add(AgentEvent(
            agent_code="executive_03",
            event_type="PROJECT_COMPLETED",
            detail={
                "project_id": self.project.id,
                "quality_gate": {
                    "approved": True,
                    "status": "APPROVED",
                    "blocking_issues": [],
                },
            },
        ))
        self.db.commit()

        response = download_project_report(self.project.id, self.db)
        report = response.body.decode("utf-8")
        self.assertIn("# AVCO — Project #", report)
        self.assertIn("Verify manufacturer specifications", report)
        self.assertIn("A sourced specification table with verification labels.", report)
        self.assertIn("Verified dimensions and warranty", report)
        self.assertIn("Bàn giao cho", report)
        self.assertIn("Quality Gate", report)


if __name__ == "__main__":
    unittest.main()
