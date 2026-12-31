import asyncio
import hashlib
from io import BytesIO
import json
import logging
import shutil
import uuid
from datetime import datetime, timezone
import re
from typing import Annotated
from pathlib import Path
from zoneinfo import ZoneInfo

from fastapi import FastAPI, Depends, HTTPException, File, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, Response, StreamingResponse
from starlette.background import BackgroundTask
from sqlalchemy.orm import Session

from app.config import settings
from app.db import Base, engine, ensure_schema_compat, get_db, SessionLocal
from app.core.recovery import recover_interrupted_projects
from app.models import (
    Project, Task, AgentEvent, WorkflowJob, ProjectInput, UsageRecord, AuditLog,
    BillingLedgerEntry, MockPayment, LocalSecret, NotificationOutbox,
    ToolchainInstall,
)
from app.schemas import (
    TaskRequest, ResearchRequest, JobSubmissionResponse, MockPaymentRequest,
    LocalSecretRequest, MockEmailRequest, ToolchainPreflightRequest,
    ToolchainConsentRequest,
)
from app.core.catalog import departments, agents, skills
from app.core.model_router import ModelRouter
from app.core.orchestrator import Orchestrator
from app.core.web_research import WebResearchService
from app.core.workspace import WorkspaceError, WorkspaceService
from app.core.job_queue import get_queue
from app.core.security import Principal, authenticate
from app.core.local_adapters import (
    decrypt_secret, encrypt_secret, key_fingerprint,
)
from app.core.toolchain_bootstrap import preflight as toolchain_preflight
from app.core.toolchain_bootstrap import install as install_toolchain


logger = logging.getLogger(__name__)

Base.metadata.create_all(bind=engine)
ensure_schema_compat()

app = FastAPI(title="AVCO API", version="0.5.0")
rate_limit_buckets: dict[str, list[float]] = {}


@app.middleware("http")
async def rate_limit_requests(request: Request, call_next):
    if request.url.path == "/health":
        return await call_next(request)
    limit = max(60, int(settings.rate_limit_requests_per_minute))
    key = request.client.host if request.client else "unknown"
    authorization = request.headers.get("authorization", "")
    if authorization.startswith("Bearer "):
        key = hashlib.sha256(
            authorization.removeprefix("Bearer ").encode("utf-8")
        ).hexdigest()
    now = datetime.now(timezone.utc).timestamp()
    recent = [
        timestamp
        for timestamp in rate_limit_buckets.get(key, [])
        if timestamp > now - 60
    ]
    if len(recent) >= limit:
        return Response(
            content="Rate limit exceeded.",
            status_code=429,
            headers={"Retry-After": "60"},
        )
    recent.append(now)
    rate_limit_buckets[key] = recent
    return await call_next(request)


def principal_filter(query, model, principal: Principal):
    return query.filter(model.tenant_id == principal.tenant_id)


def project_for_principal(
    project_id: int,
    db: Session,
    principal: Principal,
) -> Project:
    query = principal_filter(db.query(Project), Project, principal)
    if not principal.is_admin:
        query = query.filter(Project.owner_id == principal.subject)
    project = query.filter(Project.id == project_id).first()
    if project is None:
        raise HTTPException(status_code=404, detail="Project not found")
    return project


def job_for_principal(
    job_id: str,
    db: Session,
    principal: Principal,
) -> WorkflowJob:
    query = principal_filter(db.query(WorkflowJob), WorkflowJob, principal)
    if not principal.is_admin:
        query = query.filter(WorkflowJob.owner_id == principal.subject)
    job = query.filter(WorkflowJob.id == job_id).first()
    if job is None:
        raise HTTPException(status_code=404, detail="Workflow job not found")
    return job


def write_audit(
    db: Session,
    principal: Principal,
    action: str,
    resource_type: str,
    resource_id: str | int | None,
    detail: dict | None = None,
) -> None:
    db.add(AuditLog(
        tenant_id=principal.tenant_id,
        actor_id=principal.subject,
        role=principal.role,
        action=action,
        resource_type=resource_type,
        resource_id=str(resource_id) if resource_id is not None else None,
        detail=detail or {},
    ))


def record_usage(
    db: Session,
    principal: Principal,
    event_type: str,
    *,
    project_id: int | None = None,
    workflow_job_id: str | None = None,
    quantity: int = 1,
    detail: dict | None = None,
) -> None:
    db.add(UsageRecord(
        tenant_id=principal.tenant_id,
        owner_id=principal.subject,
        project_id=project_id,
        workflow_job_id=workflow_job_id,
        event_type=event_type,
        quantity=quantity,
        detail=detail or {},
    ))


def local_principal_if_direct(principal) -> Principal:
    if isinstance(principal, Principal):
        return principal
    return Principal(
        subject="local-user",
        tenant_id="local",
        role="admin",
    )


def enforce_job_quota(db: Session, principal: Principal) -> None:
    used = (
        db.query(UsageRecord)
        .filter(
            UsageRecord.tenant_id == principal.tenant_id,
            UsageRecord.event_type.in_(["job_submitted", "task_submitted"]),
            UsageRecord.created_at
            >= datetime.now(timezone.utc).replace(
                day=1, hour=0, minute=0, second=0, microsecond=0
            ),
        )
        .count()
    )
    if used >= settings.monthly_job_quota and not principal.is_admin:
        raise HTTPException(status_code=429, detail="Monthly job quota exceeded.")

@app.on_event("startup")
async def recover_interrupted_work_on_startup():
    """Recover orphaned work, then continue projects from persisted checkpoints."""
    db = SessionLocal()
    try:
        summary = recover_interrupted_projects(db)
        project_ids = summary.get("project_ids", [])
        if summary["projects_interrupted"]:
            logger.warning(
                "AVCO startup recovery: marked %s project(s) and %s task(s) INTERRUPTED",
                summary["projects_interrupted"],
                summary["tasks_interrupted"],
            )
        for project_id in project_ids:
            asyncio.create_task(_auto_resume_project(project_id))
            logger.info("AVCO queued automatic checkpoint resume for project_id=%s", project_id)
    except Exception:
        db.rollback()
        logger.exception("AVCO startup recovery failed")
        raise
    finally:
        db.close()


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


@app.get("/api/system/status")
async def system_status(
    db: Session = Depends(get_db),
    principal: Principal = Depends(authenticate),
):
    principal = local_principal_if_direct(principal)
    from app.models import WorkflowJob

    redis_status = "unavailable"
    queue = None
    try:
        queue = await get_queue()
        redis_status = "ok" if await queue.ping() else "unavailable"
    except Exception:
        redis_status = "unavailable"
    finally:
        if queue is not None:
            await queue.close()
    return {
        "api": "ok",
        "database": "ok",
        "redis": redis_status,
        "project_count": principal_filter(
            db.query(Project), Project, principal
        ).count(),
        "active_project_count": principal_filter(
            db.query(Project).filter(Project.status == "RUNNING"),
            Project,
            principal,
        ).count(),
        "queued_job_count": principal_filter(
            db.query(WorkflowJob).filter(
                WorkflowJob.status.in_(["QUEUED", "RUNNING"])
            ),
            WorkflowJob,
            principal,
        ).count(),
        "failed_job_count": principal_filter(
            db.query(WorkflowJob).filter(WorkflowJob.status == "FAILED"),
            WorkflowJob,
            principal,
        ).count(),
        "provider": settings.default_provider,
        "sandbox_mode": settings.workspace_sandbox_mode,
        "version": "0.5.0",
    }


@app.get("/api/usage")
def get_usage(
    db: Session = Depends(get_db),
    principal: Principal = Depends(authenticate),
):
    principal = local_principal_if_direct(principal)
    query = db.query(UsageRecord).filter(
        UsageRecord.tenant_id == principal.tenant_id
    )
    if not principal.is_admin:
        query = query.filter(UsageRecord.owner_id == principal.subject)
    rows = query.order_by(UsageRecord.id.desc()).limit(500).all()
    month_start = datetime.now(timezone.utc).replace(
        day=1, hour=0, minute=0, second=0, microsecond=0
    )
    jobs_used = (
        db.query(UsageRecord)
        .filter(
            UsageRecord.tenant_id == principal.tenant_id,
            UsageRecord.event_type.in_(["job_submitted", "task_submitted"]),
            UsageRecord.created_at >= month_start,
        )
        .count()
    )
    return {
        "tenant_id": principal.tenant_id,
        "subject": principal.subject,
        "monthly_job_quota": settings.monthly_job_quota,
        "monthly_jobs_used": jobs_used,
        "monthly_jobs_remaining": max(0, settings.monthly_job_quota - jobs_used),
        "records": [{
            "id": row.id,
            "event_type": row.event_type,
            "quantity": row.quantity,
            "owner_id": row.owner_id,
            "project_id": row.project_id,
            "workflow_job_id": row.workflow_job_id,
            "detail": row.detail,
            "created_at": _utc_iso(row.created_at),
        } for row in rows],
    }


@app.get("/api/audit")
def get_audit_log(
    db: Session = Depends(get_db),
    principal: Principal = Depends(authenticate),
):
    principal = local_principal_if_direct(principal)
    principal.require("admin")
    rows = (
        db.query(AuditLog)
        .filter(AuditLog.tenant_id == principal.tenant_id)
        .order_by(AuditLog.id.desc())
        .limit(500)
        .all()
    )
    return [{
        "id": row.id,
        "actor_id": row.actor_id,
        "role": row.role,
        "action": row.action,
        "resource_type": row.resource_type,
        "resource_id": row.resource_id,
        "detail": row.detail,
        "created_at": _utc_iso(row.created_at),
    } for row in rows]


@app.post("/api/toolchains/preflight")
def preflight_toolchains(
    payload: ToolchainPreflightRequest,
    db: Session = Depends(get_db),
    principal: Principal = Depends(authenticate),
):
    principal = local_principal_if_direct(principal)
    principal.require("admin", "member")
    result = toolchain_preflight(payload.request)
    mode = str(settings.toolchain_bootstrap_mode or "ask").lower()
    if mode not in {"ask", "guide-only", "auto-approved"}:
        raise HTTPException(
            status_code=500,
            detail="TOOLCHAIN_BOOTSTRAP_MODE must be ask, guide-only or auto-approved.",
        )
    result["mode"] = mode
    if mode == "guide-only":
        result["next_action"] = "FOLLOW_GUIDE"
        return result
    if not result["needs_consent"]:
        result["next_action"] = "PROCEED"
        return result

    install_record = ToolchainInstall(
        id=str(uuid.uuid4()),
        tenant_id=principal.tenant_id,
        owner_id=principal.subject,
        consent_token=str(uuid.uuid4()),
        request_summary=payload.request[:4000],
        missing_tools=[item["id"] for item in result["missing"]],
        install_plan=result["install_plan"],
        mode=mode,
        status=(
            "AUTO_APPROVED"
            if mode == "auto-approved"
            else "CONSENT_REQUIRED"
        ),
    )
    db.add(install_record)
    write_audit(
        db,
        principal,
        "toolchain.preflight",
        "toolchain_install",
        install_record.id,
        {
            "missing_tools": install_record.missing_tools,
            "mode": mode,
        },
    )
    db.commit()
    result["install_request_id"] = install_record.id
    result["consent_token"] = install_record.consent_token
    result["next_action"] = (
        "INSTALL_AUTOMATICALLY"
        if mode == "auto-approved"
        else "WAITING_FOR_USER_CONSENT"
    )
    return result


