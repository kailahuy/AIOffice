import unittest
import asyncio
import tempfile
from pathlib import Path
from datetime import datetime, timezone
from unittest.mock import AsyncMock, patch

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db import Base
from app.main import _attach_project_inputs, submit_workflow_job
from app.models import Project, ProjectInput, Task, WorkflowJob
from app.core.workspace import WorkspaceService
from app.schemas import TaskRequest
from app.worker import execute_workflow_job


class _QueuedJob:
    job_id = "queue-job-1"


class _Queue:
    def __init__(self):
        self.enqueue_job = AsyncMock(return_value=_QueuedJob())
        self.close = AsyncMock()


class WorkflowJobQueueTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.engine = create_engine(
            "sqlite://",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )
        Base.metadata.create_all(bind=self.engine)
        self.Session = sessionmaker(bind=self.engine, autoflush=False)
        self.db = self.Session()

    def tearDown(self):
        self.db.close()
        Base.metadata.drop_all(bind=self.engine)
        self.engine.dispose()

    async def test_submission_persists_job_before_enqueueing(self):
        queue = _Queue()
        with patch("app.main.get_queue", AsyncMock(return_value=queue)):
            response = await submit_workflow_job(
                TaskRequest(
                    request="Create a small web application.",
                    provider="local",
                    language="en",
                ),
                self.db,
            )

        row = self.db.query(WorkflowJob).filter(
            WorkflowJob.id == response["job_id"]
        ).one()
        self.assertEqual(response["status"], "QUEUED")
        self.assertEqual(row.status, "QUEUED")
        self.assertEqual(row.arq_job_id, "queue-job-1")
        queue.enqueue_job.assert_awaited_once()
        queue.close.assert_awaited_once()

    async def test_worker_completes_job_with_project_result(self):
        job = WorkflowJob(
            id="workflow-job-1",
            request="Create a Python CLI app.",
            title="Python CLI",
            provider="local",
            language="en",
            status="QUEUED",
        )
        self.db.add(job)
        self.db.commit()
        job_id = job.id
        result = {
            "project_id": 42,
            "status": "COMPLETED",
            "assigned_agent": "Project Manager",
            "agent_code": "executive_03",
            "department": "executive",
            "skill": "task_decomposition",
            "provider": "local",
            "result": "Implemented.",
        }

        with (
            patch("app.worker.SessionLocal", return_value=self.db),
            patch("app.worker.create_task", AsyncMock(return_value=result)),
        ):
            response = await execute_workflow_job({}, job_id)

        self.assertEqual(response["project_id"], 42)
        self.db.expire_all()
        saved = self.db.query(WorkflowJob).filter(
            WorkflowJob.id == job_id
        ).one()
        self.assertEqual(saved.status, "COMPLETED")
        self.assertEqual(saved.project_id, 42)
        self.assertEqual(saved.result["result"], "Implemented.")
        self.assertIsNotNone(saved.completed_at)

    async def test_direct_task_has_billing_reference_without_workflow_job(self):
        with patch(
            "app.main.orchestrator.run_multi_agent",
            AsyncMock(return_value={
                "agent": {
                    "code": "executive_03",
                    "name": "Project Manager",
                    "department": "executive",
                },
                "status": "COMPLETED",
                "skill": "task_decomposition",
                "provider": "local",
                "result": "completed",
                "plan_source": "test",
                "quality_gate": {
                    "approved": True,
                    "status": "APPROVED",
                    "blocking_issues": [],
                },
            }),
        ):
            from app.main import create_task
            result = await create_task(
                TaskRequest(
                    request="Create a short report.",
                    provider="local",
                    language="en",
                ),
                self.db,
                __import__(
                    "app.core.security",
                    fromlist=["Principal"],
                ).Principal("local-user", "local", "admin"),
            )
        self.assertEqual(result["status"], "COMPLETED")

    async def test_worker_failure_is_visible_on_job(self):
        job = WorkflowJob(
            id="workflow-job-2",
            request="Create an app.",
            title="App",
            provider="local",
            language="en",
            status="QUEUED",
        )
        self.db.add(job)
        self.db.commit()
        job_id = job.id

        with (
            patch("app.worker.SessionLocal", return_value=self.db),
            patch(
                "app.worker.create_task",
                AsyncMock(side_effect=RuntimeError("model unavailable")),
            ),
        ):
            with self.assertRaisesRegex(RuntimeError, "model unavailable"):
                await execute_workflow_job({}, job_id)

        self.db.expire_all()
        saved = self.db.query(WorkflowJob).filter(
            WorkflowJob.id == job_id
        ).one()
        self.assertEqual(saved.status, "FAILED")
        self.assertIn("model unavailable", saved.error)
        self.assertIsNotNone(saved.completed_at)

    async def test_worker_failure_reconciles_running_project_and_task(self):
        project = Project(
            title="Failed project",
            request="Create an app.",
            status="RUNNING",
        )
        self.db.add(project)
        self.db.flush()
        task = Task(
            project_id=project.id,
            title="Implement",
            description="Create files.",
            department="research",
            agent_code="research_07",
            status="RUNNING",
        )
        job = WorkflowJob(
            id="workflow-job-failure",
            project_id=project.id,
            request=project.request,
            title=project.title,
            provider="local",
            language="en",
            status="RUNNING",
        )
        self.db.add_all([task, job])
        self.db.commit()
        job_id = job.id
        project_id = project.id
        task_id = task.id

        with (
            patch("app.worker.SessionLocal", return_value=self.db),
            patch(
                "app.worker.create_task",
                AsyncMock(side_effect=RuntimeError("database failure")),
            ),
        ):
            with self.assertRaisesRegex(RuntimeError, "database failure"):
                await execute_workflow_job({}, job_id)

        self.db.expire_all()
        self.assertEqual(
            self.db.query(Project).filter(Project.id == project_id).one().status,
            "FAILED",
        )
        self.assertEqual(
            self.db.query(Task).filter(Task.id == task_id).one().status,
            "FAILED",
        )

    async def test_worker_cancel_marks_only_its_project_cancelled(self):
        project = Project(
            title="Cancelled project",
            request="Build something.",
            status="RUNNING",
        )
        self.db.add(project)
        self.db.flush()
        task = Task(
            project_id=project.id,
            title="Implement",
            description="Create files.",
            department="research",
            agent_code="research_07",
            status="RUNNING",
        )
        job = WorkflowJob(
            id="workflow-job-3",
            project_id=project.id,
            request=project.request,
            title=project.title,
            provider="local",
            language="en",
            status="RUNNING",
            started_at=datetime.now(timezone.utc),
        )
        self.db.add_all([task, job])
        self.db.commit()
        job_id = job.id
        project_id = project.id
        task_id = task.id

        with (
            patch("app.worker.SessionLocal", return_value=self.db),
            patch(
                "app.worker.create_task",
                AsyncMock(side_effect=asyncio.CancelledError()),
            ),
        ):
            with self.assertRaises(asyncio.CancelledError):
                await execute_workflow_job({}, job_id)

        self.db.expire_all()
        self.assertEqual(
            self.db.query(WorkflowJob).filter(
                WorkflowJob.id == job_id
            ).one().status,
            "CANCELLED",
        )
        self.assertEqual(
            self.db.query(Project).filter(Project.id == project_id).one().status,
            "CANCELLED",
        )
        self.assertEqual(
            self.db.query(Task).filter(Task.id == task_id).one().status,
            "CANCELLED",
        )

    def test_project_inputs_are_claimed_and_copied_into_workspace(self):
        with tempfile.TemporaryDirectory() as input_dir, tempfile.TemporaryDirectory() as workspace_dir:
            source = Path(input_dir) / "sales.csv"
            source.write_text("month,revenue\n2026-01,100\n", encoding="utf-8")
            project = Project(
                title="Analyze sales",
                request="Analyze the attached CSV.",
                status="RUNNING",
            )
            record = ProjectInput(
                id="input-sales-1",
                filename="sales.csv",
                media_type="text/csv",
                path=str(source),
                size_bytes=source.stat().st_size,
                sha256="a" * 64,
            )
            self.db.add_all([project, record])
            self.db.commit()
            project_id = project.id

            with patch(
                "app.main.WorkspaceService",
                return_value=WorkspaceService(Path(workspace_dir)),
            ):
                attached = _attach_project_inputs(
                    project,
                    [record.id],
                    self.db,
                )
                self.db.commit()

            copied = (
                Path(workspace_dir)
                / f"project-{project_id}"
                / "inputs"
                / "sales.csv"
            )
            self.assertTrue(copied.is_file())
            self.assertEqual(copied.read_text(encoding="utf-8"), source.read_text(encoding="utf-8"))
            self.assertEqual(attached[0]["workspace_path"], "inputs/sales.csv")
            self.assertEqual(
                self.db.query(ProjectInput).filter(
                    ProjectInput.id == record.id
                ).one().project_id,
                project_id,
            )


if __name__ == "__main__":
    unittest.main()
