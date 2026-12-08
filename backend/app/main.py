import asyncio
import logging
import re
from pathlib import Path

from fastapi import FastAPI, Depends, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session

from app.config import settings
from app.db import Base, engine, get_db
from app.models import Project, Task, AgentEvent
from app.schemas import TaskRequest, ResearchRequest
from app.core.catalog import departments, agents, skills
from app.core.model_router import ModelRouter
from app.core.orchestrator import Orchestrator
from app.core.web_research import WebResearchService


logger = logging.getLogger(__name__)

Base.metadata.create_all(bind=engine)

app = FastAPI(title="AVCO API", version="0.5.0")

# Development-only origins: localhost and private IPv4 addresses serving
# the Angular dev server on port 4200. Do not expose this unauthenticated
# development API to the public Internet.
LOCAL_DEV_ORIGIN_REGEX = (
    r"^http://(?:localhost|127\.0\.0\.1|"
    r"10(?:\.\d{1,3}){3}|"
    r"192\.168(?:\.\d{1,3}){2}|"
    r"172\.(?:1[6-9]|2\d|3[01])(?:\.\d{1,3}){2}"
    r"):4200$"
)

app.add_middleware(
    CORSMiddleware,
    allow_origin_regex=LOCAL_DEV_ORIGIN_REGEX,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

models = ModelRouter()
orchestrator = Orchestrator(models)
web_research = WebResearchService()


@app.get("/health")
def health():
    return {
        "status": "ok",
        "service": "avco-api",
        "version": "0.5.0"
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


@app.post("/api/tasks/understand")
def understand_task(payload: TaskRequest):
    """Preview the task interpretation and dynamically matched Agent/Skill catalog."""
    return orchestrator.understand_request(payload.request)


@app.post("/api/research/search")
async def search_web(payload: ResearchRequest):
    """Search the public web; results are leads and are not independently verified."""
    try:
        return await asyncio.to_thread(
            web_research.search,
            query=payload.query,
            max_results=payload.max_results,
            kind=payload.kind,
            timelimit=payload.timelimit,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        logger.exception("Web research search failed")
        raise HTTPException(
            status_code=502,
            detail=f"{type(exc).__name__}: {str(exc)[:500]}",
        ) from exc


@app.get("/api/capabilities")
def get_capabilities():
    try:
        from ddgs import DDGS  # noqa: F401
        web_search_available = True
    except Exception:
        web_search_available = False
    try:
        import imageio_ffmpeg  # noqa: F401
        from PIL import Image  # noqa: F401
        local_video_render_available = True
    except Exception:
        local_video_render_available = False
    return {
        "web_research": {
            "available": web_search_available,
            "dependency_available": web_search_available,
            "network_status": "checked_by_research_search_endpoint",
            "engine": "DDGS metasearch with Google News RSS fallback",
            "evidence_policy": "Search snippets are unverified leads; source checks remain required.",
        },
        "local_video_render": {
            "available": local_video_render_available,
            "engine": "Pillow + imageio-ffmpeg",
            "output_dir": settings.video_artifacts_dir,
            "type": "local motion graphics with optional macOS text-to-speech",
            "not_included": "Photorealistic diffusion text-to-video generation",
        },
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

    def persist_office_event(event_type: str, participants: list, detail: dict):
        """Persist meeting lifecycle events so the 3D office follows real workflow."""
        participant_rows = detail.get("participants", [])
        seat_by_code = {
            row.get("agent_code"): row.get("seat_index", index)
            for index, row in enumerate(participant_rows)
        }
        for agent in participants:
            code = agent.get("code")
            event_detail = {
                **detail,
                "office_state": (
                    "MEETING" if event_type in {"MEETING_STARTED", "MEETING_SPEAKING", "MEETING_CONTRIBUTION"}
                    else "RETURNING"
                ),
                "seat_index": seat_by_code.get(code, 0)
            }
            db.add(
                AgentEvent(
                    agent_code=code,
                    event_type=event_type,
                    detail=event_detail
                )
            )
        db.commit()

    try:
        workflow = await orchestrator.run_multi_agent(
            payload.request,
            provider=payload.provider,
            on_task_event=persist_task_event,
            on_office_event=persist_office_event,
            project_id=project.id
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

        video_artifact = workflow.get("video_artifact")
        if isinstance(video_artifact, dict) and video_artifact.get("status") == "COMPLETED":
            video_artifact = {
                **video_artifact,
                "url": f"/api/projects/{project.id}/video",
            }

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
            "task_understanding": workflow.get("task_understanding"),
            "capability_snapshot": workflow.get("capability_snapshot"),
            "task_count": len(task_summaries),
            "tasks": task_summaries,
            "quality_gate": workflow["quality_gate"],
            "team_meeting": workflow.get("team_meeting"),
            "video_artifact": video_artifact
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


@app.get("/api/projects/{project_id}/video")
def download_project_video(project_id: int, db: Session = Depends(get_db)):
    """Stream the MP4 created by the Production Agent for this project."""
    project = db.query(Project).filter(Project.id == project_id).first()
    if project is None:
        raise HTTPException(status_code=404, detail="Project not found")

    production_tasks = (
        db.query(Task)
        .filter(
            Task.project_id == project_id,
            Task.department == "production",
        )
        .order_by(Task.id.desc())
        .all()
    )
    filename = None
    for task in production_tasks:
        match = re.search(
            r"(?m)^VIDEO_RENDER_FILE:\s*([A-Za-z0-9_.-]+)\s*$",
            str(task.result or ""),
        )
        if match:
            filename = match.group(1)
            break
    if not filename or not filename.lower().endswith(".mp4"):
        raise HTTPException(status_code=404, detail="Rendered video is not available")

    videos_root = Path(settings.video_artifacts_dir).expanduser().resolve()
    video_path = (videos_root / filename).resolve()
    if video_path.parent != videos_root or not video_path.is_file():
        raise HTTPException(status_code=404, detail="Rendered video file was not found")

    return FileResponse(
        path=video_path,
        media_type="video/mp4",
        filename=filename,
    )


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