@app.post("/api/toolchains/consent")
async def consent_toolchain_install(
    payload: ToolchainConsentRequest,
    db: Session = Depends(get_db),
    principal: Principal = Depends(authenticate),
):
    principal = local_principal_if_direct(principal)
    principal.require("admin", "member")
    record = (
        db.query(ToolchainInstall)
        .filter(
            ToolchainInstall.consent_token == payload.consent_token,
            ToolchainInstall.tenant_id == principal.tenant_id,
        )
        .first()
    )
    if record is None:
        raise HTTPException(status_code=404, detail="Toolchain consent request not found")
    if not principal.is_admin and record.owner_id != principal.subject:
        raise HTTPException(status_code=403, detail="Toolchain consent access denied")
    if not payload.approved:
        record.status = "DECLINED"
        record.completed_at = datetime.now(timezone.utc)
        record.remember_consent = False
        db.commit()
        return {
            "install_request_id": record.id,
            "status": record.status,
            "installed": False,
            "guides": record.install_plan,
        }
    record.remember_consent = payload.remember
    record.status = "APPROVED"
    db.commit()

    results = []
    for item in record.install_plan:
        if item["id"] not in record.missing_tools:
            continue
        try:
            result = await asyncio.to_thread(
                install_toolchain,
                item["id"],
                settings.toolchain_install_timeout_seconds,
            )
        except Exception as exc:
            result = {
                "tool": item["id"],
                "status": "FAIL",
                "error": f"{type(exc).__name__}: {str(exc)[:1000]}",
            }
        results.append(result)
    record.result = {"results": results}
    record.status = (
        "COMPLETED"
        if results and all(item["status"] == "PASS" for item in results)
        else "FAILED"
    )
    record.error = (
        None
        if record.status == "COMPLETED"
        else "One or more approved toolchain installs failed."
    )
    record.completed_at = datetime.now(timezone.utc)
    write_audit(
        db,
        principal,
        "toolchain.install",
        "toolchain_install",
        record.id,
        {
            "tools": record.missing_tools,
            "status": record.status,
        },
    )
    db.commit()
    return {
        "install_request_id": record.id,
        "status": record.status,
        "results": results,
        "installed": record.status == "COMPLETED",
    }


@app.get("/api/platform/billing")
def get_local_billing(
    db: Session = Depends(get_db),
    principal: Principal = Depends(authenticate),
):
    principal = local_principal_if_direct(principal)
    query = db.query(BillingLedgerEntry).filter(
        BillingLedgerEntry.tenant_id == principal.tenant_id
    )
    if not principal.is_admin:
        query = query.filter(BillingLedgerEntry.owner_id == principal.subject)
    rows = query.order_by(BillingLedgerEntry.id.desc()).limit(500).all()
    return {
        "mode": "LOCAL_MOCK",
        "currency": settings.mock_currency,
        "real_charges": False,
        "balance_minor": sum(row.amount_minor for row in rows),
        "entries": [{
            "id": row.id,
            "kind": row.kind,
            "amount_minor": row.amount_minor,
            "currency": row.currency,
            "reference_id": row.reference_id,
            "description": row.description,
            "created_at": _utc_iso(row.created_at),
        } for row in rows],
    }


@app.post("/api/platform/payments/mock", status_code=201)
def create_mock_payment(
    payload: MockPaymentRequest,
    db: Session = Depends(get_db),
    principal: Principal = Depends(authenticate),
):
    principal = local_principal_if_direct(principal)
    principal.require("admin", "member")
    existing = (
        db.query(MockPayment)
        .filter(
            MockPayment.tenant_id == principal.tenant_id,
            MockPayment.owner_id == principal.subject,
            MockPayment.idempotency_key == payload.idempotency_key,
        )
        .first()
    )
    if existing is not None:
        return {
            "payment_id": existing.id,
            "status": existing.status,
            "mode": "MOCK_ONLY",
            "idempotent": True,
            "real_charge": False,
        }
    payment = MockPayment(
        id=str(uuid.uuid4()),
        tenant_id=principal.tenant_id,
        owner_id=principal.subject,
        idempotency_key=payload.idempotency_key,
        amount_minor=payload.amount_minor,
        currency=payload.currency,
        status=payload.outcome,
        description=payload.description,
    )
    db.add(payment)
    if payload.outcome == "SUCCEEDED":
        db.add(BillingLedgerEntry(
            id=str(uuid.uuid4()),
            tenant_id=principal.tenant_id,
            owner_id=principal.subject,
            kind="payment_mock",
            amount_minor=payload.amount_minor,
            currency=payload.currency,
            reference_id=payment.id,
            description=payload.description,
            mode="LOCAL_MOCK",
        ))
    write_audit(
        db,
        principal,
        "payment.mock",
        "mock_payment",
        payment.id,
        {
            "status": payload.outcome,
            "amount_minor": payload.amount_minor,
            "real_charge": False,
        },
    )
    db.commit()
    return {
        "payment_id": payment.id,
        "status": payment.status,
        "mode": "MOCK_ONLY",
        "idempotent": False,
        "real_charge": False,
    }


@app.get("/api/platform/payments/mock")
def list_mock_payments(
    db: Session = Depends(get_db),
    principal: Principal = Depends(authenticate),
):
    principal = local_principal_if_direct(principal)
    query = db.query(MockPayment).filter(
        MockPayment.tenant_id == principal.tenant_id
    )
    if not principal.is_admin:
        query = query.filter(MockPayment.owner_id == principal.subject)
    return [{
        "payment_id": row.id,
        "idempotency_key": row.idempotency_key,
        "amount_minor": row.amount_minor,
        "currency": row.currency,
        "status": row.status,
        "description": row.description,
        "mode": "MOCK_ONLY",
        "real_charge": False,
        "created_at": _utc_iso(row.created_at),
    } for row in query.order_by(MockPayment.created_at.desc()).limit(200)]


@app.put("/api/platform/secrets/{name}", status_code=201)
def put_local_secret(
    name: str,
    payload: LocalSecretRequest,
    db: Session = Depends(get_db),
    principal: Principal = Depends(authenticate),
):
    principal = local_principal_if_direct(principal)
    principal.require("admin")
    if name != payload.name:
        raise HTTPException(status_code=400, detail="Secret names do not match.")
    secret = (
        db.query(LocalSecret)
        .filter(
            LocalSecret.tenant_id == principal.tenant_id,
            LocalSecret.name == name,
        )
        .first()
    )
    encrypted = encrypt_secret(payload.value)
    if secret is None:
        secret = LocalSecret(
            id=str(uuid.uuid4()),
            tenant_id=principal.tenant_id,
            owner_id=principal.subject,
            name=name,
            encrypted_value=encrypted,
        )
    else:
        secret.encrypted_value = encrypted
        secret.updated_at = datetime.now(timezone.utc)
    db.add(secret)
    write_audit(
        db,
        principal,
        "secret.put",
        "local_secret",
        secret.id,
        {"name": name, "fingerprint": key_fingerprint(payload.value)},
    )
    db.commit()
    return {
        "name": secret.name,
        "mode": "LOCAL_ENCRYPTED",
        "fingerprint": key_fingerprint(payload.value),
        "updated_at": _utc_iso(secret.updated_at),
    }


@app.get("/api/platform/secrets")
def list_local_secrets(
    db: Session = Depends(get_db),
    principal: Principal = Depends(authenticate),
):
    principal = local_principal_if_direct(principal)
    principal.require("admin")
    rows = (
        db.query(LocalSecret)
        .filter(LocalSecret.tenant_id == principal.tenant_id)
        .order_by(LocalSecret.name.asc())
        .all()
    )
    return [{
        "id": row.id,
        "name": row.name,
        "mode": "LOCAL_ENCRYPTED",
        "has_value": bool(row.encrypted_value),
        "created_at": _utc_iso(row.created_at),
        "updated_at": _utc_iso(row.updated_at),
    } for row in rows]


@app.get("/api/platform/secrets/{name}/value")
def get_local_secret_value(
    name: str,
    db: Session = Depends(get_db),
    principal: Principal = Depends(authenticate),
):
    principal = local_principal_if_direct(principal)
    principal.require("admin")
    row = (
        db.query(LocalSecret)
        .filter(
            LocalSecret.tenant_id == principal.tenant_id,
            LocalSecret.name == name,
        )
        .first()
    )
    if row is None:
        raise HTTPException(status_code=404, detail="Secret not found")
    write_audit(
        db,
        principal,
        "secret.read",
        "local_secret",
        row.id,
        {"name": name},
    )
    db.commit()
    return {
        "name": row.name,
        "value": decrypt_secret(row.encrypted_value),
        "mode": "LOCAL_ENCRYPTED",
    }


@app.post("/api/platform/notifications/email/mock", status_code=201)
def send_mock_email(
    payload: MockEmailRequest,
    db: Session = Depends(get_db),
    principal: Principal = Depends(authenticate),
):
    principal = local_principal_if_direct(principal)
    principal.require("admin", "member")
    item = NotificationOutbox(
        id=str(uuid.uuid4()),
        tenant_id=principal.tenant_id,
        owner_id=principal.subject,
        channel="email",
        recipient=payload.recipient,
        subject=payload.subject,
        body=payload.body,
        status="MOCK_SENT",
        provider="LOCAL_OUTBOX",
    )
    db.add(item)
    write_audit(
        db,
        principal,
        "notification.email.mock",
        "notification_outbox",
        item.id,
        {"recipient": payload.recipient},
    )
    db.commit()
    return {
        "notification_id": item.id,
        "status": item.status,
        "provider": item.provider,
        "real_message_sent": False,
    }


@app.get("/api/platform/notifications")
def list_notifications(
    db: Session = Depends(get_db),
    principal: Principal = Depends(authenticate),
):
    principal = local_principal_if_direct(principal)
    query = db.query(NotificationOutbox).filter(
        NotificationOutbox.tenant_id == principal.tenant_id
    )
    if not principal.is_admin:
        query = query.filter(NotificationOutbox.owner_id == principal.subject)
    return [{
        "notification_id": row.id,
        "channel": row.channel,
        "recipient": row.recipient,
        "subject": row.subject,
        "body": row.body,
        "status": row.status,
        "provider": row.provider,
        "real_message_sent": False,
        "created_at": _utc_iso(row.created_at),
    } for row in query.order_by(NotificationOutbox.created_at.desc()).limit(200)]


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
async def understand_task(
    payload: TaskRequest,
    principal: Principal = Depends(authenticate),
):
    principal = local_principal_if_direct(principal)
    principal.require("admin", "member")
    """Preview semantic request analysis produced by AVCO's configured LLM."""
    try:
        return await orchestrator.analyze_request(
            request=payload.request,
            provider=payload.provider,
            language=payload.language,
        )
    except Exception as exc:
        logger.exception("LLM task understanding preview failed")
        raise HTTPException(
            status_code=502,
            detail=f"Task analysis failed: {type(exc).__name__}: {str(exc)[:500]}",
        ) from exc


@app.post("/api/research/search")
async def search_web(
    payload: ResearchRequest,
    principal: Principal = Depends(authenticate),
):
    principal = local_principal_if_direct(principal)
    principal.require("admin", "member")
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
    checks = {
        item["name"]: item["available"]
        for item in WorkspaceService().available_checks()
    }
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
        "implementation_stacks": {
            "web_node_typescript": {
                "status": "VERIFIED",
                "checks": {
                    "install": checks.get("node_install", False),
                    "build": checks.get("node_build", False),
                    "test": checks.get("node_test", False),
                },
            },
            "ios_swift_swiftui": {
                "status": "VERIFIED",
                "checks": {
                    "tests": checks.get("swift_test", False),
                    "simulator_build": checks.get("ios_build", False),
                },
            },
            "android_kotlin_compose": {
                "status": "VERIFIED",
                "checks": {
                    "build": checks.get("android_build", False),
                    "tests": checks.get("android_test", False),
                },
            },
            "react_native": {
                "status": "SOURCE_AND_DOCTOR_ONLY",
                "checks": {
                    "package_build": checks.get("node_build", False),
                    "doctor": checks.get("react_native_doctor", False),
                    "ios_native_binary": checks.get("ios_build", False),
                    "android_native_binary": checks.get("android_build", False),
                    "end_to_end_native_build_verified": False,
                },
            },
            "expo": {
                "status": "SOURCE_AND_DOCTOR_ONLY",
                "checks": {
                    "package_build": checks.get("node_build", False),
                    "doctor": checks.get("expo_doctor", False),
                    "ios_native_binary": checks.get("ios_build", False),
                    "android_native_binary": checks.get("android_build", False),
                    "end_to_end_native_build_verified": False,
                },
            },
            "flutter_dart": {
                "status": "AVAILABLE" if checks.get("flutter_test") else "UNAVAILABLE",
                "checks": {
                    "analyze": checks.get("flutter_analyze", False),
                    "test": checks.get("flutter_test", False),
                    "build": checks.get("flutter_build", False),
                },
            },
        },
    }


MAX_INPUT_BYTES = 50 * 1024 * 1024
ALLOWED_INPUT_SUFFIXES = {
    ".csv", ".tsv", ".txt", ".md", ".json", ".yaml", ".yml",
    ".xlsx", ".xls", ".pdf", ".docx", ".png", ".jpg", ".jpeg",
    ".webp", ".gif", ".zip",
}


