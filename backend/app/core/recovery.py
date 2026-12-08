"""Recover workflow records left RUNNING after an unclean backend shutdown."""

from sqlalchemy.orm import Session

from app.models import AgentEvent, Project, Task


INTERRUPTION_REASON = (
    "Backend da khoi dong lai khi project dang thuc thi. "
    "Ket qua cac task da hoan thanh duoc giu nguyen."
)


def recover_interrupted_projects(db: Session) -> dict[str, object]:
    """Mark orphaned RUNNING work as INTERRUPTED without deleting completed output.

    This runs once during API startup. It deliberately does not mark an in-flight
    Agent as FAILED: a process restart is an interruption, not an execution error.
    """
    projects = (
        db.query(Project)
        .filter(Project.status == "RUNNING")
        .order_by(Project.id.asc())
        .all()
    )

    interrupted_projects = 0
    interrupted_tasks = 0
    interrupted_project_ids = []

    for project in projects:
        running_tasks = (
            db.query(Task)
            .filter(
                Task.project_id == project.id,
                Task.status == "RUNNING",
            )
            .order_by(Task.id.asc())
            .all()
        )

        for task in running_tasks:
            task.status = "INTERRUPTED"
            db.add(
                AgentEvent(
                    agent_code=task.agent_code,
                    event_type="TASK_INTERRUPTED",
                    detail={
                        "project_id": project.id,
                        "task_id": task.id,
                        "title": task.title,
                        "previous_status": "RUNNING",
                        "reason": INTERRUPTION_REASON,
                        "recovery_action": "preserve_completed_work",
                    },
                )
            )
            interrupted_tasks += 1

        project.status = "INTERRUPTED"
        db.add(
            AgentEvent(
                agent_code="executive_03",
                event_type="PROJECT_INTERRUPTED",
                detail={
                    "project_id": project.id,
                    "title": project.title,
                    "previous_status": "RUNNING",
                    "reason": INTERRUPTION_REASON,
                    "interrupted_task_count": len(running_tasks),
                    "completed_task_count": (
                        db.query(Task)
                        .filter(
                            Task.project_id == project.id,
                            Task.status == "COMPLETED",
                        )
                        .count()
                    ),
                    "recovery_action": "history_preserved",
                },
            )
        )
        interrupted_projects += 1
        interrupted_project_ids.append(project.id)

    if interrupted_projects:
        db.commit()

    return {
        "projects_interrupted": interrupted_projects,
        "tasks_interrupted": interrupted_tasks,
        "project_ids": interrupted_project_ids,
    }
