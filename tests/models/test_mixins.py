from unittest import TestCase

from sqlalchemy.dialects import postgresql
from sqlalchemy.schema import CreateTable

from ddsqlmodel.models.mixins.dates import CreatedDateMixin, DatesMixin, UpdatedDateMixin
from tests.tables import CampaignModel, EventModel


def create_table(model: type) -> str:
    table = model.__table__  # type: ignore[attr-defined]
    return ' '.join(str(CreateTable(table).compile(dialect=postgresql.dialect())).split())


class TestDateMixins(TestCase):
    def test_dates_mixin_adds_both_columns(self):
        # Act
        ddl = create_table(CampaignModel)

        # Assert
        self.assertTrue(issubclass(DatesMixin, CreatedDateMixin) and issubclass(DatesMixin, UpdatedDateMixin))
        self.assertIn('created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL', ddl)
        self.assertIn('updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL', ddl)

    def test_updated_at_is_refreshed_on_update(self):
        # Act
        column = CampaignModel.__table__.c.updated_at  # type: ignore[attr-defined]

        # Assert
        self.assertEqual(str(column.onupdate.arg), 'CURRENT_TIMESTAMP')
        self.assertIsNone(CampaignModel.__table__.c.created_at.onupdate)  # type: ignore[attr-defined]

    def test_created_date_mixin_adds_only_created_at(self):
        # Act
        columns = EventModel.__table__.c.keys()  # type: ignore[attr-defined]

        # Assert
        self.assertIn('created_at', columns)
        self.assertNotIn('updated_at', columns)
