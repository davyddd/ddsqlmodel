from unittest import TestCase

from pydantic import BaseModel, ValidationError

from ddsqlmodel.filters.filter_params import DEFAULT_LIMIT, FilterParams
from ddsqlmodel.pagination.response import PaginatedResponse, Pagination

CampaignFilterParams = FilterParams.build('CampaignFilterParams')


class Item(BaseModel):
    name: str


class TestPagination(TestCase):
    def test_from_params_takes_page_and_limit_from_the_contract(self):
        # Arrange
        params = CampaignFilterParams(page=2, limit=50)

        # Act
        pagination = Pagination.from_params(params, count=120)

        # Assert
        self.assertEqual(pagination, Pagination(page=2, limit=50, count=120, next_cursor=None, prev_cursor=None))

    def test_from_params_carries_the_cursors_and_may_skip_the_count(self):
        # Act
        pagination = Pagination.from_params(CampaignFilterParams(), next_cursor='n.f6.1', prev_cursor='p.f6.2')

        # Assert
        self.assertEqual(
            pagination, Pagination(page=1, limit=DEFAULT_LIMIT, count=None, next_cursor='n.f6.1', prev_cursor='p.f6.2')
        )

    def test_from_params_limit_overrides_the_page_size(self):
        # Act & Assert
        self.assertEqual(Pagination.from_params(CampaignFilterParams(limit=50), limit=7).limit, 7)

    def test_paginated_response_wraps_the_items_and_the_meta(self):
        # Arrange
        pagination = Pagination(page=1, limit=20, count=1)

        # Act
        response = PaginatedResponse[Item].factory(items=[Item(name='welcome')], pagination=pagination)

        # Assert
        self.assertEqual(
            response.model_dump(),
            {
                'data': [{'name': 'welcome'}],
                'meta': {'pagination': {'page': 1, 'limit': 20, 'count': 1, 'next_cursor': None, 'prev_cursor': None}},
            },
        )

    def test_paginated_response_validates_its_items(self):
        # Act & Assert
        with self.assertRaises(ValidationError):
            PaginatedResponse[Item].model_validate(
                {'data': [{'title': 'no name'}], 'meta': {'pagination': {'page': 1, 'limit': 20}}}
            )
