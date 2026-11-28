from datetime import datetime
from typing import Annotated
from unittest import TestCase
from uuid import UUID

from pydantic import BaseModel, ValidationError

from ddsqlmodel.filters.filter_params import DEFAULT_LIMIT, FilterParams
from ddsqlmodel.filters.lookups import FieldLookups, Lookup, SearchType

CAMPAIGN_ID = UUID(int=1)


class CampaignFilters(BaseModel):
    project_id: UUID | None = None
    campaign_id: Annotated[UUID | None, FieldLookups(Lookup.IN)] = None
    state: Annotated[str | None, FieldLookups(Lookup.EXACT, Lookup.IN, Lookup.NE)] = None
    email: Annotated[str | None, FieldLookups(Lookup.ISNULL)] = None
    sent_at: Annotated[datetime | None, FieldLookups(Lookup.LT)] = None
    budget: Annotated[int | None, FieldLookups(Lookup.LT, Lookup.LTE, Lookup.GT, Lookup.GTE)] = None
    kind: Annotated[str | None, FieldLookups(Lookup.NOT_IN, Lookup.IEXACT)] = None
    name: Annotated[
        str | None,
        FieldLookups(
            Lookup.CONTAINS, Lookup.ICONTAINS, Lookup.STARTSWITH, Lookup.ISTARTSWITH, Lookup.ENDSWITH, Lookup.IENDSWITH
        ),
    ] = None


CampaignFilterParams = FilterParams.build(
    'CampaignFilterParams',
    filters=CampaignFilters,
    ordering_fields=('created_at', 'name'),
    default_ordering='-created_at',
    search_fields={'name': SearchType.ILIKE},
)


class TestBuild(TestCase):
    def test_every_declared_lookup_becomes_a_field(self):
        # Act
        fields = {name: field.annotation for name, field in CampaignFilterParams.model_fields.items()}

        # Assert
        self.assertEqual(fields['project_id'], UUID | None)
        self.assertEqual(fields['campaign_id__in'], list[UUID] | None)
        self.assertEqual(fields['state'], str | None)
        self.assertEqual(fields['state__in'], list[str] | None)
        self.assertEqual(fields['state__ne'], str | None)
        self.assertEqual(fields['email__isnull'], bool | None)
        self.assertEqual(fields['sent_at__lt'], datetime | None)

    def test_comparison_and_substring_lookups_keep_the_declared_type(self):
        # Act
        fields = {name: field.annotation for name, field in CampaignFilterParams.model_fields.items()}

        # Assert
        for lookup in ('lt', 'lte', 'gt', 'gte'):
            self.assertEqual(fields[f'budget__{lookup}'], int | None)
        for lookup in ('contains', 'icontains', 'startswith', 'istartswith', 'endswith', 'iendswith'):
            self.assertEqual(fields[f'name__{lookup}'], str | None)
        self.assertEqual(fields['kind__iexact'], str | None)
        self.assertEqual(fields['kind__not_in'], list[str] | None)

    def test_a_marked_field_gets_only_the_listed_lookups(self):
        # Act & Assert: no EXACT in the marker, no bare field
        self.assertNotIn('campaign_id', CampaignFilterParams.model_fields)
        self.assertNotIn('email', CampaignFilterParams.model_fields)
        self.assertNotIn('sent_at', CampaignFilterParams.model_fields)
        self.assertNotIn('name', CampaignFilterParams.model_fields)

    def test_built_model_is_a_named_subclass_with_its_capabilities(self):
        # Act & Assert
        self.assertTrue(issubclass(CampaignFilterParams, FilterParams))
        self.assertEqual(CampaignFilterParams.__name__, 'CampaignFilterParams')
        self.assertEqual(CampaignFilterParams.ordering_fields, ('created_at', 'name'))
        self.assertEqual(CampaignFilterParams.default_ordering, '-created_at')
        self.assertEqual(CampaignFilterParams.search_fields, {'name': SearchType.ILIKE})

    def test_build_without_arguments_has_only_the_query_fields(self):
        # Act
        params_class = FilterParams.build('PlainFilterParams')

        # Assert
        self.assertEqual(set(params_class.model_fields), {'ordering', 'search', 'limit', 'page', 'cursor'})
        self.assertEqual(
            (params_class.ordering_fields, params_class.default_ordering, params_class.search_fields), ((), None, {})
        )
        self.assertIsNone(params_class().ordering)

    def test_ordering_fields_require_a_default_among_them(self):
        # Act & Assert
        with self.assertRaisesRegex(ValueError, 'default_ordering is required when ordering_fields is provided'):
            FilterParams.build('NoDefault', ordering_fields=('created_at',))

        with self.assertRaisesRegex(ValueError, "default_ordering '-name' must be one of"):
            FilterParams.build('ForeignDefault', ordering_fields=('created_at',), default_ordering='-name')

    def test_list_lookup_needs_a_single_type(self):
        # Arrange
        class AmbiguousFilters(BaseModel):
            value: Annotated[int | str | None, FieldLookups(Lookup.IN)] = None

        # Act & Assert
        with self.assertRaisesRegex(TypeError, "Field 'value' needs a single type for a list lookup, got int \\| str \\| None"):
            FilterParams.build('AmbiguousFilterParams', filters=AmbiguousFilters)

    def test_in_lookup_of_a_required_field_keeps_its_type(self):
        # Arrange
        class RequiredFilters(BaseModel):
            kind: Annotated[str, FieldLookups(Lookup.IN)] = 'a'

        # Act
        params_class = FilterParams.build('RequiredFilterParams', filters=RequiredFilters)

        # Assert
        self.assertEqual(params_class.model_fields['kind__in'].annotation, list[str] | None)


