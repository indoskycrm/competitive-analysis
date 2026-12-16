"""Request and response schemas. Analysis create rejects unknown fields such as customer_id."""

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field


class CustomerCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=2, max_length=200)


class CustomerCreated(BaseModel):
    id: str
    name: str
    api_key: str


class CustomerOut(BaseModel):
    id: str
    name: str


class SmtpConnect(BaseModel):
    model_config = ConfigDict(extra="forbid")
    sender_email: EmailStr
    smtp_host: str = Field(min_length=1, max_length=255)
    smtp_port: int = Field(default=587, ge=1, le=65535)
    username: str = Field(min_length=1, max_length=320)
    password: str = Field(min_length=1, max_length=500)
    use_tls: bool = True
    verify_connection: bool = True


class EmailConnectionOut(BaseModel):
    connected: bool
    provider: str | None = None
    sender_email: str | None = None
    smtp_host: str | None = None
    smtp_port: int | None = None
    smtp_username: str | None = None
    use_tls: bool | None = None
    status: str | None = None


class GmailStartOut(BaseModel):
    authorization_url: str


class CompetitorIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=2, max_length=200)
    website: str = Field(min_length=8, max_length=500)


class AnalysisCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    company_name: str = Field(min_length=2, max_length=200)
    company_website: str = Field(min_length=8, max_length=500)
    company_description: str | None = Field(default=None, max_length=2000)
    competitors: list[CompetitorIn] = Field(min_length=2, max_length=2)
    priorities: list[str] = Field(default_factory=list, max_length=8)
    recipient_email: EmailStr
    auto_deliver: bool = False


class DeliverRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    recipient_email: EmailStr | None = None


class EvidencePageIn(BaseModel):
    role: Literal["company", "competitor_1", "competitor_2"]
    name: str = ""
    requested_url: str = ""
    final_url: str = ""
    http_status: int = 0
    title: str = ""
    text: str = ""
    error: str | None = None


class EvidenceCallback(BaseModel):
    model_config = ConfigDict(extra="ignore")
    analysis_id: str
    status: Literal["completed", "failed"] = "completed"
    error: str | None = None
    pages: list[EvidencePageIn] = Field(default_factory=list)
    limitations: list[str] = Field(default_factory=list)


class AnalysisOut(BaseModel):
    id: str
    status: str
    error_message: str | None
    email_status: str
    email_error: str | None
    email_sent_at: datetime | None
    company_name: str
    company_website: str
    company_description: str | None
    competitors: list[dict[str, str]]
    priorities: list[str]
    recipient_email: str
    auto_deliver: bool
    report: dict[str, Any] | None
    report_markdown: str | None
    evidence: list[dict[str, Any]]
    created_at: datetime
    updated_at: datetime
    completed_at: datetime | None
