import logging

from fastapi import FastAPI, Depends, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy.orm import Session

from app.db import Base, engine, get_db
from app.models import Project, Task, AgentEvent
from app.schemas import TaskRequest
from app.core.catalog import departments, agents, skills
from app.core.model_router import ModelRouter
from app.core.orchestrator import Orchestrator


logger = logging.getLogger(__name__)

Base.metadata.create_all(bind=engine)

app = FastAPI(title="AVCO API", version="0.3.10")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:4200"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

models = ModelRouter()
orchestrator = Orchestrator(models)


@app.get("/health")
def health():
    return {
        "status": "ok",
        "service": "avco-api",
        "version": "0.3.10"
    }


@app.get("/api/departments")
def get_departments():
    return departments()


@app.get("/api/agents")
def get_agents():
    return agents()


@app.get("/api/skills")
def get_skills():
    return {
        "total": len(skills()),
        "items": skills()
    }


@app.post("/api/tasks")
async def create_task(
    payload: TaskRequest,
    db: Session = Depends(get_db)
):
    project = Project(
        title=payload.title or payload.request[:80],
        request=payload.request,
        status="RUNNING"
    )

    db.add(project)
    db.commit()
    db.refresh(project)

    active_tasks = {}
    task_summaries = []

    def persist_task_event(event_name: str, item: dict):
        """Persist each Agent transition immediately, not at workflow end."""
        agent = item["agent"]
        stage = item.get("stage", "execution")
        key = (agent["code"], stage, item["title"])

        if event_name == "started":
            task = Task(
                project_id=project.id,
                title=item["title"][:250],
                description=item["description"],
                department=agent["department"],
                agent_code=agent["code"],
                status="RUNNING",
                result=None
            )
            db.add(task)
            db.flush()
            active_tasks[key] = task.id

            db.add(
                AgentEvent(
                    agent_code=agent["code"],
                    event_type="TASK_STARTED",
                    detail={
                        "project_id": project.id,
                        "task_id": task.id,
                        "title": item["title"],
                        "department": agent["department"],
                        "skill": item["skill"],
                        "provider": item.get("provider", payload.provider),
                        "stage": stage
                    }
                )
            )
            db.commit()
            return

        task_id = active_tasks.pop(key, None)
        task = db.query(Task).filter(Task.id == task_id).first() if task_id else None

        # Planning is persisted once the Project Manager has produced a plan.
        if task is None:
            task = Task(
                project_id=project.id,
                title=item["title"][:250],
                description=item["description"],
                department=agent["department"],
                agent_code=agent["code"],
                status="COMPLETED"
            )
            db.add(task)
            db.flush()

        task.status = "COMPLETED"
        task.result = item["result"]

        event_type = "PLAN_CREATED" if stage == "planning" else "TASK_COMPLETED"
        db.add(
            AgentEvent(
                agent_code=agent["code"],
                event_type=event_type,
                detail={
                    "project_id": project.id,
                    "task_id": task.id,
                    "title": item["title"],
                    "department": agent["department"],
                    "skill": item["skill"],
                    "provider": item.get("provider", payload.provider),
                    "stage": stage
                }
            )
        )

        db.commit()
        task_summaries.append({
            "task_id": task.id,
            "title": item["title"],
            "agent_code": agent["code"],
            "agent_name": agent["name"],
            "department": agent["department"],
            "skill": item["skill"],
            "provider": item.get("provider", payload.provider),
            "stage": stage,
            "status": "COMPLETED",
            "result": item["result"]
        })

    try:
        workflow = await orchestrator.run_multi_agent(
            payload.request,
            provider=payload.provider,
            on_task_event=persist_task_event
        )

        final_agent = workflow["agent"]

        project_status = workflow["status"]
        project_event = (
            "PROJECT_COMPLETED"
            if project_status == "COMPLETED"
            else "PROJECT_REVIEW_REQUIRED"
        )

        db.add(
            AgentEvent(
                agent_code=final_agent["code"],
                event_type=project_event,
                detail={
                    "project_id": project.id,
                    "provider": workflow["provider"],
                    "task_count": len(task_summaries),
                    "plan_source": workflow["plan_source"],
                    "quality_gate": workflow["quality_gate"]
                }
            )
        )

        project.status = project_status
        db.commit()

        return {
            "project_id": project.id,
            "status": project_status,
            "assigned_agent": final_agent["name"],
            "agent_code": final_agent["code"],
            "department": final_agent["department"],
            "skill": workflow["skill"],
            "provider": workflow["provider"],
            "result": workflow["result"],
            "execution_mode": "multi_agent",
            "plan_source": workflow["plan_source"],
            "task_count": len(task_summaries),
            "tasks": task_summaries,
            "quality_gate": workflow["quality_gate"]
        }

    except Exception as exc:
        logger.exception(
            "AVCO workflow failed for project_id=%s",
            project.id
        )
        db.rollback()

        # Preserve completed work and explicitly fail any interrupted Agent.
        running_tasks = (
            db.query(Task)
            .filter(Task.project_id == project.id, Task.status == "RUNNING")
            .all()
        )
        for task in running_tasks:
            task.status = "FAILED"
            db.add(
                AgentEvent(
                    agent_code=task.agent_code,
                    event_type="TASK_FAILED",
                    detail={
                        "project_id": project.id,
                        "task_id": task.id,
                        "title": task.title,
                        "reason": str(exc)[:1000]
                    }
                )
            )

        failed_project = (
            db.query(Project)
            .filter(Project.id == project.id)
            .first()
        )
        if failed_project:
            failed_project.status = "FAILED"

        db.commit()

        error_message = str(exc).strip() or "No additional error message was provided"
        raise HTTPException(
            status_code=502,
            detail=f"{type(exc).__name__}: {error_message}"
        )


@app.get("/api/projects")
def get_projects(db: Session = Depends(get_db)):
    return [
        {
            "id": p.id,
            "title": p.title,
            "status": p.status,
            "created_at": p.created_at
        }
        for p in (
            db.query(Project)
            .order_by(Project.id.desc())
            .limit(100)
            .all()
        )
    ]


@app.get("/api/events")
def get_events(db: Session = Depends(get_db)):
    return [
        {
            "id": e.id,
            "agent_code": e.agent_code,
            "event_type": e.event_type,
            "detail": e.detail,
            "created_at": e.created_at
        }
        for e in (
            db.query(AgentEvent)
            .order_by(AgentEvent.id.desc())
            .limit(100)
            .all()
        )
    ]


@app.get("/api/projects/{project_id}/tasks")
def get_project_tasks(project_id: int, db: Session = Depends(get_db)):
    project = db.query(Project).filter(Project.id == project_id).first()
    if project is None:
        raise HTTPException(status_code=404, detail="Project not found")

    return [
        {
            "id": task.id,
            "title": task.title,
            "description": task.description,
            "department": task.department,
            "agent_code": task.agent_code,
            "status": task.status,
            "result": task.result,
            "created_at": task.created_at
        }
        for task in (
            db.query(Task)
            .filter(Task.project_id == project_id)
            .order_by(Task.id.asc())
            .all()
        )
    ]
