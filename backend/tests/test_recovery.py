import unittest
from unittest.mock import patch

from sqlalchemy import create_engine, inspect, text
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db import Base, ensure_schema_compat
from app.models import AgentEvent, Project, Task, WorkflowJob
from app.core.recovery import recover_interrupted_projects


class RecoverInterruptedProjectsTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine(
            "sqlite://",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )
        Base.metadata.create_all(bind=self.engine)
        self.Session = sessionmaker(
            bind=self.engine,
            autoflush=False,
            autocommit=False,
        )
        self.db = self.Session()

    def tearDown(self):
        self.db.close()
        Base.metadata.drop_all(bind=self.engine)
        self.engine.dispose()

    def test_marks_only_running_work_and_preserves_completed_results(self):
        project = Project(
            title="Project recovery test",
            request="Test restart recovery",
            status="RUNNING",
        )
        self.db.add(project)
        self.db.flush()

        completed = Task(
            project_id=project.id,
            title="Completed research",
            description="Already finished",
            department="research",
            agent_code="research_01",
            status="COMPLETED",
            result="Research output must survive restart",
        )
        running = Task(
            project_id=project.id,
            title="Interrupted production",
            description="Was running when backend stopped",
            department="production",
            agent_code="production_01",
            status="RUNNING",
        )
        self.db.add_all([completed, running])
        self.db.commit()

        summary = recover_interrupted_projects(self.db)

        self.db.refresh(project)
        self.db.refresh(completed)
        self.db.refresh(running)

        self.assertEqual(summary, {
            "projects_interrupted": 1,
            "tasks_interrupted": 1,
            "project_ids": [project.id],
        })
        self.assertEqual(project.status, "INTERRUPTED")
        self.assertEqual(running.status, "INTERRUPTED")
        self.assertEqual(completed.status, "COMPLETED")
        self.assertEqual(
            completed.result,
            "Research output must survive restart",
        )

        event_types = {
            event.event_type
            for event in self.db.query(AgentEvent).all()
        }
        self.assertIn("TASK_INTERRUPTED", event_types)
        self.assertIn("PROJECT_INTERRUPTED", event_types)

    def test_recovery_is_idempotent(self):
        project = Project(
            title="Idempotency test",
            request="Second startup must not duplicate recovery events",
            status="RUNNING",
        )
        self.db.add(project)
        self.db.commit()

        first = recover_interrupted_projects(self.db)
        second = recover_interrupted_projects(self.db)

        self.assertEqual(first["projects_interrupted"], 1)
        self.assertEqual(second, {
            "projects_interrupted": 0,
            "tasks_interrupted": 0,
            "project_ids": [],
        })
        count = (
            self.db.query(AgentEvent)
            .filter(AgentEvent.event_type == "PROJECT_INTERRUPTED")
            .count()
        )
        self.assertEqual(count, 1)

    def test_terminal_job_failure_is_not_resumed_as_interruption(self):
        project = Project(
            title="Failed queued project",
            request="Create a website.",
            status="INTERRUPTED",
        )
        self.db.add(project)
        self.db.flush()
        self.db.add_all([
            Task(
                project_id=project.id,
                title="Implementation",
                description="Create files.",
                department="research",
                agent_code="research_07",
                status="INTERRUPTED",
            ),
            WorkflowJob(
                id="terminal-failure-job",
                project_id=project.id,
                request=project.request,
                title=project.title,
                status="FAILED",
                error="Model request failed.",
            ),
        ])
        self.db.commit()
        project_id = project.id

        summary = recover_interrupted_projects(self.db)
        self.db.rollback()

        saved_project = self.db.query(Project).filter(
            Project.id == project_id
        ).one()
        saved_task = self.db.query(Task).filter(
            Task.project_id == project_id
        ).one()
        self.assertEqual(summary["projects_interrupted"], 0)
        self.assertEqual(summary["project_ids"], [])
        self.assertEqual(saved_project.status, "FAILED")
        self.assertEqual(saved_task.status, "FAILED")

    def test_schema_compat_adds_input_ids_without_losing_jobs(self):
        legacy = create_engine("sqlite://", poolclass=StaticPool)
        with legacy.begin() as connection:
            connection.execute(text(
                "CREATE TABLE workflow_jobs ("
                "id TEXT PRIMARY KEY, request TEXT, status TEXT"
                ")"
            ))
            connection.execute(text(
                "INSERT INTO workflow_jobs (id, request, status) "
                "VALUES ('legacy-job', 'Keep me', 'FAILED')"
            ))

        with patch("app.db.engine", legacy):
            ensure_schema_compat()
            ensure_schema_compat()

        columns = {
            column["name"] for column in inspect(legacy).get_columns("workflow_jobs")
        }
        with legacy.connect() as connection:
            row = connection.execute(
                text("SELECT id, input_ids FROM workflow_jobs")
            ).one()
        self.assertIn("input_ids", columns)
        self.assertEqual(row.id, "legacy-job")
        self.assertEqual(row.input_ids, "[]")
        legacy.dispose()


if __name__ == "__main__":
    unittest.main()
