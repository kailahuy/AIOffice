from __future__ import annotations

import asyncio
from datetime import datetime, timezone
from typing import Any

from arq.connections import RedisSettings

from app.config import settings
from app.db import SessionLocal
from app.main import create_task
from app.models import AgentEvent, Project, Task, WorkflowJob
from app.schemas import TaskRequest
from app.core.security import Principal


async def execute_workflow_job(
    _ctx: dict[str, Any], workflow_job_id: str
) -> dict[str, Any]:
    db = SessionLocal()
    job = db.query(WorkflowJob).filter(WorkflowJob.id == workflow_job_id).first()
    if job is None:
        db.close()
        raise RuntimeError(f"Workflow job {workflow_job_id} was not found")
    if job.status in {"CANCELLED", "COMPLETED", "FAILED"}:
        db.close()
        return {"job_id": workflow_job_id, "status": job.status}

    job.status = "RUNNING"
    job.started_at = datetime.now(timezone.utc)
    job.error = None
    resume_project_id = job.project_id
    db.commit()

    try:
        response = await create_task(
            TaskRequest(
                request=job.request,
                title=job.title,
                provider=job.provider,
                language=job.language,
                workflow_job_id=job.id,
                input_ids=list(job.input_ids or []),
                project_id=resume_project_id,
                resume=resume_project_id is not None,
            ),
            db,
            Principal(
                subject=job.owner_id,
                tenant_id=job.tenant_id,
                role="admin",
            ),
        )
        job = db.query(WorkflowJob).filter(WorkflowJob.id == workflow_job_id).one()
        job.project_id = response["project_id"]
        job.result = response
        job.status = "COMPLETED"
        job.completed_at = datetime.now(timezone.utc)
        db.commit()
        return {"job_id": workflow_job_id, **response}
    except asyncio.CancelledError:
        db.rollback()
        job = db.query(WorkflowJob).filter(WorkflowJob.id == workflow_job_id).first()
        if job is not None:
            job.status = "CANCELLED"
            job.error = "Workflow job was cancelled."
            job.completed_at = datetime.now(timezone.utc)
            if job.project_id is not None:
                project = (
                    db.query(Project)
                    .filter(Project.id == job.project_id)
                    .first()
                )
                if project is not None:
                    project.status = "CANCELLED"
                    running_tasks = (
                        db.query(Task)
                        .filter(
                            Task.project_id == project.id,
                            Task.status == "RUNNING",
                        )
                        .all()
                    )
                    for task in running_tasks:
                        task.status = "CANCELLED"
                        db.add(
                            AgentEvent(
                                agent_code=task.agent_code,
                                event_type="TASK_CANCELLED",
                                detail={
                                    "project_id": project.id,
                                    "task_id": task.id,
                                    "title": task.title,
                                    "reason": "Workflow job was cancelled by the user.",
                                },
                            )
                        )
                    db.add(
                        AgentEvent(
                            agent_code="executive_03",
                            event_type="PROJECT_CANCELLED",
                            detail={
                                "project_id": project.id,
                                "title": project.title,
                                "reason": "Workflow job was cancelled by the user.",
                            },
                        )
                    )
            db.commit()
        raise
    except Exception as exc:
        db.rollback()
        job = db.query(WorkflowJob).filter(WorkflowJob.id == workflow_job_id).first()
        if job is not None:
            detail = getattr(exc, "detail", str(exc))
            job.status = "FAILED"
            job.error = f"{type(exc).__name__}: {str(detail)[:2000]}"
            job.completed_at = datetime.now(timezone.utc)
            if job.project_id is not None:
                project = (
                    db.query(Project)
                    .filter(Project.id == job.project_id)
                    .first()
                )
                if project is not None and project.status == "RUNNING":
                    project.status = "FAILED"
                    running_tasks = (
                        db.query(Task)
                        .filter(
                            Task.project_id == project.id,
                            Task.status == "RUNNING",
                        )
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
                                    "reason": job.error,
                                },
                            )
                        )
                    db.add(
                        AgentEvent(
                            agent_code="executive_03",
                            event_type="PROJECT_FAILED",
                            detail={
                                "project_id": project.id,
                                "title": project.title,
                                "reason": job.error,
                                "exception_type": type(exc).__name__,
                                "completed_task_count": (
                                    db.query(Task)
                                    .filter(
                                        Task.project_id == project.id,
                                        Task.status == "COMPLETED",
                                    )
                                    .count()
                                ),
                            },
                        )
                    )
            db.commit()
        raise
    finally:
        db.close()


class WorkerSettings:
    functions = [execute_workflow_job]
    redis_settings = RedisSettings.from_dsn(settings.redis_dsn)
    max_jobs = 2
    job_timeout = 3600
    keep_result = 3600
    allow_abort_jobs = True
