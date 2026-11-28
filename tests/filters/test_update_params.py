from unittest import TestCase

from ddsqlmodel.filters.update_params import UpdateParams


class CampaignUpdateParams(UpdateParams):
    name: str | None = None
    state: str | None = None
    budget: int | None = None


class TestUpdateParams(TestCase):
    def test_values_are_the_filled_fields(self):
        # Act & Assert
        self.assertEqual(CampaignUpdateParams(state='live', budget=0).values, {'state': 'live', 'budget': 0})

    def test_values_are_empty_when_nothing_is_filled(self):
        # Act & Assert
        self.assertEqual(CampaignUpdateParams().values, {})
