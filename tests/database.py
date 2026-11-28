import re
from typing import Any

from sqlalchemy import event
from sqlalchemy.dialects.postgresql import psycopg2
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine
from sqlmodel.ext.asyncio.session import AsyncSession

from tests.tables import CampaignModel, EventModel, MembershipModel

TABLES = [CampaignModel.__table__, EventModel.__table__, MembershipModel.__table__]  # type: ignore[attr-defined]


class RecordingSession(AsyncSession):
    """The session of the tests: runs every statement and keeps it, to read it back as PostgreSQL."""

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.statements: list[Any] = []

    async def exec(self, statement: Any, **kwargs: Any) -> Any:  # type: ignore[override]
        self.statements.append(statement)
        return await super().exec(statement, **kwargs)

    @property
    def last_sql(self) -> str:
        return as_postgres(self.statements[-1])


def as_postgres(statement: Any) -> str:
    # One line, without the casts SQLAlchemy 2.1 adds to some parameters (`%(project_id_1)s::UUID`)
    sql = ' '.join(str(statement.compile(dialect=psycopg2.dialect())).split())
    return re.sub(r'::[A-Z]+', '', sql)


async def create_database() -> tuple[AsyncEngine, RecordingSession]:
    """An in-memory SQLite with the tables of the test models, and a session on it."""
    engine = create_async_engine('sqlite+aiosqlite://')

    @event.listens_for(engine.sync_engine, 'connect')
    def make_like_case_sensitive(connection: Any, _record: Any) -> None:
        # SQLite's LIKE ignores the case of ASCII letters by default; PostgreSQL's does not
        connection.execute('PRAGMA case_sensitive_like = ON')

    async with engine.begin() as connection:
        await connection.run_sync(CampaignModel.metadata.create_all, tables=TABLES)
    return engine, RecordingSession(engine, expire_on_commit=False)
