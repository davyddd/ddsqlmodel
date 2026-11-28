from typing import Annotated
from unittest import TestCase
from uuid import UUID

from pydantic import BaseModel, ValidationError

from ddsqlmodel.filters.filter_params import DEFAULT_LIMIT, FilterParams
from ddsqlmodel.filters.lookups import FieldLookups, Lookup, SearchType
from ddsqlmodel.pagination.query_params import DEFAULT_PAGE, MAX_LIMIT, QueryParams

PROJECT_ID = UUID(int=2)


class CampaignFilters(BaseModel):
    project_id: UUID | None = None
    state: Annotated[str | None, FieldLookups(Lookup.IN)] = None


CampaignFilterParams = FilterParams.build(
    'CampaignFilterParams',
    filters=CampaignFilters,
    ordering_fields=('created_at', 'name'),
    default_ordering='-created_at',
    search_fields={'name': SearchType.ILIKE},
)
CampaignQueryParams = QueryParams.build('CampaignQueryParams', CampaignFilterParams)

PlainFilterParams = FilterParams.build('PlainFilterParams', filters=CampaignFilters)
PlainQueryParams = QueryParams.build('PlainQueryParams', PlainFilterParams)


class TestQueryParams(TestCase):
    def test_filter_fields_are_read_under_the_filter_alias(self):
        # Act
        params = CampaignQueryParams.model_validate(
            {'filter[project_id]': str(PROJECT_ID), 'filter[state__in]': ['draft', 'live']}
        )

        # Assert
        self.assertEqual((params.project_id, params.state__in), (PROJECT_ID, ['draft', 'live']))
        self.assertEqual(CampaignQueryParams.model_fields['state__in'].alias, 'filter[state__in]')

    def test_query_fields_keep_their_names(self):
        # Act
        params = CampaignQueryParams.model_validate(
            {'page': '2', 'limit': '50', 'search': 'news', 'ordering': 'name', 'cursor': 'n.f6.1'}
        )

        # Assert
        self.assertEqual((params.page, params.limit, params.search, params.cursor), (2, 50, 'news', 'n.f6.1'))
        self.assertEqual(str(params.ordering), 'name')

    def test_fields_are_accepted_by_name_too(self):
        # Act
        params = CampaignQueryParams(project_id=PROJECT_ID)

        # Assert
        self.assertEqual(params.project_id, PROJECT_ID)

    def test_defaults(self):
        # Act
        params = CampaignQueryParams()

        # Assert
        self.assertEqual((params.page, params.limit, params.cursor, params.search), (DEFAULT_PAGE, DEFAULT_LIMIT, None, None))
        self.assertEqual(str(params.ordering), '-created_at')

    def test_ordering_is_an_enum_of_the_ordering_fields_in_both_directions(self):
        # Act
        ordering_enum = CampaignQueryParams.model_fields['ordering'].annotation

        # Assert
        self.assertEqual(ordering_enum.__name__, 'CampaignQueryParamsOrdering')
        self.assertEqual(
            {member.name: member.value for member in ordering_enum},
            {'CREATED_AT': 'created_at', 'CREATED_AT_DESC': '-created_at', 'NAME': 'name', 'NAME_DESC': '-name'},
        )
        with self.assertRaises(ValidationError):
            CampaignQueryParams.model_validate({'ordering': 'budget'})

    def test_ordering_and_search_appear_only_when_the_contract_declares_them(self):
        # Act & Assert
        self.assertNotIn('ordering', PlainQueryParams.model_fields)
        self.assertNotIn('search', PlainQueryParams.model_fields)
        self.assertIn('ordering', CampaignQueryParams.model_fields)
        self.assertIn('search', CampaignQueryParams.model_fields)

    def test_page_and_limit_are_bounded(self):
        # Act & Assert
        for query in ({'page': 0}, {'limit': 0}, {'limit': MAX_LIMIT + 1}):
            with self.assertRaises(ValidationError):
                CampaignQueryParams.model_validate(query)

        self.assertEqual(CampaignQueryParams.model_validate({'limit': MAX_LIMIT}).limit, MAX_LIMIT)

    def test_filter_params_is_the_contract_filled_from_the_query(self):
        # Arrange
        params = CampaignQueryParams.model_validate(
            {'filter[state__in]': ['live'], 'ordering': '-name', 'search': 'news', 'page': 3, 'limit': 10, 'cursor': 'n.f6.1'}
        )

        # Act
        filter_params = params.filter_params

        # Assert
        self.assertIsInstance(filter_params, CampaignFilterParams)
        self.assertEqual(filter_params.values, {'state__in': ['live']})
        self.assertEqual(
            (filter_params.ordering, filter_params.search, filter_params.page, filter_params.limit, filter_params.cursor),
            ('-name', 'news', 3, 10, 'n.f6.1'),
        )

    def test_filter_params_of_a_contract_without_ordering_and_search(self):
        # Act
        filter_params = PlainQueryParams.model_validate({'filter[project_id]': str(PROJECT_ID)}).filter_params

        # Assert
        self.assertIsInstance(filter_params, PlainFilterParams)
        self.assertEqual(filter_params.values, {'project_id': PROJECT_ID})
        self.assertEqual((filter_params.ordering, filter_params.search, filter_params.limit), (None, None, DEFAULT_LIMIT))
