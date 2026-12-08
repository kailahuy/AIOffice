import unittest

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db import Base
from app.main import _serialize_project_tasks, download_project_report, get_active_operation, get_project_execution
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

    def test_project_execution_endpoint_returns_progress_and_task_chain(self):
        snapshot = get_project_execution(self.project.id, self.db)
        self.assertEqual(snapshot["project"]["id"], self.project.id)
        self.assertEqual(snapshot["progress"]["completed"], 1)
        self.assertEqual(snapshot["progress"]["outputs"], 1)
        self.assertEqual(snapshot["tasks"][0]["agent_code"], "research_01")
        self.assertEqual(snapshot["tasks"][0]["handoff_to"]["agent_code"], "quality_04")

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

    def test_report_download_contains_each_persisted_agent_output(self):
        response = download_project_report(self.project.id, self.db)
        report = response.body.decode("utf-8")
        self.assertIn("# AVCO — Project #", report)
        self.assertIn("Verify manufacturer specifications", report)
        self.assertIn("A sourced specification table with verification labels.", report)
        self.assertIn("Verified dimensions and warranty", report)
        self.assertIn("Bàn giao cho", report)


if __name__ == "__main__":
    unittest.main()
