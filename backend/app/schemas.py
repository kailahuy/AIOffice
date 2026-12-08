from pydantic import BaseModel, Field

class TaskRequest(BaseModel):
    request: str = Field(min_length=5, max_length=10000)
    title: str | None = None
    provider: str = "auto"
    project_id: int | None = None
    resume: bool = False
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
