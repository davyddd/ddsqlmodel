from datetime import UTC, datetime
from unittest import TestCase
from uuid import UUID

from pydantic import BaseModel
from sqlalchemy.dialects import postgresql
from sqlalchemy.schema import CreateIndex, CreateTable
from sqlmodel import Field

from ddsqlmodel.models.base import NAMING_CONVENTION, BaseSQLModel, metadata
from tests.tables import Campaign, CampaignModel, EventModel, MembershipModel

CAMPAIGN_ID = UUID(int=1)
PROJECT_ID = UUID(int=2)
MOMENT = datetime(2026, 11, 28, 12, 30, tzinfo=UTC)


def ddl(model: type[BaseSQLModel]) -> str:
    table = model.__table__  # type: ignore[attr-defined]
    statements = [CreateTable(table), *(CreateIndex(index) for index in table.indexes)]
    return ' '.join(' '.join(str(statement.compile(dialect=postgresql.dialect())).split()) for statement in statements)


class TestBaseSQLModel(TestCase):
    def test_table_is_named_after_the_class_in_snake_case(self):
        # Act & Assert
        self.assertEqual(CampaignModel.__tablename__, 'campaign_model')
        self.assertEqual(MembershipModel.__tablename__, 'membership_model')

    def test_models_share_the_metadata_with_the_naming_convention(self):
        # Act & Assert
        self.assertIs(CampaignModel.metadata, metadata)
        self.assertIs(EventModel.metadata, metadata)
        self.assertEqual(metadata.naming_convention, NAMING_CONVENTION)
        self.assertIn('campaign_model', metadata.tables)

    def test_constraints_and_indexes_are_named_by_the_convention(self):
        # Act
        campaign_ddl = ddl(CampaignModel)
        event_ddl = ddl(EventModel)

        # Assert
        self.assertIn('CONSTRAINT pk__campaign_model PRIMARY KEY (campaign_id)', campaign_ddl)
        self.assertIn('CONSTRAINT uq__campaign_model__name UNIQUE (name)', campaign_ddl)
        self.assertIn('CREATE INDEX ix__campaign_model__project_id ON campaign_model (project_id)', campaign_ddl)
        self.assertIn(
            'CONSTRAINT fk__event_model__campaign_id__campaign_model FOREIGN KEY(campaign_id) '
            'REFERENCES campaign_model (campaign_id)',
            event_ddl,
        )

    def test_table_model_requires_the_entity(self):
        # Act & Assert
        with self.assertRaisesRegex(TypeError, 'Untyped must specify entity type'):

            class Untyped(BaseSQLModel, table=True):  # type: ignore[type-arg]
                untyped_id: int = Field(primary_key=True)

    def test_model_without_a_table_needs_no_entity(self):
        # Act
        class Abstract(BaseSQLModel):  # type: ignore[type-arg]
            title: str

        # Assert
        self.assertNotIn('abstract', metadata.tables)

    def test_to_entity_reads_the_entity_fields_off_the_row(self):
        # Arrange
        row = CampaignModel(
            campaign_id=CAMPAIGN_ID, project_id=PROJECT_ID, name='welcome', state='live', budget=10, created_at=MOMENT
        )

        # Act
        entity = row.to_entity()

        # Assert
        self.assertIsInstance(entity, Campaign)
        self.assertEqual(
            entity,
            Campaign(
                campaign_id=CAMPAIGN_ID, project_id=PROJECT_ID, name='welcome', state='live', budget=10, created_at=MOMENT
            ),
        )

    def test_to_entity_takes_extra_fields_and_they_win(self):
        # Arrange
        class CampaignWithShare(Campaign):
            share: float

        class CampaignShareModel(BaseSQLModel[CampaignWithShare]):
            campaign_id: UUID
            project_id: UUID
            name: str
            state: str | None = None

        row = CampaignShareModel(campaign_id=CAMPAIGN_ID, project_id=PROJECT_ID, name='welcome', state='draft')

        # Act
        entity = row.to_entity(share=0.5, state='live')

        # Assert
        self.assertEqual((entity.share, entity.state, entity.name), (0.5, 'live', 'welcome'))

    def test_from_entity_builds_the_row(self):
        # Arrange
        entity = Campaign(campaign_id=CAMPAIGN_ID, project_id=PROJECT_ID, name='welcome', budget=7, created_at=MOMENT)

        # Act
        row = CampaignModel.from_entity(entity)

        # Assert
        self.assertIsInstance(row, CampaignModel)
        self.assertEqual((row.campaign_id, row.project_id, row.name, row.budget), (CAMPAIGN_ID, PROJECT_ID, 'welcome', 7))
        self.assertEqual(row.created_at, MOMENT)
        self.assertEqual(row.to_entity(), entity)

    def test_each_model_keeps_its_own_entity(self):
        # Arrange
        class Other(BaseModel):
            other_id: int

        class OtherModel(BaseSQLModel[Other]):
            other_id: int

        # Act & Assert
        self.assertIsInstance(OtherModel(other_id=1).to_entity(), Other)
        self.assertIs(CampaignModel._entity_class, Campaign)
