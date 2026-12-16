"""Validated HTTP request contracts, shared with the background job service."""

from typing import Literal

from pydantic import BaseModel, Field, model_validator


class SyncRequest(BaseModel):
    dry_run: bool = False
    recheck: bool = False
    since: str = Field(default="365", description="Days, duration (3m, 2y) or a date")
    before: str | None = Field(default=None, description="Optional upper date bound")
    limit: int = Field(default=0, ge=0)
    query: str | None = None
    track_sent: bool | None = Field(
        default=None, description="Also record applications the user sent themselves"
    )


class ApplicationUpdate(BaseModel):
    company: str | None = Field(default=None, max_length=200)
    role: str | None = Field(default=None, max_length=300)
    notes: str | None = Field(default=None, max_length=20000)
    follow_up_on: str | None = None
    status_override: str | None = None
    category: str | None = None
    assessment_outcome: Literal["done", "skipped"] | None = None
    # web links only: they are shown as links, so no javascript: or data:
    job_url: str | None = Field(default=None, max_length=2000, pattern=r"^(https?://\S+)?$")
    cv_url: str | None = Field(default=None, max_length=2000, pattern=r"^(https?://\S+)?$")


class EventUpdate(BaseModel):
    """Set exactly one: ``completed`` or ``declined`` (False clears that mark),
    or ``kind`` to correct what the email was classified as."""

    completed: bool | None = None
    declined: bool | None = None
    kind: (
        Literal["viewed", "incomplete", "outreach", "applied", "assessment", "interview", "rejected", "offer"] | None
    ) = None

    @model_validator(mode="after")
    def _exactly_one(self):
        if sum(v is not None for v in (self.completed, self.declined, self.kind)) != 1:
            raise ValueError("Send one of completed, declined or kind")
        return self


class NewStep(BaseModel):
    kind: Literal["assessment", "interview", "offer", "rejected"] = "rejected"
    on: str | None = None
    note: str | None = Field(default=None, max_length=2000)


class ReviewAnswer(BaseModel):
    """``target_id`` places a ``match`` question's email; without it, a ``split``."""

    target_id: int | None = None


class EmailLookup(BaseModel):
    query: str = Field(min_length=1, max_length=2000)


class PickedEmail(BaseModel):
    id: str = Field(pattern=r"^[A-Za-z0-9_-]{1,128}$")
    kind: Literal[
        "applied", "assessment", "interview", "offer", "rejected", "outreach"
    ]


class AddEmails(BaseModel):
    """``application_id`` to file into; without it, ``company`` names a new one."""

    emails: list[PickedEmail] = Field(min_length=1, max_length=30)
    application_id: int | None = None
    company: str | None = Field(default=None, max_length=200)
    role: str | None = Field(default=None, max_length=300)


class ReviewModel(BaseModel):
    provider: str = Field(min_length=1, max_length=80)
    model: str = Field(min_length=1, max_length=200)


class ProviderConnection(BaseModel):
    api_key: str | None = Field(default=None, max_length=4096)
    base_url: str | None = Field(default=None, max_length=2048)


class SettingsUpdate(BaseModel):
    """Partial update. Fields left out are unchanged.

    ``api_key`` is special: absent means "leave the stored key alone", an empty
    string means "forget it". The key is never sent back to the browser.
    """

    llm_provider: str | None = None
    llm_model: str | None = None
    llm_base_url: str | None = None
    llm_mode: str | None = None
    sync_since: str | None = None
    track_sent: bool | None = None
    api_key: str | None = None
    connections: dict[str, ProviderConnection] | None = None
    review_models: list[ReviewModel] | None = Field(default=None, max_length=5)
    review_strategy: str | None = None
    review_rounds: int | None = Field(default=None, ge=1, le=3)
    ghost_after_days: int | None = Field(default=None, ge=0, le=365)
    goals: list["Goal"] | None = Field(default=None, max_length=6)


class Goal(BaseModel):
    metric: Literal["applications", "replies", "assessments", "interviews", "offers"]
    period: Literal["week", "month"]
    target: int = Field(ge=1, le=1000)


class NewApplication(BaseModel):
    company: str = Field(min_length=1, max_length=200)
    role: str | None = Field(default=None, max_length=300)
    category: str = "employment"
    applied_on: str | None = None
    notes: str | None = Field(default=None, max_length=20000)


SettingsUpdate.model_rebuild()