@app.post("/api/uploads", status_code=201)
async def upload_project_input(
    file: UploadFile = File(...),
    principal: Principal = Depends(authenticate),
    db: Session = Depends(get_db),
):
    principal = local_principal_if_direct(principal)
    principal.require("admin", "member")
    """Store one untrusted user file until a Project claims it."""
    safe_name = Path(file.filename or "").name
    suffix = Path(safe_name).suffix.lower()
    if not safe_name or suffix not in ALLOWED_INPUT_SUFFIXES:
        raise HTTPException(
            status_code=400,
            detail=f"Unsupported input file type: {suffix or 'missing extension'}",
        )

    upload_root = Path(settings.uploads_dir).expanduser().resolve()
    upload_root.mkdir(parents=True, exist_ok=True)
    input_id = str(uuid.uuid4())
    stored_path = upload_root / f"{input_id}{suffix}"
    digest = hashlib.sha256()
    size_bytes = 0
    try:
        with stored_path.open("wb") as destination:
            while chunk := await file.read(1024 * 1024):
                size_bytes += len(chunk)
                if size_bytes > MAX_INPUT_BYTES:
                    raise HTTPException(
                        status_code=413,
                        detail="Input file exceeds the 50 MB limit.",
                    )
                digest.update(chunk)
                destination.write(chunk)
    except Exception:
        stored_path.unlink(missing_ok=True)
        raise

    try:
        record = ProjectInput(
            id=input_id,
            filename=safe_name,
            media_type=file.content_type or "application/octet-stream",
            path=str(stored_path),
            size_bytes=size_bytes,
            sha256=digest.hexdigest(),
            tenant_id=principal.tenant_id,
            owner_id=principal.subject,
        )
        db.add(record)
        write_audit(
            db,
            principal,
            "input.upload",
            "project_input",
            record.id,
            {"filename": safe_name, "size_bytes": size_bytes},
        )
        record_usage(
            db,
            principal,
            "input_uploaded",
            quantity=size_bytes,
            detail={"filename": safe_name},
        )
        db.commit()
    except Exception:
        db.rollback()
        raise

    return {
        "input_id": input_id,
        "filename": safe_name,
        "media_type": file.content_type or "application/octet-stream",
        "size_bytes": size_bytes,
        "sha256": digest.hexdigest(),
    }


def _attach_project_inputs(
    project: Project,
    input_ids: list[str],
    db: Session,
    principal: Principal | None = None,
) -> list[dict]:
    principal = local_principal_if_direct(principal)
    if not input_ids:
        return []
    records = (
        db.query(ProjectInput)
        .filter(
            ProjectInput.id.in_(list(dict.fromkeys(input_ids))),
            ProjectInput.tenant_id == principal.tenant_id,
        )
        .all()
    )
    found_ids = {record.id for record in records}
    missing = [input_id for input_id in input_ids if input_id not in found_ids]
    if missing:
        raise HTTPException(
            status_code=400,
            detail=f"Unknown input IDs: {', '.join(missing[:5])}",
        )
    claimed = [record for record in records if record.project_id not in {None, project.id}]
    wrong_owner = [
        record for record in records
        if not principal.is_admin and record.owner_id != principal.subject
    ]
    if claimed:
        raise HTTPException(
            status_code=409,
            detail="One or more input files already belong to another project.",
        )
    if wrong_owner:
        raise HTTPException(status_code=403, detail="Input file access denied.")

    workspace = WorkspaceService()
    input_root = workspace.project_root(project.id) / "inputs"
    input_root.mkdir(parents=True, exist_ok=True)
    attached = []
    safe_names = [Path(record.filename).name for record in records]
    if len(safe_names) != len(set(safe_names)):
        raise HTTPException(
            status_code=409,
            detail="Uploaded files must have unique filenames.",
        )
    for record in records:
        source = Path(record.path).resolve()
        if not source.is_file():
            raise HTTPException(
                status_code=410,
                detail=f"Input file is no longer available: {record.filename}",
            )
        destination = input_root / Path(record.filename).name
        shutil.copyfile(source, destination)
        record.project_id = project.id
        attached.append({
            "input_id": record.id,
            "filename": record.filename,
            "workspace_path": f"inputs/{destination.name}",
            "media_type": record.media_type,
            "size_bytes": record.size_bytes,
            "sha256": record.sha256,
        })
    db.add_all(records)
    return attached


