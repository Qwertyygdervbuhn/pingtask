from pydantic import BaseModel, Field


class AuthRequest(BaseModel):
    username: str = Field(..., min_length=2, max_length=40, pattern="^[a-zA-Z0-9_-]+$")
    password: str = Field(..., min_length=4, max_length=64)


class TaskCreate(BaseModel):
    title: str = Field(..., min_length=1, max_length=200)
    deadline: str = Field(..., min_length=5, max_length=40)
    priority: str = Field(default="normal", pattern="^(low|normal|high)$")


class TaskUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=200)
    deadline: str | None = Field(default=None, min_length=5, max_length=40)
    priority: str | None = Field(default=None, pattern="^(low|normal|high)$")


class TaskOut(BaseModel):
    id: int
    username: str
    title: str
    priority: str
    deadline: str
    completed: bool
    pre_notified: bool
    notified: bool
    created_at: str


class StatusOut(BaseModel):
    username: str
    telegram_linked: bool
    telegram_id: int | None
    deep_link: str