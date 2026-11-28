from unittest import TestCase

from sqlalchemy.dialects import postgresql
from sqlalchemy.schema import CreateTable

from ddsqlmodel.models.types.datetime import DATETIME_TZ
from ddsqlmodel.models.types.json import JSONB
from tests.tables import DocumentModel, EventModel


def create_table(model: type) -> str:
    table = model.__table__  # type: ignore[attr-defined]
    return ' '.join(str(CreateTable(table).compile(dialect=postgresql.dialect())).split())


class TestTypes(TestCase):
    def test_datetime_is_stored_with_the_time_zone(self):
        # Act & Assert
        self.assertTrue(DATETIME_TZ.timezone)
        self.assertIn('sent_at TIMESTAMP WITH TIME ZONE,', create_table(EventModel))

    def test_jsonb_stores_none_as_sql_null(self):
        # Act & Assert
        self.assertTrue(JSONB.none_as_null)
        self.assertIn('body JSONB,', create_table(DocumentModel))