class TestFilterParams(TestCase):
    def test_defaults(self):
        # Act
        params = CampaignFilterParams()

        # Assert
        self.assertEqual(
            (params.ordering, params.search, params.limit, params.page, params.cursor), ('-created_at', None, None, 1, None)
        )
        self.assertEqual((params.page_size, params.offset), (DEFAULT_LIMIT, 0))
        self.assertEqual(params.values, {})

    def test_page_size_and_offset_follow_limit_and_page(self):
        # Act
        params = CampaignFilterParams(limit=50, page=3)

        # Assert
        self.assertEqual((params.page_size, params.offset), (50, 100))

    def test_values_are_the_filled_filter_fields_only(self):
        # Act
        params = CampaignFilterParams(
            campaign_id__in=[CAMPAIGN_ID],
            email__isnull=False,
            state__ne='draft',
            search='x',
            ordering='name',
            limit=5,
            cursor='c',
        )

        # Assert
        self.assertEqual(params.values, {'campaign_id__in': [CAMPAIGN_ID], 'email__isnull': False, 'state__ne': 'draft'})

    def test_filter_values_are_validated(self):
        # Act & Assert
        with self.assertRaises(ValidationError):
            CampaignFilterParams(campaign_id__in=['not-a-uuid'])

        with self.assertRaises(ValidationError):
            CampaignFilterParams(state=['draft', 'live'])

    def test_instance_is_changed_in_place(self):
        # Arrange
        params = CampaignFilterParams(limit=50)

        # Act
        params.cursor = 'n.f6.1'
        params.limit = 10
        params.state__in = ['live']

        # Assert
        self.assertEqual((params.cursor, params.limit, params.page_size), ('n.f6.1', 10, 10))
        self.assertEqual(params.values, {'state__in': ['live']})

    def test_assigned_value_is_validated(self):
        # Arrange
        params = CampaignFilterParams()

        # Act & Assert
        with self.assertRaises(ValidationError):
            params.limit = 'many'

        with self.assertRaises(ValidationError):
            params.campaign_id__in = ['not-a-uuid']

        params.campaign_id__in = [str(CAMPAIGN_ID)]
        self.assertEqual(params.campaign_id__in, [CAMPAIGN_ID])
