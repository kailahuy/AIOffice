from pydantic import BaseModel, Field

class TaskRequest(BaseModel):
    request: str = Field(min_length=5, max_length=10000)
    title: str | None = None
    provider: str = "auto"

class TaskResponse(BaseModel):
    project_id: int
    status: str
    assigned_agent: str
    department: str
    result: str
    provider: str
