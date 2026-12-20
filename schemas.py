from pydantic import BaseModel, Field


class AuthRequest(BaseModel):
    username: str = Field(..., min_length=2, max_length=40, pattern="^[a-zA-Z0-9_-]+$")
    password: str = Field(..., min_length=4, max_length=64)


class QuietHoursUpdate(BaseModel):
    quiet_enabled: bool = True
    quiet_start: str = Field(default="", max_length=5)
    quiet_end: str = Field(default="", max_length=5)
    digest_time: str = Field(default="09:00", max_length=5)


class TaskCreate(BaseModel):
    title: str = Field(..., min_length=1, max_length=200)
    deadline: str = Field(..., min_length=5, max_length=40)
    priority: str = Field(default="normal", pattern="^(low|normal|high)$")
    repeat_rule: str = Field(default="none", pattern="^(none|daily|weekly)$")


class TaskUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=200)
    deadline: str | None = Field(default=None, min_length=5, max_length=40)
    priority: str | None = Field(default=None, pattern="^(low|normal|high)$")
    repeat_rule: str | None = Field(default=None, pattern="^(none|daily|weekly)$")


class TaskOut(BaseModel):
    id: int
    username: str
    title: str
    priority: str
    deadline: str
    repeat_rule: str
    completed: bool
    pre_notified: bool
    notified: bool
    created_at: str


class StatusOut(BaseModel):
    username: str
    telegram_linked: bool
    telegram_id: int | None
    deep_link: str
    quiet_enabled: bool = True
    quiet_start: str = ""
    quiet_end: str = ""
    digest_time: str = "09:00"
    session_token: str | None = None
