from pydantic import BaseModel, Field

class TaskRequest(BaseModel):
    request: str = Field(min_length=5, max_length=10000)
    title: str | None = None
    provider: str = "auto"
    project_id: int | None = None
    resume: bool = False
    workflow_job_id: str | None = None
    input_ids: list[str] = Field(default_factory=list, max_length=20)
    language: str = Field(default="vi", pattern="^(vi|en|zh-CN|ja)$")

class TaskResponse(BaseModel):
    project_id: int
    status: str
    assigned_agent: str
    department: str
    result: str
    provider: str


class ResearchRequest(BaseModel):
    query: str = Field(min_length=3, max_length=500)
    max_results: int = Field(default=6, ge=1, le=10)
    kind: str = Field(default="text", pattern="^(text|news)$")
    timelimit: str | None = Field(default=None, pattern="^(d|w|m|y)$")


class JobSubmissionResponse(BaseModel):
    job_id: str
    status: str
    created_at: str


class MockPaymentRequest(BaseModel):
    idempotency_key: str = Field(min_length=3, max_length=100)
    amount_minor: int = Field(gt=0, le=1_000_000_000)
    currency: str = Field(default="VND", min_length=3, max_length=10)
    description: str = Field(min_length=1, max_length=500)
    outcome: str = Field(default="SUCCEEDED", pattern="^(SUCCEEDED|FAILED|CANCELLED)$")


class LocalSecretRequest(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    value: str = Field(min_length=1, max_length=10_000)


class MockEmailRequest(BaseModel):
    recipient: str = Field(min_length=3, max_length=255)
    subject: str = Field(min_length=1, max_length=500)
    body: str = Field(min_length=1, max_length=20_000)


class ToolchainPreflightRequest(BaseModel):
    request: str = Field(min_length=3, max_length=10_000)


class ToolchainConsentRequest(BaseModel):
    consent_token: str = Field(min_length=16, max_length=100)
    approved: bool
    remember: bool = False