@app.post("/api/tasks")
async def create_task(
    payload: TaskRequest,
    db: Session = Depends(get_db),
    principal: Principal = Depends(authenticate),
):
    principal = local_principal_if_direct(principal)
    principal.require("admin", "member")
    enforce_job_quota(db, principal)
    attached_inputs: list[dict] = []
    resume_state = None
    if payload.project_id is not None:
        project = project_for_principal(payload.project_id, db, principal)
        if not payload.resume:
            raise HTTPException(status_code=400, detail="Resume flag is required for an existing project")
        if project.status not in {"INTERRUPTED", "FAILED", "REVIEW_REQUIRED"}:
            raise HTTPException(
                status_code=409,
                detail=f"Project cannot be resumed from status {project.status}",
            )
        resume_state = _build_resume_state(project.id, db)
        attached_inputs = [
            {
                "workspace_path": f"inputs/{record.filename}",
                "media_type": record.media_type,
                "size_bytes": record.size_bytes,
                "sha256": record.sha256,
            }
            for record in db.query(ProjectInput).filter(
                ProjectInput.project_id == project.id
            ).all()
        ]
        project.status = "RUNNING"
        db.add(AgentEvent(
            agent_code="executive_03",
            event_type="PROJECT_RESUME_STARTED",
            detail={
                "project_id": project.id,
                "provider": payload.provider,
                "language": payload.language,
                "restored_plan": bool(resume_state.get("plan")),
                "restored_completed_steps": len(resume_state.get("completed_steps", {})),
            },
        ))
        db.commit()
        db.refresh(project)
    else:
        project = Project(
            title=payload.title or payload.request[:80],
            request=payload.request,
            status="RUNNING",
            tenant_id=principal.tenant_id,
            owner_id=principal.subject,
        )
        db.add(project)
        db.flush()
        write_audit(
            db,
            principal,
            "project.create",
            "project",
            project.id,
            {"provider": payload.provider},
        )
        record_usage(
            db,
            principal,
            "task_submitted",
            project_id=project.id,
            detail={"provider": payload.provider},
        )
        db.add(BillingLedgerEntry(
            id=str(uuid.uuid4()),
            tenant_id=principal.tenant_id,
            owner_id=principal.subject,
            kind="job_estimate",
            amount_minor=-abs(settings.mock_job_unit_cost),
            currency=settings.mock_currency,
            reference_id=payload.workflow_job_id or f"project-{project.id}",
            description="Local estimated cost for one AVCO workflow job; no real charge.",
            mode="LOCAL_MOCK",
        ))
        attached_inputs = _attach_project_inputs(
            project,
            payload.input_ids,
            db,
            principal,
        )
        if payload.workflow_job_id:
            workflow_job = (
                db.query(WorkflowJob)
                .filter(
                    WorkflowJob.id == payload.workflow_job_id,
                    WorkflowJob.tenant_id == principal.tenant_id,
                    WorkflowJob.owner_id == principal.subject,
                )
                .first()
            )
            if workflow_job is not None:
                workflow_job.project_id = project.id
                db.add(workflow_job)
        db.add(AgentEvent(
            agent_code="executive_03",
            event_type="PROJECT_CREATED",
            detail={
                "project_id": project.id,
                "provider": payload.provider,
                "language": payload.language,
                "input_ids": payload.input_ids,
                "inputs": attached_inputs,
            },
        ))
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
                        "agent_name": agent["name"],
                        "title": item["title"],
                        "department": agent["department"],
                        "skill": item["skill"],
                        "provider": item.get("provider", payload.provider),
                        "stage": stage,
                        "action": item.get("action") or item.get("description") or item["title"],
                        "input_summary": item.get("input_summary", ""),
                        "expected_output": item.get("expected_output", ""),
                        "task_role": item.get("task_role"),
                        "specialization_instructions": item.get("specialization_instructions"),
                        "execution_tools": item.get("execution_tools", []),
                        "tool_trace": item.get("tool_trace", []),
                        "handoff_to": item.get("handoff_to", ""),
                        "step_number": item.get("step_number"),
                        "total_steps": item.get("total_steps"),
                        "estimated_duration_minutes": item.get("estimated_duration_minutes"),
                        "execution_trace": item.get("execution_trace"),
                    }
                )
            )
            db.commit()
            logger.info(
                "AVCO_JOB_STARTED %s",
                json.dumps({
                    "project_id": project.id,
                    "task_id": task.id,
                    "agent_code": agent["code"],
                    "agent_name": agent["name"],
                    "stage": stage,
                    "skill": item.get("skill"),
                    "execution_trace": {
                        "schema_version": (item.get("execution_trace") or {}).get("schema_version"),
                        "job_id": (item.get("execution_trace") or {}).get("job_id"),
                        "stage": (item.get("execution_trace") or {}).get("stage"),
                        "status": (item.get("execution_trace") or {}).get("status"),
                        "input_sections": list(
                            ((item.get("execution_trace") or {}).get("input_snapshot") or {}).keys()
                        ),
                        "research_trace": (item.get("execution_trace") or {}).get("research_trace"),
                    },
                }, ensure_ascii=False, default=str),
            )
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
                    "agent_name": agent["name"],
                    "title": item["title"],
                    "department": agent["department"],
                    "skill": item["skill"],
                    "provider": item.get("provider", payload.provider),
                    "stage": stage,
                    "action": item.get("action") or item.get("description") or item["title"],
                    "input_summary": item.get("input_summary", ""),
                    "expected_output": item.get("expected_output", ""),
                    "task_role": item.get("task_role"),
                    "specialization_instructions": item.get("specialization_instructions"),
                    "execution_tools": item.get("execution_tools", []),
                    "tool_trace": item.get("tool_trace", []),
                    "handoff_to": item.get("handoff_to", ""),
                    "step_number": item.get("step_number"),
                    "total_steps": item.get("total_steps"),
                    "estimated_duration_minutes": item.get("estimated_duration_minutes"),
                    "execution_trace": item.get("execution_trace"),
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
            "action": item.get("action") or item.get("description") or item["title"],
            "input_summary": item.get("input_summary", ""),
            "expected_output": item.get("expected_output", ""),
            "task_role": item.get("task_role"),
            "specialization_instructions": item.get("specialization_instructions"),
            "handoff_to": item.get("handoff_to", ""),
            "step_number": item.get("step_number"),
            "total_steps": item.get("total_steps"),
            "status": "COMPLETED",
            "result": item["result"],
            "execution_trace": item.get("execution_trace"),
        })
        trace = item.get("execution_trace") or {}
        logger.info(
            "AVCO_JOB_COMPLETED %s",
            json.dumps({
                "project_id": project.id,
                "task_id": task.id,
                "agent_code": agent["code"],
                "agent_name": agent["name"],
                "stage": stage,
                "skill": item.get("skill"),
                "status": trace.get("status", "COMPLETED"),
                "duration_ms": trace.get("duration_ms"),
                "output": trace.get("output"),
                "research_trace": trace.get("research_trace"),
            }, ensure_ascii=False, default=str),
        )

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
        execution_request = payload.request
        if attached_inputs:
            execution_request += (
                "\n\nAVCO_ATTACHED_INPUTS:\n"
                + "\n".join(
                    f"- {item['workspace_path']} ({item['media_type']}, "
                    f"{item['size_bytes']} bytes, sha256={item['sha256']})"
                    for item in attached_inputs
                )
            )
        workflow = await orchestrator.run_multi_agent(
            execution_request,
            provider=payload.provider,
            on_task_event=persist_task_event,
            on_office_event=persist_office_event,
            project_id=project.id,
            language=payload.language,
            resume_state=resume_state,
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
                    "task_count": db.query(Task).filter(Task.project_id == project.id).count(),
                    "plan_source": workflow["plan_source"],
                    "request_contract": workflow.get("request_contract", {}),
                    "quality_gate": workflow["quality_gate"],
                    "final_output_task_id": next(
                        (
                            item["id"] for item in reversed(_serialize_project_tasks(project.id, db))
                            if item.get("stage") == "synthesis" and item.get("status") == "COMPLETED"
                        ),
                        None
                    ),
                    "report_url": f"/api/projects/{project.id}/report.md"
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
            "request_contract": workflow.get("request_contract", {}),
            "capability_snapshot": workflow.get("capability_snapshot"),
            "task_count": db.query(Task).filter(Task.project_id == project.id).count(),
            "tasks": _serialize_project_tasks(project.id, db),
            "quality_gate": workflow["quality_gate"],
            "team_meeting": workflow.get("team_meeting"),
            "video_artifact": video_artifact,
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
            last_task_event = (
                db.query(AgentEvent)
                .filter(
                    AgentEvent.agent_code == task.agent_code,
                    AgentEvent.detail["task_id"].as_integer() == task.id
                )
                .order_by(AgentEvent.id.desc())
                .first()
            )
            task_metadata = dict(last_task_event.detail or {}) if last_task_event else {}
            failure_trace = dict(task_metadata.get("execution_trace") or {})
            failure_trace.update({
                "status": "FAILED",
                "failure_reason": str(exc)[:1000],
                "completed_at": datetime.now(timezone.utc).isoformat(),
            })
            task_metadata["execution_trace"] = failure_trace
            task.status = "FAILED"
            logger.error(
                "AVCO_JOB_FAILED %s",
                json.dumps({
                    "project_id": project.id,
                    "task_id": task.id,
                    "agent_code": task.agent_code,
                    "reason": str(exc)[:1000],
                    "execution_trace": failure_trace,
                }, ensure_ascii=False, default=str),
            )
            db.add(
                AgentEvent(
                    agent_code=task.agent_code,
                    event_type="TASK_FAILED",
                    detail={
                        **task_metadata,
                        "project_id": project.id,
                        "task_id": task.id,
                        "agent_name": task_metadata.get("agent_name", task.agent_code),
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

        error_message = str(exc).strip() or "No additional error message was provided"
        db.add(
            AgentEvent(
                agent_code="executive_03",
                event_type="PROJECT_FAILED",
                detail={
                    "project_id": project.id,
                    "title": project.title,
                    "reason": error_message[:1000],
                    "exception_type": type(exc).__name__,
                    "completed_task_count": db.query(Task).filter(Task.project_id == project.id, Task.status == "COMPLETED").count()
                }
            )
        )
        db.commit()

        raise HTTPException(
            status_code=502,
            detail=f"{type(exc).__name__}: {error_message}"
        )


@app.post("/api/jobs", status_code=202, response_model=JobSubmissionResponse)
async def submit_workflow_job(
    payload: TaskRequest,
    db: Session = Depends(get_db),
    principal: Principal = Depends(authenticate),
):
    principal = local_principal_if_direct(principal)
    principal.require("admin", "member")
    enforce_job_quota(db, principal)
    toolchain_report = toolchain_preflight(payload.request)
    if toolchain_report["needs_consent"]:
        raise HTTPException(
            status_code=428,
            detail={
                "code": "TOOLCHAIN_CONSENT_REQUIRED",
                "message": (
                    "Required tooling is missing. Run /api/toolchains/preflight "
                    "and approve the install plan, or follow its guide."
                ),
                "missing_tools": [
                    item["id"] for item in toolchain_report["missing"]
                ],
                "preflight": toolchain_report,
            },
        )
    """Queue a durable workflow instead of holding the HTTP request open."""
    if payload.project_id is not None:
        project = project_for_principal(payload.project_id, db, principal)
        if not payload.resume:
            raise HTTPException(
                status_code=400,
                detail="Resume flag is required for an existing project",
            )
        if project.status not in {"INTERRUPTED", "FAILED", "REVIEW_REQUIRED"}:
            raise HTTPException(
                status_code=409,
                detail=f"Project cannot be resumed from status {project.status}",
            )

    workflow_job = WorkflowJob(
        id=str(uuid.uuid4()),
        project_id=payload.project_id,
        request=payload.request,
        title=payload.title or (
            project.title if payload.project_id is not None else payload.request[:80]
        ),
        provider=payload.provider,
        language=payload.language,
        input_ids=payload.input_ids,
        tenant_id=principal.tenant_id,
        owner_id=principal.subject,
        status="QUEUED",
    )
    db.add(workflow_job)
    write_audit(
        db,
        principal,
        "job.submit",
        "workflow_job",
        workflow_job.id,
        {"provider": payload.provider, "project_id": payload.project_id},
    )
    record_usage(
        db,
        principal,
        "job_submitted",
        project_id=payload.project_id,
        workflow_job_id=workflow_job.id,
        detail={"provider": payload.provider},
    )
    db.commit()
    db.refresh(workflow_job)

    try:
        queue = await get_queue()
        queued_job = await queue.enqueue_job(
            "execute_workflow_job",
            workflow_job.id,
            _job_id=workflow_job.id,
        )
        if queued_job is None:
            raise RuntimeError("The workflow job was not accepted by Redis")
        workflow_job.arq_job_id = queued_job.job_id
        db.commit()
        await queue.close()
    except Exception as exc:
        db.rollback()
        workflow_job = (
            db.query(WorkflowJob)
            .filter(WorkflowJob.id == workflow_job.id)
            .one()
        )
        workflow_job.status = "FAILED"
        workflow_job.error = f"{type(exc).__name__}: {str(exc)[:1000]}"
        workflow_job.completed_at = datetime.now(timezone.utc)
        db.commit()
        logger.exception("Could not enqueue workflow job_id=%s", workflow_job.id)
        raise HTTPException(
            status_code=503,
            detail="Background queue is unavailable. Start Redis and the AVCO worker.",
        ) from exc

    return {
        "job_id": workflow_job.id,
        "status": workflow_job.status,
        "created_at": _utc_iso(workflow_job.created_at),
    }


def _serialize_workflow_job(job: WorkflowJob) -> dict:
    return {
        "job_id": job.id,
        "arq_job_id": job.arq_job_id,
        "project_id": job.project_id,
        "status": job.status,
        "result": job.result,
        "error": job.error,
        "created_at": _utc_iso(job.created_at),
        "started_at": _utc_iso(job.started_at),
        "completed_at": _utc_iso(job.completed_at),
    }


@app.get("/api/jobs/{job_id}")
def get_workflow_job(
    job_id: str,
    db: Session = Depends(get_db),
    principal: Principal = Depends(authenticate),
):
    principal = local_principal_if_direct(principal)
    job = job_for_principal(job_id, db, principal)
    return _serialize_workflow_job(job)


@app.post("/api/jobs/{job_id}/cancel")
async def cancel_workflow_job(
    job_id: str,
    db: Session = Depends(get_db),
    principal: Principal = Depends(authenticate),
):
    principal = local_principal_if_direct(principal)
    principal.require("admin", "member")
    job = job_for_principal(job_id, db, principal)
    if job.status in {"COMPLETED", "FAILED", "CANCELLED"}:
        return _serialize_workflow_job(job)

    try:
        if job.arq_job_id:
            queue = await get_queue()
            from arq.jobs import Job

            cancelled = await Job(job.arq_job_id, queue).abort(timeout=5)
            await queue.close()
            if not cancelled and job.status == "RUNNING":
                raise RuntimeError("The running ARQ job could not be cancelled")
    except Exception as exc:
        logger.exception("Could not cancel workflow job_id=%s", job.id)
        raise HTTPException(
            status_code=503,
            detail=f"Cancellation failed: {type(exc).__name__}: {str(exc)[:500]}",
        ) from exc

    job.status = "CANCELLED"
    job.error = "Cancelled by the user."
    job.completed_at = datetime.now(timezone.utc)
    write_audit(
        db,
        principal,
        "job.cancel",
        "workflow_job",
        job.id,
        {"project_id": job.project_id},
    )
    db.commit()
    return _serialize_workflow_job(job)


def _build_resume_state(project_id: int, db: Session) -> dict:
    """Rebuild workflow checkpoints from persisted project, task and meeting records."""
    tasks = _serialize_project_tasks(project_id, db)
    planning_task = next((
        task for task in tasks
        if task.get("stage") == "planning" and task.get("status") == "COMPLETED" and task.get("result")
    ), None)

    plan = []
    plan_source = "restored_checkpoint"
    planning_result = None
    planning_provider = "auto"
    if planning_task:
        planning_result = planning_task.get("result")
        planning_provider = planning_task.get("provider") or "auto"
        try:
            parsed = json.loads(planning_result)
            if isinstance(parsed, dict) and isinstance(parsed.get("tasks"), list):
                plan = parsed["tasks"]
                plan_source = parsed.get("plan_source", plan_source)
        except (TypeError, ValueError):
            logger.warning("Could not parse saved plan for project_id=%s", project_id)

    completed_steps = {}
    for task in tasks:
        step_number = task.get("step_number")
        assigned_tools = set(task.get("execution_tools") or [])
        assigned_skill = str(task.get("skill") or "")
        tool_trace = [
            trace for trace in task.get("tool_trace") or []
            if isinstance(trace, dict)
        ]
        confirmed_write = any(
            trace.get("status") in {"COMPLETED", "PASS"}
            and isinstance(trace.get("result"), dict)
            and trace["result"].get("written") is True
            for trace in tool_trace
        )
        confirmed_checks = any(
            trace.get("tool") == "workspace.run_check"
            and isinstance(trace.get("result"), dict)
            and trace["result"].get("status") == "PASS"
            for trace in tool_trace
        )
        completed_assigned_tools = all(
            (
                tool_name in {"workspace.list_files", "workspace.read_file"}
                and any(
                    trace.get("tool") == tool_name
                    and trace.get("status") != "ERROR"
                    for trace in tool_trace
                )
            )
            or (
                tool_name in {"workspace.write_file", "workspace.write_files"}
                and confirmed_write
            )
            or (
                tool_name == "workspace.run_check"
                and confirmed_checks
            )
            for tool_name in assigned_tools
        )
        requires_confirmed_write = (
            assigned_skill.endswith("_implementation")
            or (
                str(task.get("agent_code") or "") == "research_08"
                and bool(assigned_tools.intersection({
                    "workspace.write_file",
                    "workspace.write_files",
                }))
            )
        )
        retryable_data_limitation = (
            assigned_skill == "data_analysis"
            and "NEEDS_EVIDENCE" in str(task.get("result") or "")
        )
        if (task.get("stage") == "execution" and task.get("status") == "COMPLETED"
                and task.get("department") != "quality"
                and step_number is not None and task.get("result")
                and (
                    not requires_confirmed_write
                    or completed_assigned_tools
                )
                and not retryable_data_limitation):
            completed_steps[str(step_number)] = {
                "task_id": task["id"],
                "result": task["result"],
                "provider": task.get("provider") or "auto",
                "execution_tools": task.get("execution_tools", []),
                "tool_trace": task.get("tool_trace", []),
                "task_role": task.get("task_role"),
                "specialization_instructions": task.get("specialization_instructions"),
                "execution_trace": task.get("execution_trace"),
            }

    meeting_event = (
        db.query(AgentEvent)
        .filter(
            AgentEvent.event_type == "MEETING_ENDED",
            AgentEvent.detail["project_id"].as_integer() == project_id,
        )
        .order_by(AgentEvent.id.desc())
        .first()
    )
    team_meeting = None
    if meeting_event:
        detail = meeting_event.detail or {}
        team_meeting = {
            "meeting_id": detail.get("meeting_id"),
            "room_id": detail.get("room_id", "main_meeting_room"),
            "status": detail.get("status", "COMPLETED"),
            "participants": detail.get("participants", []),
            "contributions": detail.get("contributions", []),
            "minutes": detail.get("minutes", ""),
            "provider": [],
        }

    synthesis_task = next((
        task for task in reversed(tasks)
        if task.get("stage") == "synthesis" and task.get("status") == "COMPLETED" and task.get("result")
    ), None)
    synthesis_result = ({
        "task_id": synthesis_task["id"],
        "result": synthesis_task["result"],
        "provider": synthesis_task.get("provider") or "auto",
    } if synthesis_task else None)

    return {
        "plan": plan,
        "plan_source": plan_source,
        "planning_result": planning_result,
        "planning_provider": planning_provider,
        "completed_steps": completed_steps,
        "team_meeting": team_meeting,
        "synthesis_result": synthesis_result,
    }


async def _auto_resume_project(project_id: int):
    """Continue one project interrupted by the previous backend process."""
    db = SessionLocal()
    try:
        project = db.query(Project).filter(Project.id == project_id).first()
        if project is None or project.status != "INTERRUPTED":
            return
        start_event = (
            db.query(AgentEvent)
            .filter(
                AgentEvent.detail["project_id"].as_integer() == project_id,
                AgentEvent.event_type.in_(["PROJECT_CREATED", "PROJECT_RESUME_STARTED"]),
            )
            .order_by(AgentEvent.id.desc())
            .first()
        )
        metadata = dict(start_event.detail or {}) if start_event else {}
        payload = TaskRequest(
            request=project.request,
            title=project.title,
            provider=metadata.get("provider", "auto"),
            project_id=project.id,
            resume=True,
            language=metadata.get("language", "vi"),
        )
        await create_task(
            payload,
            db,
            Principal(
                subject=project.owner_id,
                tenant_id=project.tenant_id,
                role="admin",
            ),
        )
    except Exception:
        logger.exception("AVCO automatic resume failed for project_id=%s", project_id)
    finally:
        db.close()


@app.post("/api/projects/{project_id}/resume")
async def resume_project(
    project_id: int,
    language: str = "vi",
    provider: str = "auto",
    db: Session = Depends(get_db),
    principal: Principal = Depends(authenticate),
):
    principal = local_principal_if_direct(principal)
    principal.require("admin", "member")
    """Manually continue a failed or interrupted project from its latest checkpoint."""
    project = project_for_principal(project_id, db, principal)
    payload = TaskRequest(
        request=project.request,
        title=project.title,
        provider=provider,
        project_id=project.id,
        resume=True,
        language=language,
    )
    return await create_task(payload, db, principal)

@app.get("/api/projects")
def get_projects(
    db: Session = Depends(get_db),
    principal: Principal = Depends(authenticate),
):
    principal = local_principal_if_direct(principal)
    query = principal_filter(db.query(Project), Project, principal)
    if not principal.is_admin:
        query = query.filter(Project.owner_id == principal.subject)
    return [
        {
            "id": p.id,
            "title": p.title,
            "status": p.status,
            "created_at": p.created_at
        }
        for p in (
            query.order_by(Project.id.desc())
            .limit(100)
            .all()
        )
    ]


@app.get("/api/events")
def get_events(
    project_id: int | None = None,
    db: Session = Depends(get_db),
    principal: Principal = Depends(authenticate),
):
    principal = local_principal_if_direct(principal)
    project_query = principal_filter(db.query(Project), Project, principal)
    if not principal.is_admin:
        project_query = project_query.filter(Project.owner_id == principal.subject)
    allowed_ids = [row.id for row in project_query.all()]
    if project_id is not None and project_id not in allowed_ids:
        raise HTTPException(status_code=404, detail="Project not found")
    query = db.query(AgentEvent).order_by(AgentEvent.id.desc())
    query = query.filter(
        AgentEvent.detail["project_id"].as_integer().in_(allowed_ids)
    )
    if project_id is not None:
        query = query.filter(AgentEvent.detail["project_id"].as_integer() == project_id)
    rows = query.limit(500).all()
    return _serialize_event_rows(rows, project_id)


@app.get("/api/projects/{project_id}/events/stream")
async def stream_project_events(
    project_id: int,
    request: Request,
    principal: Principal = Depends(authenticate),
):
    principal = local_principal_if_direct(principal)
    """Push project event records as SSE without long HTTP task requests."""
    async def event_generator():
        last_id = 0
        while not await request.is_disconnected():
            db = SessionLocal()
            try:
                rows = (
                    db.query(AgentEvent)
                    .filter(
                        AgentEvent.detail["project_id"].as_integer() == project_id
                    )
                    .order_by(AgentEvent.id.asc())
                    .all()
                )
                new_rows = [row for row in rows if row.id > last_id]
                if new_rows:
                    last_id = new_rows[-1].id
                    payload = json.dumps(
                        _serialize_event_rows(new_rows, project_id),
                        ensure_ascii=False,
                        default=str,
                    )
                    yield f"id: {last_id}\nevent: project-event\ndata: {payload}\n\n"
                else:
                    yield ": keep-alive\n\n"
            finally:
                db.close()
            await asyncio.sleep(1)

    project_db = SessionLocal()
    try:
        project_for_principal(project_id, project_db, principal)
    finally:
        project_db.close()
    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
        },
    )


def _utc_iso(value):
    if value is None:
        return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc).isoformat()


def _duration_seconds(started_at, ended_at):
    if started_at is None or ended_at is None:
        return None
    if started_at.tzinfo is None:
        started_at = started_at.replace(tzinfo=timezone.utc)
    if ended_at.tzinfo is None:
        ended_at = ended_at.replace(tzinfo=timezone.utc)
    return max(0, int((ended_at - started_at).total_seconds()))


def _local_vn_time(value):
    if value is None:
        return "Chưa có dữ liệu"
    if isinstance(value, str):
        value = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(ZoneInfo("Asia/Ho_Chi_Minh")).strftime("%d/%m/%Y %H:%M:%S")


def _format_duration(seconds):
    if seconds is None:
        return "Chưa có dữ liệu"
    seconds = max(0, int(seconds))
    if seconds < 60:
        return f"{seconds} giây"
    if seconds < 3600:
        return f"{seconds // 60} phút {seconds % 60} giây"
    hours, remainder = divmod(seconds, 3600)
    minutes = remainder // 60
    if hours < 24:
        return f"{hours} giờ {minutes} phút"
    days, hours = divmod(hours, 24)
    return f"{days} ngày {hours} giờ"


def _event_location(event_type: str, detail: dict) -> str:
    explicit = detail.get("location")
    if explicit:
        return str(explicit)
    stage = detail.get("stage")
    if stage in {"planning", "synthesis"}:
        return "Phòng điều hành · Bàn Project Manager"
    if event_type.startswith("MEETING_"):
        return "Phòng họp chính · AVCO HQ"
    if event_type.startswith("PROJECT_"):
        return "AVCO HQ · Điều phối"
    department_locations = {
        "executive": "Phòng điều hành",
        "research": "Phòng nghiên cứu",
        "marketing": "Phòng marketing",
        "creative": "Phòng sáng tạo",
        "production": "Phòng sản xuất",
        "quality": "Phòng kiểm định chất lượng"
    }
    department = detail.get("department")
    if department:
        return department_locations.get(str(department), f"Khu vực {department}")
    return "Văn phòng AVCO"


def _serialize_project_tasks(project_id: int, db: Session):
    tasks = (
        db.query(Task)
        .filter(Task.project_id == project_id)
        .order_by(Task.id.asc())
        .all()
    )
    event_rows = (
        db.query(AgentEvent)
        .filter(AgentEvent.detail["project_id"].as_integer() == project_id)
        .order_by(AgentEvent.id.desc())
        .limit(500)
        .all()
    )
    metadata_by_task = {}
    task_times = {}
    for event in event_rows:
        detail = event.detail or {}
        if detail.get("project_id") != project_id:
            continue
        task_id = detail.get("task_id")
        if task_id is None:
            continue
        if task_id not in metadata_by_task:
            metadata_by_task[task_id] = detail
        timing = task_times.setdefault(task_id, {"started_at": None, "ended_at": None})
        if event.event_type == "TASK_STARTED":
            timing["started_at"] = event.created_at
        elif event.event_type in {"TASK_COMPLETED", "PLAN_CREATED", "TASK_FAILED", "TASK_INTERRUPTED"}:
            timing["ended_at"] = event.created_at

    result = []
    for task in tasks:
        metadata = metadata_by_task.get(task.id, {})
        timing = task_times.get(task.id, {})
        # A database row's creation time is not proof that execution began.
        # Only a persisted TASK_STARTED event is treated as the real start time.
        started_at = timing.get("started_at")
        ended_at = timing.get("ended_at")
        result.append({
            "id": task.id,
            "title": task.title,
            "description": task.description,
            "department": task.department,
            "agent_code": task.agent_code,
            "agent_name": metadata.get("agent_name", task.agent_code),
            "status": task.status,
            "result": task.result,
            "stage": metadata.get("stage", "execution"),
            "skill": metadata.get("skill", ""),
            "action": metadata.get("action") or metadata.get("description") or task.description or task.title,
            "location": _event_location("TASK_STARTED", metadata | {"department": task.department}),
            "input_summary": metadata.get("input_summary", ""),
            "expected_output": metadata.get("expected_output", ""),
            "task_role": metadata.get("task_role"),
            "specialization_instructions": metadata.get("specialization_instructions"),
            "execution_tools": metadata.get("execution_tools", []),
            "tool_trace": metadata.get("tool_trace", []),
            "handoff_to": metadata.get("handoff_to", ""),
            "step_number": metadata.get("step_number"),
            "total_steps": metadata.get("total_steps"),
            "estimated_duration_minutes": metadata.get("estimated_duration_minutes"),
            "provider": metadata.get("provider", ""),
            "created_at": _utc_iso(task.created_at),
            "started_at": _utc_iso(started_at),
            "ended_at": _utc_iso(ended_at),
            "duration_seconds": _duration_seconds(started_at, ended_at),
            "execution_trace": metadata.get("execution_trace"),
            "log_url": f"/api/projects/{project_id}/tasks/{task.id}/log.json",
        })
    return result


def _serialize_event_rows(rows, project_id: int | None = None):
    project_rows = [
        event for event in rows
        if isinstance(event.detail, dict)
        and (
            project_id is None
            or event.detail.get("project_id") == project_id
        )
    ]
    task_started_at = {}
    meeting_started_at = {}
    for event in reversed(project_rows):
        detail = event.detail or {}
        project_key = detail.get("project_id")
        task_id = detail.get("task_id")
        if task_id is not None and event.event_type == "TASK_STARTED":
            task_started_at[(project_key, task_id)] = event.created_at
        if event.event_type == "MEETING_STARTED":
            meeting_started_at[(project_key, detail.get("meeting_id"))] = event.created_at

    result = []
    for event in project_rows:
        detail = event.detail or {}
        project_key = detail.get("project_id")
        task_id = detail.get("task_id")
        duration = None
        if event.event_type in {"TASK_COMPLETED", "PLAN_CREATED", "TASK_FAILED", "TASK_INTERRUPTED"} and task_id is not None:
            duration = _duration_seconds(
                task_started_at.get((project_key, task_id)),
                event.created_at
            )
        elif event.event_type == "MEETING_ENDED":
            duration = _duration_seconds(
                meeting_started_at.get((project_key, detail.get("meeting_id"))),
                event.created_at
            )
        result.append({
            "id": event.id,
            "agent_code": event.agent_code,
            "agent_name": detail.get("agent_name", event.agent_code),
            "event_type": event.event_type,
            "detail": detail,
            "action": detail.get("action") or detail.get("title") or event.event_type,
            "location": _event_location(event.event_type, detail),
            "duration_seconds": duration,
            "created_at": _utc_iso(event.created_at)
        })
    return result


def _serialize_project_events(project_id: int, db: Session):
    rows = (
        db.query(AgentEvent)
        .filter(AgentEvent.detail["project_id"].as_integer() == project_id)
        .order_by(AgentEvent.id.desc())
        .limit(500)
        .all()
    )
    return _serialize_event_rows(rows, project_id)


def _download_json_log(payload: dict, filename: str):
    return Response(
        content=json.dumps(payload, ensure_ascii=False, indent=2, default=str),
        media_type="application/json",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@app.get("/api/projects/{project_id}/logs.json")
def download_project_job_logs(
    project_id: int,
    db: Session = Depends(get_db),
    principal: Principal = Depends(authenticate),
):
    principal = local_principal_if_direct(principal)
    """Download all persisted Agent job inputs, outputs, traces and lifecycle events."""
    project = project_for_principal(project_id, db, principal)
    return _download_json_log(
        {
            "schema_version": "avco.project-job-logs.v1",
            "exported_at": datetime.now(timezone.utc).isoformat(),
            "project": {
                "id": project.id,
                "title": project.title,
                "request": project.request,
                "status": project.status,
                "created_at": _utc_iso(project.created_at),
            },
            "tasks": _serialize_project_tasks(project_id, db),
            "events": _serialize_project_events(project_id, db),
        },
        f"avco-project-{project_id}-job-logs.json",
    )


@app.get("/api/projects/{project_id}/tasks/{task_id}/log.json")
def download_single_job_log(
    project_id: int,
    task_id: int,
    db: Session = Depends(get_db),
    principal: Principal = Depends(authenticate),
):
    principal = local_principal_if_direct(principal)
    """Download one Agent job with its exact input snapshot, result and trace."""
    project = project_for_principal(project_id, db, principal)
    task = (
        db.query(Task)
        .filter(Task.id == task_id, Task.project_id == project_id)
        .first()
    )
    if task is None:
        raise HTTPException(status_code=404, detail="Job not found in this project")

    serialized_task = next(
        (
            item for item in _serialize_project_tasks(project_id, db)
            if item.get("id") == task_id
        ),
        None,
    )
    related_events = [
        item for item in _serialize_project_events(project_id, db)
        if (item.get("detail") or {}).get("task_id") == task_id
    ]
    trace = (serialized_task or {}).get("execution_trace") or {}
    return _download_json_log(
        {
            "schema_version": "avco.job-log.v1",
            "exported_at": datetime.now(timezone.utc).isoformat(),
            "project": {
                "id": project.id,
                "title": project.title,
                "request": project.request,
                "status": project.status,
            },
            "job": serialized_task,
            "input_snapshot": trace.get("input_snapshot"),
            "research_trace": trace.get("research_trace"),
            "output": task.result,
            "events": related_events,
        },
        f"avco-project-{project_id}-task-{task_id}-log.json",
    )


@app.get("/api/operations/company")
def get_company_operations(
    db: Session = Depends(get_db),
    principal: Principal = Depends(authenticate),
):
    principal = local_principal_if_direct(principal)
    """Aggregate active project-to-Agent assignments across the whole company."""
    active_query = principal_filter(db.query(Project), Project, principal)
    if not principal.is_admin:
        active_query = active_query.filter(Project.owner_id == principal.subject)
    active_projects = (
        active_query
        .filter(Project.status == "RUNNING")
        .order_by(Project.created_at.asc())
        .all()
    )
    company_projects = []
    all_assignments = []

    for project in active_projects:
        tasks = _serialize_project_tasks(project.id, db)
        events = _serialize_project_events(project.id, db)
        project_assignments = []

        # Each RUNNING task is one live Project <-> Agent assignment.
        for task in tasks:
            if task.get("status") != "RUNNING":
                continue
            started_at = task.get("started_at")
            started_dt = (
                datetime.fromisoformat(started_at.replace("Z", "+00:00"))
                if started_at else None
            )
            project_assignments.append({
                "assignment_id": f"{project.id}:task:{task['id']}",
                "project_id": project.id,
                "project_title": project.title,
                "task_id": task["id"],
                "agent_code": task["agent_code"],
                "agent_name": task.get("agent_name", task["agent_code"]),
                "department": task["department"],
                "task_title": task["title"],
                "action": task.get("action") or task["title"],
                "stage": task.get("stage", "execution"),
                "status": "RUNNING",
                "started_at": started_at,
                "elapsed_seconds": _duration_seconds(started_dt, datetime.now(timezone.utc)),
                "location": task.get("location", ""),
            })

        # Show the complete team from the saved plan. Only the current task is
        # RUNNING; later specialists are QUEUED and must not look busy yet.
        task_by_step = {
            task.get("step_number"): task
            for task in tasks
            if task.get("step_number") is not None
        }
        planning_task = next((
            task for task in reversed(tasks)
            if task.get("stage") == "planning" and task.get("status") == "COMPLETED" and task.get("result")
        ), None)
        if planning_task:
            try:
                saved_plan = json.loads(planning_task["result"]).get("tasks", [])
            except (ValueError, TypeError, AttributeError):
                saved_plan = []
            for index, planned in enumerate(saved_plan, start=1):
                if not isinstance(planned, dict):
                    continue
                step_number = planned.get("step_number", index)
                existing = task_by_step.get(step_number)
                if existing and existing.get("status") in {"RUNNING", "COMPLETED", "FAILED", "INTERRUPTED"}:
                    continue
                agent_code = planned.get("agent_code")
                if not agent_code:
                    continue
                try:
                    agent_record = orchestrator.agents.get(agent_code)
                except (KeyError, AttributeError):
                    continue
                project_assignments.append({
                    "assignment_id": f"{project.id}:plan:{step_number}",
                    "project_id": project.id,
                    "project_title": project.title,
                    "task_id": existing["id"] if existing else None,
                    "step_number": step_number,
                    "agent_code": agent_code,
                    "agent_name": agent_record.get("name", agent_code),
                    "department": agent_record.get("department", ""),
                    "task_title": planned.get("title") or agent_code,
                    "action": planned.get("instruction") or planned.get("title") or "",
                    "stage": "execution",
                    "status": "QUEUED",
                    "started_at": None,
                    "elapsed_seconds": None,
                    "location": "Đang chờ đến lượt tại phòng ban được phân công",
                })
        # During a kickoff meeting, every participant has an active assignment
        # to that project even though no specialist execution Task is RUNNING.
        meeting_events = [
            event for event in events
            if event["event_type"] in {
                "MEETING_STARTED", "MEETING_SPEAKING",
                "MEETING_CONTRIBUTION", "MEETING_ENDED"
            }
        ]
        if meeting_events:
            latest_meeting_event = meeting_events[0]
            meeting_detail = latest_meeting_event.get("detail", {})
            meeting_id = meeting_detail.get("meeting_id")
            if meeting_id and latest_meeting_event["event_type"] != "MEETING_ENDED":
                participants = meeting_detail.get("participants", [])
                speaker_code = (
                    latest_meeting_event["agent_code"]
                    if latest_meeting_event["event_type"] == "MEETING_SPEAKING"
                    else None
                )
                for participant in participants:
                    agent_code = participant.get("agent_code")
                    if not agent_code:
                        continue
                    existing_assignment = next(
                        (row for row in project_assignments if row["agent_code"] == agent_code),
                        None,
                    )
                    if existing_assignment:
                        if existing_assignment["status"] == "QUEUED":
                            existing_assignment["status"] = "MEETING"
                            existing_assignment["stage"] = "meeting"
                            existing_assignment["task_title"] = "Họp điều phối dự án"
                            existing_assignment["action"] = (
                                "Đang trình bày trong cuộc họp" if agent_code == speaker_code
                                else "Đang tham gia họp điều phối"
                            )
                            existing_assignment["location"] = "Phòng họp AVCO"
                        continue
                    project_assignments.append({
                        "assignment_id": f"{project.id}:meeting:{meeting_id}:{agent_code}",
                        "project_id": project.id,
                        "project_title": project.title,
                        "task_id": None,
                        "agent_code": agent_code,
                        "agent_name": participant.get("name", agent_code),
                        "department": participant.get("department", ""),
                        "task_title": "Họp điều phối dự án",
                        "action": (
                            "Đang trình bày trong cuộc họp" if agent_code == speaker_code
                            else "Đang tham gia họp điều phối"
                        ),
                        "stage": "meeting",
                        "status": "MEETING",
                        "started_at": latest_meeting_event.get("created_at"),
                        "elapsed_seconds": None,
                        "location": "Phòng họp AVCO",
                    })

        department_groups = {}
        for assignment in project_assignments:
            department_code = assignment.get("department") or "unassigned"
            group = department_groups.setdefault(department_code, {
                "code": department_code,
                "assignment_count": 0,
                "agents": [],
                "assignments": [],
            })
            group["assignment_count"] += 1
            group["assignments"].append(assignment)
            if not any(agent["agent_code"] == assignment["agent_code"] for agent in group["agents"]):
                group["agents"].append({
                    "agent_code": assignment["agent_code"],
                    "agent_name": assignment["agent_name"],
                })

        company_projects.append({
            "id": project.id,
            "title": project.title,
            "status": project.status,
            "created_at": _utc_iso(project.created_at),
            "active_agent_count": len({
                row["agent_code"] for row in project_assignments
                if row["status"] in {"RUNNING", "MEETING"}
            }),
            "assigned_agent_count": len({row["agent_code"] for row in project_assignments}),
            "queued_agent_count": len({
                row["agent_code"] for row in project_assignments if row["status"] == "QUEUED"
            }),
            "active_department_count": len(department_groups),
            "assignment_count": len(project_assignments),
            "departments": list(department_groups.values()),
            "assignments": project_assignments,
        })
        all_assignments.extend(project_assignments)

    active_agent_codes = {
        row["agent_code"] for row in all_assignments
        if row["status"] in {"RUNNING", "MEETING"}
    }
    assigned_agent_codes = {row["agent_code"] for row in all_assignments}
    queued_agent_codes = {
        row["agent_code"] for row in all_assignments if row["status"] == "QUEUED"
    }
    active_department_codes = {
        row["department"] for row in all_assignments if row.get("department")
    }
    return {
        "summary": {
            "active_project_count": len(company_projects),
            "active_agent_count": len(active_agent_codes),
            "assigned_agent_count": len(assigned_agent_codes),
            "queued_agent_count": len(queued_agent_codes),
            "active_department_count": len(active_department_codes),
            "assignment_count": len(all_assignments),
            "total_agent_count": len(agents()),
        },
        "projects": company_projects,
        "assignments": all_assignments,
        "generated_at": _utc_iso(datetime.now(timezone.utc)),
    }


@app.get("/api/operations/active")
def get_active_operation(
    db: Session = Depends(get_db),
    principal: Principal = Depends(authenticate),
):
    principal = local_principal_if_direct(principal)
    """Return the current project, active owner/action, task chain and recent events."""
    active_query = principal_filter(db.query(Project), Project, principal)
    if not principal.is_admin:
        active_query = active_query.filter(Project.owner_id == principal.subject)
    project = (
        active_query
        .filter(Project.status == "RUNNING")
        .order_by(Project.id.desc())
        .first()
    )
    if project is None:
        return {
            "project": None,
            "tasks": [],
            "events": [],
            "current": None,
            "progress": {"completed": 0, "total": 0, "outputs": 0},
            "meeting": None
        }

    tasks = _serialize_project_tasks(project.id, db)
    events = _serialize_project_events(project.id, db)
    active_task = next(
        (task for task in reversed(tasks) if task["status"] == "RUNNING"),
        None
    )
    latest_event = events[0] if events else None
    current = None
    meeting = None

    if active_task:
        stage = active_task.get("stage", "execution")
        current = {
            "agent_code": active_task["agent_code"],
            "task_id": active_task["id"],
            "task_title": active_task["title"],
            "stage": stage,
            "action": active_task.get("action") or active_task["title"],
            "input_summary": active_task.get("input_summary", ""),
            "expected_output": active_task.get("expected_output", ""),
            "task_role": active_task.get("task_role"),
            "specialization_instructions": active_task.get("specialization_instructions"),
            "execution_tools": active_task.get("execution_tools", []),
            "tool_trace": active_task.get("tool_trace", []),
            "handoff_to": active_task.get("handoff_to", ""),
            "step_number": active_task.get("step_number"),
            "total_steps": active_task.get("total_steps"),
            "estimated_duration_minutes": active_task.get("estimated_duration_minutes"),
            "started_at": active_task.get("started_at"),
            "duration_seconds": _duration_seconds(
                datetime.fromisoformat(active_task["started_at"].replace("Z", "+00:00"))
                if active_task.get("started_at") else None,
                datetime.now(timezone.utc)
            ),
            "status": active_task["status"]
        }
    elif latest_event:
        detail = latest_event["detail"]
        event_type = latest_event["event_type"]
        if event_type in {"MEETING_STARTED", "MEETING_SPEAKING", "MEETING_CONTRIBUTION"}:
            action = {
                "MEETING_STARTED": "Các Agent đang tập trung tại phòng họp và chuẩn bị trao đổi.",
                "MEETING_SPEAKING": "Agent đang trình bày đầu vào, chuyên môn, rủi ro và kế hoạch bàn giao.",
                "MEETING_CONTRIBUTION": "Agent đã hoàn tất lượt phát biểu và bàn giao ý kiến cho người tiếp theo."
            }[event_type]
            meeting_started_event = next(
                (
                    event for event in reversed(events)
                    if event["event_type"] == "MEETING_STARTED"
                    and event["detail"].get("meeting_id") == detail.get("meeting_id")
                ),
                None
            )
            meeting_started_at = meeting_started_event["created_at"] if meeting_started_event else None
            meeting_elapsed = _duration_seconds(
                datetime.fromisoformat(meeting_started_at.replace("Z", "+00:00"))
                if meeting_started_at else None,
                datetime.now(timezone.utc)
            )
            current = {
                "agent_code": latest_event["agent_code"],
                "task_title": "Họp liên phòng ban",
                "stage": "meeting",
                "action": action,
                "started_at": meeting_started_at,
                "duration_seconds": meeting_elapsed,
                "status": "RUNNING"
            }
            meeting = {
                "active": True,
                "meeting_id": detail.get("meeting_id"),
                "room_id": detail.get("room_id", "main_meeting_room"),
                "participants": detail.get("participants", []),
                "agenda": detail.get("agenda", []),
                "speaker_code": (
                    latest_event["agent_code"]
                    if event_type == "MEETING_SPEAKING" else None
                ),
                "turn_number": detail.get("turn_number"),
                "started_at": meeting_started_at,
                "duration_seconds": meeting_elapsed
            }
        elif event_type == "PLAN_CREATED":
            current = {
                "agent_code": latest_event["agent_code"],
                "task_title": "Lập kế hoạch và phân công",
                "stage": "planning",
                "action": "Project Manager đã hoàn thành kế hoạch và đang chuẩn bị điều phối đội ngũ.",
                "status": "RUNNING"
            }

    progress_tasks = [
        task for task in tasks
        if task.get("stage") != "source_collection"
    ]
    completed = sum(task["status"] == "COMPLETED" for task in progress_tasks)
    outputs = sum(
        task["status"] == "COMPLETED" and bool(task.get("result"))
        for task in progress_tasks
    )
    planned_steps = 0
    planning_task = next(
        (task for task in tasks if task.get("stage") == "planning" and task.get("result")),
        None
    )
    if planning_task:
        try:
            planned_steps = len(json.loads(planning_task["result"]).get("tasks", []))
        except (ValueError, TypeError, AttributeError):
            planned_steps = 0
    planned_total = planned_steps + 2 if planned_steps else max(len(tasks), 1)
    if current and current.get("agent_code") and active_task:
        current["agent_name"] = active_task.get("agent_name", current["agent_code"])
    elif current and current.get("agent_code") and latest_event:
        participants = latest_event["detail"].get("participants", [])
        current["agent_name"] = next(
            (person.get("name") for person in participants if person.get("agent_code") == current["agent_code"]),
            current["agent_code"]
        )
    return {
        "project": {
            "id": project.id,
            "title": project.title,
            "request": project.request,
            "status": project.status,
            "created_at": _utc_iso(project.created_at),
            "started_at": _utc_iso(project.created_at),
            "elapsed_seconds": _duration_seconds(project.created_at, datetime.now(timezone.utc))
        },
        "tasks": tasks,
        "events": events[:250],
        "current": current,
        "meeting": meeting,
        "progress": {
            "completed": completed,
            "total": planned_total,
            "outputs": outputs
        }
    }


@app.get("/api/projects/{project_id}/execution")
def get_project_execution(
    project_id: int,
    db: Session = Depends(get_db),
    principal: Principal = Depends(authenticate),
):
    principal = local_principal_if_direct(principal)
    project = project_for_principal(project_id, db, principal)
    tasks = _serialize_project_tasks(project_id, db)
    events = _serialize_project_events(project_id, db)
    latest_resume_event_id = max(
        (int(event["id"]) for event in events if event["event_type"] == "PROJECT_RESUME_STARTED"),
        default=0,
    )
    progress_tasks = [
        task for task in tasks
        if task.get("stage") != "source_collection"
    ]
    completed = sum(task["status"] == "COMPLETED" for task in progress_tasks)
    outputs = sum(
        task["status"] == "COMPLETED" and bool(task.get("result"))
        for task in progress_tasks
    )
    planning_task = next(
        (task for task in tasks if task.get("stage") == "planning" and task.get("result")),
        None
    )
    try:
        planned_steps = len(json.loads(planning_task["result"]).get("tasks", [])) if planning_task else 0
    except (ValueError, TypeError, AttributeError):
        planned_steps = 0
    planned_total = planned_steps + 2 if planned_steps else max(len(tasks), 1)
    running = next(
        (task for task in reversed(tasks) if task["status"] == "RUNNING"),
        None
    )
    current = None
    if running:
        current = {
            key: running.get(key) for key in (
                "id", "agent_code", "agent_name", "department", "title", "stage", "action",
                "input_summary", "expected_output", "task_role",
                "specialization_instructions", "execution_tools", "tool_trace",
                "handoff_to",
                "step_number", "total_steps", "estimated_duration_minutes",
                "started_at", "duration_seconds", "status"
            )
        }

    meeting_events = [
        event for event in events
        if event["event_type"] in {
            "MEETING_STARTED", "MEETING_SPEAKING",
            "MEETING_CONTRIBUTION", "MEETING_ENDED"
        }
    ]
    latest_meeting_event = meeting_events[0] if meeting_events else None
    meeting = None
    if latest_meeting_event:
        detail = latest_meeting_event["detail"]
        meeting = {
            "active": latest_meeting_event["event_type"] != "MEETING_ENDED" and project.status == "RUNNING",
            "meeting_id": detail.get("meeting_id"),
            "room_id": detail.get("room_id", "main_meeting_room"),
            "participants": detail.get("participants", []),
            "agenda": detail.get("agenda", []),
            "speaker_code": (
                latest_meeting_event["agent_code"]
                if latest_meeting_event["event_type"] == "MEETING_SPEAKING"
                else None
            ),
            "turn_number": detail.get("turn_number"),
            "status": detail.get("status"),
            "minutes": detail.get("minutes"),
            "contributions": detail.get("contributions", [])
        }

    result_event = next(
        (
            event for event in events
            if event["event_type"] in {"PROJECT_COMPLETED", "PROJECT_REVIEW_REQUIRED"}
            and int(event["id"]) > latest_resume_event_id
        ),
        None
    )
    quality_gate = result_event["detail"].get("quality_gate") if result_event else None
    synthesis_task = next(
        (
            task for task in reversed(tasks)
            if task.get("stage") == "synthesis" and task.get("status") == "COMPLETED"
        ),
        None
    )
    final_output = (
        {
            "task_id": synthesis_task["id"],
            "title": synthesis_task["title"],
            "agent_code": synthesis_task["agent_code"],
            "result": synthesis_task["result"]
        }
        if synthesis_task else None
    )
    failure_event = next(
        (
            event for event in events
            if event["event_type"] == "PROJECT_FAILED"
            and int(event["id"]) > latest_resume_event_id
        ),
        None
    )
    failure = failure_event["detail"] if failure_event else None
    video_filename = None
    for task in tasks:
        if task.get("department") != "production":
            continue
        match = re.search(
            r"(?m)^VIDEO_RENDER_FILE:\s*([A-Za-z0-9_.-]+)\s*$",
            str(task.get("result") or "")
        )
        if match:
            video_filename = match.group(1)
            break
    video_available = False
    if video_filename:
        videos_root = Path(settings.video_artifacts_dir).expanduser().resolve()
        video_path = (videos_root / video_filename).resolve()
        video_available = video_path.parent == videos_root and video_path.is_file()
    terminal_event = next(
        (
            event for event in events
            if event["event_type"] in {
                "PROJECT_COMPLETED", "PROJECT_REVIEW_REQUIRED", "PROJECT_FAILED"
            }
            and int(event["id"]) > latest_resume_event_id
        ),
        None
    )
    completed_at = (
        datetime.fromisoformat(terminal_event["created_at"].replace("Z", "+00:00"))
        if terminal_event else None
    )
    project_duration = _duration_seconds(
        project.created_at,
        completed_at or datetime.now(timezone.utc)
    )
    meeting_started_event = next(
        (event for event in reversed(meeting_events) if event["event_type"] == "MEETING_STARTED"),
        None
    )
    meeting_ended_event = next(
        (event for event in meeting_events if event["event_type"] == "MEETING_ENDED"),
        None
    )
    meeting_started_at = meeting_started_event["created_at"] if meeting_started_event else None
    meeting_ended_at = meeting_ended_event["created_at"] if meeting_ended_event else None
    meeting_duration = (
        meeting_ended_event.get("duration_seconds")
        if meeting_ended_event
        else _duration_seconds(
            datetime.fromisoformat(meeting_started_at.replace("Z", "+00:00"))
            if meeting_started_at else None,
            datetime.now(timezone.utc)
        )
    )
    if meeting is not None:
        meeting.update({
            "started_at": meeting_started_at,
            "ended_at": meeting_ended_at,
            "duration_seconds": meeting_duration
        })

    return {
        "project": {
            "id": project.id,
            "title": project.title,
            "request": project.request,
            "status": project.status,
            "created_at": _utc_iso(project.created_at),
            "started_at": _utc_iso(project.created_at),
            "ended_at": _utc_iso(completed_at),
            "duration_seconds": project_duration
        },
        "timeline": {
            "started_at": _utc_iso(project.created_at),
            "ended_at": _utc_iso(completed_at),
            "duration_seconds": project_duration,
            "time_basis": "actual_persisted_events"
        },
        "tasks": tasks,
        "events": events[:500],
        "current": current,
        "meeting": meeting,
        "quality_gate": quality_gate,
        "final_output": final_output,
        "failure": failure,
        "video_available": video_available,
        "video_url": f"/api/projects/{project.id}/video" if video_available else None,
        "report_url": f"/api/projects/{project.id}/report.md",
        "workspace_url": f"/api/projects/{project.id}/workspace",
        "workspace_archive_url": f"/api/projects/{project.id}/workspace/archive",
        "progress": {
            "completed": completed,
            "total": planned_total,
            "outputs": outputs
        }
    }


@app.get("/api/projects/{project_id}/report.md")
def download_project_report(
    project_id: int,
    db: Session = Depends(get_db),
    principal: Principal = Depends(authenticate),
):
    principal = local_principal_if_direct(principal)
    """Download one Markdown report containing all persisted Agent deliverables."""
    project = project_for_principal(project_id, db, principal)

    tasks = _serialize_project_tasks(project_id, db)
    events = _serialize_project_events(project_id, db)
    latest_resume_event_id = max(
        (int(event["id"]) for event in events if event["event_type"] == "PROJECT_RESUME_STARTED"),
        default=0,
    )
    terminal_event = next(
        (
            event for event in events
            if event["event_type"] in {
                "PROJECT_COMPLETED", "PROJECT_REVIEW_REQUIRED", "PROJECT_FAILED"
            }
            and int(event["id"]) > latest_resume_event_id
        ),
        None
    )
    project_ended_at = (
        datetime.fromisoformat(terminal_event["created_at"].replace("Z", "+00:00"))
        if terminal_event else None
    )
    project_duration = _duration_seconds(
        project.created_at,
        project_ended_at or datetime.now(timezone.utc)
    )
    lines = [
        f"# AVCO — Project #{project.id}",
        "",
        f"**Tên dự án:** {project.title}",
        f"**Trạng thái:** {project.status}",
        f"**Ngày tạo / bắt đầu (giờ Việt Nam):** {_local_vn_time(project.created_at)}",
        f"**Kết thúc:** {_local_vn_time(project_ended_at) if project_ended_at else 'Đang thực hiện'}",
        f"**Thời lượng thực tế:** {_format_duration(project_duration)}",
        "",
        "## Yêu cầu ban đầu",
        "",
        project.request,
        "",
        "## Chuỗi công việc và bàn giao",
        ""
    ]
    for index, task in enumerate(tasks, start=1):
        handoff = task.get("handoff_to") or "Project Manager"
        if isinstance(handoff, dict):
            handoff = handoff.get("agent_name") or handoff.get("agent_code") or "Project Manager"
        lines.extend([
            f"### {index}. {task['title']}",
            "",
            f"- Agent: {task.get('agent_name') or task['agent_code']} ({task['agent_code']})",
            f"- Phòng ban: {task['department']}",
            f"- Trạng thái: {task['status']}",
            f"- Giai đoạn: {task.get('stage', 'execution')}",
            f"- Vị trí: {task.get('location') or 'Văn phòng AVCO'}",
            f"- Bắt đầu: {_local_vn_time(task.get('started_at'))}",
            f"- Kết thúc: {_local_vn_time(task.get('ended_at')) if task.get('ended_at') else 'Chưa hoàn thành'}",
            f"- Thời lượng thực tế: {_format_duration(task.get('duration_seconds'))}",
            f"- Ước tính của PM: {str(task.get('estimated_duration_minutes')) + ' phút (ước tính)' if task.get('estimated_duration_minutes') else 'Chưa có ước tính'}",
            f"- Đầu vào: {task.get('input_summary') or 'Theo yêu cầu ban đầu'}",
            f"- Đầu ra dự kiến: {task.get('expected_output') or 'Theo mô tả nhiệm vụ'}",
            f"- Vai trò chuyên môn của task: {task.get('task_role') or 'Vai trò Agent gốc'}",
            f"- Công cụ được phân công: {', '.join(task.get('execution_tools') or []) or 'Không cần công cụ workspace'}",
            f"- Bàn giao cho: {handoff}",
            "",
            "#### Hướng thực hiện",
            "",
            task.get("action") or task.get("description") or "",
            ""
        ])
        if task.get("result"):
            lines.extend(["#### Kết quả", "", str(task["result"]), ""])
        lines.extend(["---", ""])

    meeting_end = next(
        (event for event in events if event["event_type"] == "MEETING_ENDED"),
        None
    )
    if meeting_end:
        detail = meeting_end["detail"]
        meeting_start = next(
            (
                event for event in reversed(events)
                if event["event_type"] == "MEETING_STARTED"
                and event["detail"].get("meeting_id") == detail.get("meeting_id")
            ),
            None
        )
        lines.extend([
            "## Thời gian cuộc họp",
            "",
            f"- Bắt đầu: {_local_vn_time(meeting_start.get('created_at')) if meeting_start else 'Chưa có dữ liệu'}",
            f"- Kết thúc: {_local_vn_time(meeting_end.get('created_at'))}",
            f"- Thời lượng thực tế: {_format_duration(meeting_end.get('duration_seconds'))}",
            ""
        ])
        if detail.get("minutes"):
            lines.extend(["## Biên bản cuộc họp", "", str(detail["minutes"]), ""])

    project_result_event = next(
        (
            event for event in events
            if event["event_type"] in {"PROJECT_COMPLETED", "PROJECT_REVIEW_REQUIRED"}
            and int(event["id"]) > latest_resume_event_id
        ),
        None
    )
    if project_result_event:
        quality_gate = project_result_event["detail"].get("quality_gate", {})
        lines.extend([
            "## Quality Gate",
            "",
            f"- Trạng thái: {quality_gate.get('status', 'UNKNOWN')}",
            f"- Được duyệt: {quality_gate.get('approved', False)}",
            ""
        ])
        for issue in quality_gate.get("blocking_issues", []):
            lines.append(f"- Vấn đề cần xử lý: {issue}")
        lines.append("")

    failure_event = next(
        (
            event for event in events
            if event["event_type"] == "PROJECT_FAILED"
            and int(event["id"]) > latest_resume_event_id
        ),
        None
    )
    if failure_event:
        detail = failure_event["detail"]
        lines.extend([
            "## Trạng thái lỗi",
            "",
            f"- Loại lỗi: {detail.get('exception_type', 'Error')}",
            f"- Nguyên nhân: {detail.get('reason', 'Không có thông tin lỗi')}",
            f"- Số task đã hoàn thành trước khi dừng: {detail.get('completed_task_count', 0)}",
            ""
        ])

    content = "\n".join(lines)
    return Response(
        content=content,
        media_type="text/markdown; charset=utf-8",
        headers={
            "Content-Disposition": f'attachment; filename="AVCO_Project_{project.id}_Report.md"',
            "Cache-Control": "no-store"
        }
    )


@app.get("/api/projects/{project_id}/report.xlsx")
def download_project_excel_report(
    project_id: int,
    db: Session = Depends(get_db),
    principal: Principal = Depends(authenticate),
):
    principal = local_principal_if_direct(principal)
    """Export one auditable project workbook for business and data review."""
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill

    project = project_for_principal(project_id, db, principal)
    tasks = _serialize_project_tasks(project_id, db)
    events = _serialize_project_events(project_id, db)
    execution = get_project_execution(project_id, db)

    workbook = Workbook()
    summary = workbook.active
    summary.title = "Project"
    summary.append(["Field", "Value"])
    summary.append(["Project ID", project.id])
    summary.append(["Title", project.title])
    summary.append(["Status", project.status])
    summary.append(["Request", project.request])
    quality_gate = execution.get("quality_gate") or {}
    summary.append(["Quality approved", quality_gate.get("approved", False)])
    summary.append(["Quality status", quality_gate.get("status", "UNKNOWN")])
    summary.append(["Completed tasks", execution.get("progress", {}).get("completed", 0)])
    summary.append(["Total tasks", execution.get("progress", {}).get("total", 0)])

    task_sheet = workbook.create_sheet("Tasks")
    task_headers = [
        "ID", "Step", "Stage", "Agent", "Department", "Title", "Status",
        "Skill", "Started", "Ended", "Duration seconds", "Result",
    ]
    task_sheet.append(task_headers)
    for task in tasks:
        task_sheet.append([
            task.get("id"),
            task.get("step_number"),
            task.get("stage"),
            task.get("agent_name") or task.get("agent_code"),
            task.get("department"),
            task.get("title"),
            task.get("status"),
            task.get("skill"),
            task.get("started_at"),
            task.get("ended_at"),
            task.get("duration_seconds"),
            task.get("result"),
        ])

    event_sheet = workbook.create_sheet("Events")
    event_sheet.append(["ID", "Created", "Type", "Agent", "Action", "Location", "Detail"])
    for event in events:
        event_sheet.append([
            event.get("id"),
            event.get("created_at"),
            event.get("event_type"),
            event.get("agent_name") or event.get("agent_code"),
            event.get("action"),
            event.get("location"),
            json.dumps(event.get("detail", {}), ensure_ascii=False),
        ])

    quality_sheet = workbook.create_sheet("Quality Gate")
    quality_sheet.append(["Approved", "Status", "Blocking issue"])
    quality = execution.get("quality_gate") or {}
    issues = quality.get("blocking_issues") or []
    quality_sheet.append([
        quality.get("approved", False),
        quality.get("status", "UNKNOWN"),
        issues[0] if issues else "",
    ])
    for issue in issues[1:]:
        quality_sheet.append(["", "", issue])

    for sheet in workbook.worksheets:
        for cell in sheet[1]:
            cell.font = Font(bold=True, color="FFFFFF")
            cell.fill = PatternFill("solid", fgColor="1F4E78")
        sheet.freeze_panes = "A2"
        for column_cells in sheet.columns:
            letter = column_cells[0].column_letter
            width = max(
                len(str(cell.value or "")) for cell in column_cells[:200]
            )
            sheet.column_dimensions[letter].width = min(max(width + 2, 12), 60)

    output = BytesIO()
    workbook.save(output)
    return Response(
        content=output.getvalue(),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={
            "Content-Disposition": (
                f'attachment; filename="AVCO_Project_{project.id}_Report.xlsx"'
            ),
            "Cache-Control": "no-store",
        },
    )


@app.get("/api/projects/{project_id}/report.pdf")
def download_project_pdf_report(
    project_id: int,
    db: Session = Depends(get_db),
    principal: Principal = Depends(authenticate),
):
    principal = local_principal_if_direct(principal)
    """Export a concise PDF executive report from persisted project records."""
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.lib.units import mm
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer

    project = project_for_principal(project_id, db, principal)
    execution = get_project_execution(project_id, db)
    tasks = execution.get("tasks", [])
    quality = execution.get("quality_gate") or {}

    output = BytesIO()
    document = SimpleDocTemplate(
        output,
        pagesize=A4,
        leftMargin=18 * mm,
        rightMargin=18 * mm,
        topMargin=16 * mm,
        bottomMargin=16 * mm,
    )
    styles = getSampleStyleSheet()
    story = [
        Paragraph(f"AVCO Project #{project.id}", styles["Title"]),
        Spacer(1, 4 * mm),
        Paragraph(project.title, styles["Heading2"]),
        Paragraph(f"<b>Status:</b> {project.status}", styles["BodyText"]),
        Paragraph("<b>Request</b>", styles["Heading3"]),
        Paragraph(
            str(project.request)
            .replace("&", "&amp;")
            .replace("<", "&lt;")
            .replace(">", "&gt;")
            .replace("\n", "<br/>"),
            styles["BodyText"],
        ),
        Paragraph("<b>Quality Gate</b>", styles["Heading3"]),
        Paragraph(
            f"Status: {quality.get('status', 'UNKNOWN')} — "
            f"Approved: {quality.get('approved', False)}",
            styles["BodyText"],
        ),
    ]
    for issue in quality.get("blocking_issues") or []:
        story.append(Paragraph(f"• {str(issue)}", styles["BodyText"]))
    story.append(Paragraph("<b>Task deliverables</b>", styles["Heading3"]))
    for task in tasks:
        story.append(Paragraph(
            (
                f"{task.get('id')}. {task.get('title')} — "
                f"{task.get('status')}"
            ),
            styles["Heading4"],
        ))
        result = str(task.get("result") or "").strip()
        if result:
            story.append(Paragraph(
                result[-4000:]
                .replace("&", "&amp;")
                .replace("<", "&lt;")
                .replace(">", "&gt;")
                .replace("\n", "<br/>"),
                styles["BodyText"],
            ))
        story.append(Spacer(1, 2 * mm))
    document.build(story)
    return Response(
        content=output.getvalue(),
        media_type="application/pdf",
        headers={
            "Content-Disposition": (
                f'attachment; filename="AVCO_Project_{project.id}_Report.pdf"'
            ),
            "Cache-Control": "no-store",
        },
    )


@app.get("/api/projects/{project_id}/video")
def download_project_video(
    project_id: int,
    db: Session = Depends(get_db),
    principal: Principal = Depends(authenticate),
):
    principal = local_principal_if_direct(principal)
    """Stream the MP4 created by the Production Agent for this project."""
    project = project_for_principal(project_id, db, principal)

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


@app.get("/api/projects/{project_id}/workspace")
def get_project_workspace(
    project_id: int,
    db: Session = Depends(get_db),
    principal: Principal = Depends(authenticate),
):
    principal = local_principal_if_direct(principal)
    """List deliverable files available in this project's isolated workspace."""
    project = project_for_principal(project_id, db, principal)

    workspace = WorkspaceService()
    try:
        return workspace.list_files(project_id, directory=".")
    except WorkspaceError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/api/projects/{project_id}/workspace/file")
def download_workspace_file(
    project_id: int,
    path: str,
    db: Session = Depends(get_db),
    principal: Principal = Depends(authenticate),
):
    principal = local_principal_if_direct(principal)
    """Download one file from the project's isolated workspace."""
    project = project_for_principal(project_id, db, principal)

    workspace = WorkspaceService()
    try:
        file_path = workspace.resolve_download_file(project_id, path)
    except WorkspaceError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc

    return FileResponse(
        path=file_path,
        filename=file_path.name,
        media_type="application/octet-stream",
        headers={"Cache-Control": "no-store"},
    )


@app.get("/api/projects/{project_id}/workspace/archive")
def download_workspace_archive(
    project_id: int,
    db: Session = Depends(get_db),
    principal: Principal = Depends(authenticate),
):
    principal = local_principal_if_direct(principal)
    """Download all deliverable files from one project workspace as a ZIP."""
    project = project_for_principal(project_id, db, principal)

    workspace = WorkspaceService()
    try:
        archive = workspace.create_project_archive(project_id)
    except WorkspaceError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except OSError as exc:
        logger.exception("Workspace archive creation failed for project_id=%s", project_id)
        raise HTTPException(status_code=500, detail="Could not create project workspace archive") from exc

    archive_path = archive["path"]
    return FileResponse(
        path=archive_path,
        media_type="application/zip",
        filename=archive["filename"],
        headers={
            "Cache-Control": "no-store",
            "X-AVCO-Workspace-Files": str(archive["files"]),
        },
        background=BackgroundTask(archive_path.unlink, missing_ok=True),
    )


@app.get("/api/projects/{project_id}/tasks")
def get_project_tasks(
    project_id: int,
    db: Session = Depends(get_db),
    principal: Principal = Depends(authenticate),
):
    principal = local_principal_if_direct(principal)
    project_for_principal(project_id, db, principal)
    return _serialize_project_tasks(project_id, db)
