from datetime import datetime
from uuid import UUID

from pydantic import BaseModel
from sqlmodel import Field

from ddsqlmodel.models.base import BaseSQLModel
from ddsqlmodel.models.mixins.dates import CreatedDateMixin, DatesMixin
from ddsqlmodel.models.types.datetime import DATETIME_TZ
from ddsqlmodel.models.types.json import JSONB


class Campaign(BaseModel):
    campaign_id: UUID
    project_id: UUID
    name: str
    state: str | None = None
    budget: int = 0
    created_at: datetime | None = None
    updated_at: datetime | None = None


class CampaignModel(BaseSQLModel[Campaign], DatesMixin, table=True):
    campaign_id: UUID = Field(primary_key=True)
    project_id: UUID = Field(index=True)
    name: str = Field(unique=True)
    state: str | None = None
    budget: int = 0


class Event(BaseModel):
    event_id: int
    campaign_id: UUID
    kind: str
    email: str | None = None
    sent_at: datetime | None = None
    payload: dict | None = None


class EventModel(BaseSQLModel[Event], CreatedDateMixin, table=True):
    event_id: int = Field(primary_key=True)
    campaign_id: UUID = Field(foreign_key='campaign_model.campaign_id')
    kind: str
    email: str | None = None
    sent_at: datetime | None = Field(default=None, sa_type=DATETIME_TZ)  # type: ignore[arg-type]


class Membership(BaseModel):
    project_id: UUID
    account_id: UUID


class MembershipModel(BaseSQLModel[Membership], table=True):
    project_id: UUID = Field(primary_key=True)
    account_id: UUID = Field(primary_key=True)


class Document(BaseModel):
    document_id: int
    body: dict | None = None


class DocumentModel(BaseSQLModel[Document], table=True):
    document_id: int = Field(primary_key=True)
    body: dict | None = Field(default=None, sa_type=JSONB, nullable=True)  # type: ignore[arg-type]
