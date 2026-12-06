
from fastapi import FastAPI, Depends, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy.orm import Session

from app.db import Base, engine, get_db
from app.models import Project, Task, AgentEvent
from app.schemas import TaskRequest
from app.core.catalog import departments, agents, skills
from app.core.model_router import ModelRouter
from app.core.orchestrator import Orchestrator


Base.metadata.create_all(bind=engine)

app = FastAPI(title="AVCO API", version="0.2.0")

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
        "version": "0.2.0"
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

    try:
        # Execute the Multi-Agent workflow.
        workflow = await orchestrator.run_multi_agent(
            payload.request,
            provider=payload.provider
        )

        task_summaries = []

        # Save every planning and specialist task.
        for item in workflow["tasks"]:
            agent = item["agent"]

            task = Task(
                project_id=project.id,
                title=item["title"][:250],
                description=item["description"],
                department=agent["department"],
                agent_code=agent["code"],
                status="COMPLETED",
                result=item["result"]
            )

            db.add(task)
            db.flush()

            stage = item.get("stage", "execution")

            event_type = (
                "PLAN_CREATED"
                if stage == "planning"
                else "TASK_COMPLETED"
            )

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
                        "provider": item["provider"],
                        "stage": stage
                    }
                )
            )

            task_summaries.append({
                "task_id": task.id,
                "title": item["title"],
                "agent_code": agent["code"],
                "agent_name": agent["name"],
                "department": agent["department"],
                "skill": item["skill"],
                "provider": item["provider"],
                "stage": stage,
                "status": "COMPLETED",
                "result": item["result"]
            })

        # Record the final synthesis.
        final_agent = workflow["agent"]

        db.add(
            AgentEvent(
                agent_code=final_agent["code"],
                event_type="PROJECT_SYNTHESIZED",
                detail={
                    "project_id": project.id,
                    "provider": workflow["provider"],
                    "task_count": len(workflow["tasks"]),
                    "plan_source": workflow["plan_source"]
                }
            )
        )

        project.status = "COMPLETED"
        db.commit()

        # Keep the original response fields for existing clients.
        return {
            "project_id": project.id,
            "status": "COMPLETED",
            "assigned_agent": final_agent["name"],
            "agent_code": final_agent["code"],
            "department": final_agent["department"],
            "skill": workflow["skill"],
            "provider": workflow["provider"],
            "result": workflow["result"],

            # New Multi-Agent response fields.
            "execution_mode": "multi_agent",
            "plan_source": workflow["plan_source"],
            "task_count": len(task_summaries),
            "tasks": task_summaries
        }

    except Exception as exc:
        db.rollback()

        failed_project = (
            db.query(Project)
            .filter(Project.id == project.id)
            .first()
        )

        if failed_project:
            failed_project.status = "FAILED"
            db.commit()

        raise HTTPException(
            status_code=502,
            detail=str(exc)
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
