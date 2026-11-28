from datetime import UTC, datetime, timedelta
from typing import Annotated, Any
from unittest import IsolatedAsyncioTestCase
from unittest.mock import patch
from uuid import UUID

import sqlalchemy
from pydantic import BaseModel
from sqlmodel import col, select, update

from ddsqlmodel.filters.filter_params import FilterParams
from ddsqlmodel.filters.filter_set import FilterSet
from ddsqlmodel.filters.lookups import FieldLookups, Lookup, SearchType
from ddsqlmodel.filters.update_params import UpdateParams
from tests.database import create_database
from tests.tables import CampaignModel, EventModel, MembershipModel

PROJECT_ID = UUID(int=100)
OTHER_PROJECT_ID = UUID(int=200)
START = datetime(2026, 1, 1, tzinfo=UTC)
MOMENT = datetime(2026, 11, 28, 12, 30, tzinfo=UTC)
BIG_BUDGET = 50

# number -> (minute of created_at, state): the creation moments repeat, so the primary key has to break the ties
CAMPAIGNS = {1: (0, 'draft'), 2: (0, 'live'), 3: (1, None), 4: (1, 'live'), 5: (2, 'draft'), 6: (2, None), 7: (3, 'live')}


class CampaignFilters(BaseModel):
    state: Annotated[str | None, FieldLookups(Lookup.EXACT, Lookup.IN, Lookup.NOT_IN, Lookup.ISNULL, Lookup.NE)] = None
    budget: Annotated[int | None, FieldLookups(Lookup.EXACT, Lookup.LT, Lookup.LTE, Lookup.GT, Lookup.GTE)] = None
    name: Annotated[
        str | None,
        FieldLookups(
            Lookup.IEXACT,
            Lookup.CONTAINS,
            Lookup.ICONTAINS,
            Lookup.STARTSWITH,
            Lookup.ISTARTSWITH,
            Lookup.ENDSWITH,
            Lookup.IENDSWITH,
        ),
    ] = None
    is_big: bool | None = None


CampaignFilterParams = FilterParams.build(
    'CampaignFilterParams',
    filters=CampaignFilters,
    ordering_fields=('created_at', 'name', 'campaign_id'),
    default_ordering='-created_at',
    search_fields={'name': SearchType.ILIKE, 'campaign_id': SearchType.EXACT},
)


class CampaignUpdateParams(UpdateParams):
    state: str | None = None
    budget: int | None = None
    updated_at: datetime | None = None


def campaign_id(number: int) -> UUID:
    return UUID(int=number)


def build_campaign(number: int, project_id: UUID = PROJECT_ID) -> CampaignModel:
    minute, state = CAMPAIGNS.get(number, (9, 'live'))
    return CampaignModel(
        campaign_id=campaign_id(number),
        project_id=project_id,
        name=f'campaign.{number}',
        state=state,
        budget=number * 10,
        created_at=START + timedelta(minutes=minute),
    )


def numbers(rows: Any) -> list[int]:
    return [row.campaign_id.int for row in rows]


class FilterSetTestCase(IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.engine, self.session = await create_database()
        self.addAsyncCleanup(self.engine.dispose)
        self.addAsyncCleanup(self.session.close)
        self.session.add_all([build_campaign(number) for number in CAMPAIGNS])
        self.session.add(build_campaign(8, project_id=OTHER_PROJECT_ID))
        await self.session.commit()

    def filter_set(self, params: FilterParams, base_statement: Any = None, **kwargs: Any) -> FilterSet:
        if base_statement is None:
            base_statement = select(CampaignModel).where(CampaignModel.project_id == PROJECT_ID)
        return FilterSet(session=self.session, model=CampaignModel, base_statement=base_statement, params=params, **kwargs)

    async def select_numbers(self, params: FilterParams, **kwargs: Any) -> list[int]:
        rows, _, _ = await self.filter_set(params, **kwargs).select()
        return numbers(rows)

    async def states(self) -> dict[int, str | None]:
        rows = await self.session.exec(select(CampaignModel.campaign_id, CampaignModel.state))
        return {row.campaign_id.int: row.state for row in rows.all()}


class TestFilters(FilterSetTestCase):
    async def test_base_statement_is_kept(self):
        # Act & Assert: campaign 8 belongs to another project
        self.assertEqual(await self.select_numbers(CampaignFilterParams()), [7, 6, 5, 4, 3, 2, 1])

    async def test_exact(self):
        # Act & Assert
        self.assertEqual(await self.select_numbers(CampaignFilterParams(state='live')), [7, 4, 2])
        self.assertIn('campaign_model.state = %(state_1)s', self.session.last_sql)

    async def test_in(self):
        # Act & Assert
        self.assertEqual(await self.select_numbers(CampaignFilterParams(state__in=['draft', 'live'])), [7, 5, 4, 2, 1])
        self.assertEqual(await self.select_numbers(CampaignFilterParams(state__in=[])), [])

    async def test_isnull(self):
        # Act & Assert
        self.assertEqual(await self.select_numbers(CampaignFilterParams(state__isnull=True)), [6, 3])
        self.assertEqual(await self.select_numbers(CampaignFilterParams(state__isnull=False)), [7, 5, 4, 2, 1])

    async def test_ne_counts_a_row_with_null_as_different(self):
        # Act & Assert
        self.assertEqual(await self.select_numbers(CampaignFilterParams(state__ne='live')), [6, 5, 3, 1])
        self.assertIn('campaign_model.state IS DISTINCT FROM %(state_1)s', self.session.last_sql)

    async def test_not_in_counts_a_row_with_null_as_different(self):
        # Act & Assert
        self.assertEqual(await self.select_numbers(CampaignFilterParams(state__not_in=['live'])), [6, 5, 3, 1])
        self.assertEqual(await self.select_numbers(CampaignFilterParams(state__not_in=['live', 'draft'])), [6, 3])
        self.assertEqual(await self.select_numbers(CampaignFilterParams(state__not_in=[])), [7, 6, 5, 4, 3, 2, 1])

    async def test_comparisons(self):
        # Act & Assert
        self.assertEqual(await self.select_numbers(CampaignFilterParams(budget__lt=30)), [2, 1])
        self.assertEqual(await self.select_numbers(CampaignFilterParams(budget__lte=30)), [3, 2, 1])
        self.assertEqual(await self.select_numbers(CampaignFilterParams(budget__gt=50)), [7, 6])
        self.assertEqual(await self.select_numbers(CampaignFilterParams(budget__gte=50)), [7, 6, 5])
        self.assertEqual(await self.select_numbers(CampaignFilterParams(budget__gte=30, budget__lt=50)), [4, 3])

    async def test_iexact_ignores_the_case(self):
        # Act & Assert
        self.assertEqual(await self.select_numbers(CampaignFilterParams(name__iexact='CAMPAIGN.3')), [3])
        self.assertEqual(await self.select_numbers(CampaignFilterParams(name__iexact='CAMPAIGN')), [])

    async def test_substring_lookups_follow_the_case(self):
        # Act & Assert
        self.assertEqual(await self.select_numbers(CampaignFilterParams(name__contains='paign.3')), [3])
        self.assertEqual(await self.select_numbers(CampaignFilterParams(name__contains='PAIGN.3')), [])
        self.assertEqual(await self.select_numbers(CampaignFilterParams(name__startswith='campaign.')), [7, 6, 5, 4, 3, 2, 1])
        self.assertEqual(await self.select_numbers(CampaignFilterParams(name__startswith='Campaign.')), [])
        self.assertEqual(await self.select_numbers(CampaignFilterParams(name__endswith='.7')), [7])
        self.assertEqual(await self.select_numbers(CampaignFilterParams(name__endswith='campaign')), [])

    async def test_case_insensitive_substring_lookups(self):
        # Act & Assert
        self.assertEqual(await self.select_numbers(CampaignFilterParams(name__icontains='PAIGN.3')), [3])
        self.assertEqual(await self.select_numbers(CampaignFilterParams(name__istartswith='CAMPAIGN.')), [7, 6, 5, 4, 3, 2, 1])
        self.assertEqual(await self.select_numbers(CampaignFilterParams(name__iendswith='N.7')), [7])

    async def test_substring_value_is_matched_literally(self):
        # Act & Assert: `_` and `%` are not wildcards, a name holds a dot where they stand
        self.assertEqual(await self.select_numbers(CampaignFilterParams(name__contains='campaign_3')), [])
        self.assertEqual(await self.select_numbers(CampaignFilterParams(name__icontains='camp%3')), [])
        self.assertEqual(await self.select_numbers(CampaignFilterParams(name__startswith='%')), [])
        self.assertEqual(await self.select_numbers(CampaignFilterParams(name__endswith='_')), [])

    async def test_filters_are_combined_with_and(self):
        # Act & Assert
        self.assertEqual(await self.select_numbers(CampaignFilterParams(state='live', budget__lt=50)), [4, 2])

    async def test_list_on_a_bare_field_is_refused(self):
        # Arrange
        class ListFilters(BaseModel):
            name: list[str] | None = None

        params = FilterParams.build('ListFilterParams', filters=ListFilters)(name=['campaign.1'])

        # Act & Assert
        with self.assertRaisesRegex(ValueError, "List values are only allowed with the 'in' and 'not_in' lookups"):
            await self.filter_set(params).select()

    async def test_extra_column_is_filtered_and_selected_beside_the_model(self):
        # Arrange
        is_big = col(CampaignModel.budget) >= BIG_BUDGET
        statement = select(CampaignModel, is_big.label('is_big')).where(CampaignModel.project_id == PROJECT_ID)
        params = CampaignFilterParams(is_big=True, limit=2)

        # Act
        rows, next_cursor, _ = await self.filter_set(params, statement, extra_columns={'is_big': is_big}).select()
        following, _, _ = await self.filter_set(
            CampaignFilterParams(is_big=True, limit=2, cursor=next_cursor), statement, extra_columns={'is_big': is_big}
        ).select()

        # Assert: composite rows, the cursor is read off the model inside them
        self.assertEqual([(model.campaign_id.int, flag) for model, flag in rows], [(7, True), (6, True)])
        self.assertEqual([model.campaign_id.int for model, _ in following], [5])


class TestSearch(FilterSetTestCase):
    async def test_ilike_ignores_the_case(self):
        # Act & Assert
        self.assertEqual(await self.select_numbers(CampaignFilterParams(search='PAIGN.3')), [3])
        self.assertIn("campaign_model.name ILIKE '%%' || %(name_1)s || '%%' ESCAPE '/'", self.session.last_sql)

    async def test_ilike_matches_the_term_literally(self):
        # Act & Assert: `_` and `%` are not wildcards
        self.assertEqual(await self.select_numbers(CampaignFilterParams(search='campaign_3')), [])
        self.assertEqual(await self.select_numbers(CampaignFilterParams(search='camp%3')), [])

    async def test_exact_casts_the_term_to_the_column_type(self):
        # Act & Assert: the id matches by the EXACT column, the name by ILIKE
        self.assertEqual(await self.select_numbers(CampaignFilterParams(search=str(campaign_id(4)))), [4])
        self.assertEqual(await self.select_numbers(CampaignFilterParams(search=campaign_id(4).hex)), [4])

    async def test_term_a_column_cannot_take_skips_that_column(self):
        # Act & Assert: 'campaign.5' is not a UUID, the name still matches
        self.assertEqual(await self.select_numbers(CampaignFilterParams(search='campaign.5')), [5])

    async def test_term_no_column_can_take_matches_nothing(self):
        # Arrange
        params_class = FilterParams.build('IdSearchFilterParams', search_fields={'campaign_id': SearchType.EXACT})

        # Act & Assert
        self.assertEqual(await self.select_numbers(params_class(search='not-a-uuid')), [])
        self.assertEqual(await self.filter_set(params_class(search='not-a-uuid')).count(), 0)

    async def test_exact_on_string_and_integer_columns(self):
        # Arrange
        by_state = FilterParams.build('StateSearchFilterParams', search_fields={'state': SearchType.EXACT})
        by_budget = FilterParams.build('BudgetSearchFilterParams', search_fields={'budget': SearchType.EXACT})

        # Act & Assert
        self.assertEqual(await self.select_numbers(by_state(search='live')), [2, 4, 7])
        self.assertEqual(await self.select_numbers(by_budget(search='30')), [3])
        self.assertEqual(await self.select_numbers(by_budget(search='thirty')), [])

    async def test_search_is_ignored_without_search_fields(self):
        # Arrange
        params_class = FilterParams.build('NoSearchFilterParams')

        # Act & Assert
        self.assertEqual(await self.select_numbers(params_class(search='campaign.3')), [1, 2, 3, 4, 5, 6, 7])

    async def test_unknown_search_type_is_refused(self):
        # Arrange
        params_class = FilterParams.build('OddSearchFilterParams', search_fields={'name': 'regex'})  # type: ignore[dict-item]

        # Act & Assert
        with self.assertRaisesRegex(ValueError, "Search type 'regex' is not supported"):
            await self.filter_set(params_class(search='x')).select()


class TestKeysetPaging(FilterSetTestCase):
    async def walk(self, params_class: type[FilterParams], **params: Any) -> list[list[int]]:
        pages, cursor = [], None
        while True:
            rows, cursor, _ = await self.filter_set(params_class(cursor=cursor, **params)).select()
            pages.append(numbers(rows))
            if cursor is None:
                return pages

    async def test_first_page_has_a_next_cursor_only(self):
        # Act
        rows, next_cursor, prev_cursor = await self.filter_set(CampaignFilterParams(limit=3)).select()

        # Assert
        self.assertEqual(numbers(rows), [7, 6, 5])
        self.assertIsNotNone(next_cursor)
        self.assertIsNone(prev_cursor)

    async def test_pages_follow_one_another_and_the_primary_key_breaks_the_ties(self):
        # Act & Assert
        self.assertEqual(await self.walk(CampaignFilterParams, limit=3), [[7, 6, 5], [4, 3, 2], [1]])
        self.assertEqual(await self.walk(CampaignFilterParams, limit=3, ordering='created_at'), [[1, 2, 3], [4, 5, 6], [7]])

    async def test_page_is_anchored_by_one_row_value_comparison(self):
        # Arrange
        _, next_cursor, _ = await self.filter_set(CampaignFilterParams(limit=3)).select()

        # Act
        await self.filter_set(CampaignFilterParams(limit=3, cursor=next_cursor)).select()

        # Assert
        sql = self.session.last_sql
        self.assertIn('(campaign_model.created_at, campaign_model.campaign_id) < (%(param_1)s, %(param_2)s)', sql)
        self.assertIn('ORDER BY campaign_model.created_at DESC, campaign_model.campaign_id DESC', sql)
        self.assertNotIn('OFFSET', sql)

    async def test_prev_cursor_walks_back_in_display_order(self):
        # Arrange: on the last page
        _, second, _ = await self.filter_set(CampaignFilterParams(limit=3)).select()
        _, third, _ = await self.filter_set(CampaignFilterParams(limit=3, cursor=second)).select()
        last_rows, last_next, last_prev = await self.filter_set(CampaignFilterParams(limit=3, cursor=third)).select()

        # Act
        middle_rows, middle_next, middle_prev = await self.filter_set(CampaignFilterParams(limit=3, cursor=last_prev)).select()
        first_rows, first_next, first_prev = await self.filter_set(CampaignFilterParams(limit=3, cursor=middle_prev)).select()

        # Assert
        self.assertEqual((numbers(last_rows), last_next), ([1], None))
        self.assertEqual(numbers(middle_rows), [4, 3, 2])
        self.assertEqual(numbers(first_rows), [7, 6, 5])
        self.assertIsNotNone(middle_next)
        self.assertIsNotNone(first_next)
        self.assertIsNone(first_prev)

    async def test_string_ordering_survives_the_separator_in_a_value(self):
        # Act & Assert: every name holds a dot, the separator of the cursor
        self.assertEqual(await self.walk(CampaignFilterParams, limit=3, ordering='name'), [[1, 2, 3], [4, 5, 6], [7]])
        self.assertEqual(await self.walk(CampaignFilterParams, limit=3, ordering='-name'), [[7, 6, 5], [4, 3, 2], [1]])

    async def test_ordering_by_the_primary_key_needs_no_tiebreaker(self):
        # Act
        _, next_cursor, _ = await self.filter_set(CampaignFilterParams(limit=3, ordering='-campaign_id')).select()

        # Assert: direction, fingerprint and one token, two separators
        self.assertEqual(str(next_cursor).count('.'), 2)
        self.assertEqual(await self.walk(CampaignFilterParams, limit=4, ordering='-campaign_id'), [[7, 6, 5, 4], [3, 2, 1]])

    async def test_without_an_ordering_the_primary_key_is_the_key(self):
        # Arrange
        params_class = FilterParams.build('PlainFilterParams')

        # Act & Assert
        self.assertEqual(await self.walk(params_class, limit=5), [[1, 2, 3, 4, 5], [6, 7]])

    async def test_integer_primary_key(self):
        # Arrange
        self.session.add_all([EventModel(event_id=number, campaign_id=campaign_id(1), kind='open') for number in range(1, 6)])
        await self.session.commit()
        params_class = FilterParams.build('EventFilterParams')
        pages, cursor = [], None

        # Act
        while True:
            filter_set = FilterSet(
                session=self.session,
                model=EventModel,
                base_statement=select(EventModel),
                params=params_class(limit=2, cursor=cursor),
            )
            rows, cursor, _ = await filter_set.select()
            pages.append([row.event_id for row in rows])
            if cursor is None:
                break

        # Assert
        self.assertEqual(pages, [[1, 2], [3, 4], [5]])

    async def test_params_changed_in_place_move_the_page(self):
        # Arrange
        params = CampaignFilterParams(limit=3)
        filter_set = self.filter_set(params)
        pages = []

        # Act: one contract and one filter set for the whole walk
        while True:
            rows, next_cursor, _ = await filter_set.select()
            pages.append(numbers(rows))
            if next_cursor is None:
                break
            params.cursor = next_cursor

        # Assert
        self.assertEqual(pages, [[7, 6, 5], [4, 3, 2], [1]])

    async def test_page_number_falls_back_to_offset(self):
        # Act
        rows, next_cursor, prev_cursor = await self.filter_set(CampaignFilterParams(limit=3, page=2)).select()

        # Assert
        self.assertEqual(numbers(rows), [4, 3, 2])
        self.assertIn('OFFSET', self.session.last_sql)
        self.assertIsNotNone(next_cursor)
        self.assertIsNotNone(prev_cursor)

    async def test_cursor_wins_over_the_page_number(self):
        # Arrange
        _, next_cursor, _ = await self.filter_set(CampaignFilterParams(limit=3)).select()

        # Act
        rows, _, _ = await self.filter_set(CampaignFilterParams(limit=3, page=3, cursor=next_cursor)).select()

        # Assert
        self.assertEqual(numbers(rows), [4, 3, 2])
        self.assertNotIn('OFFSET', self.session.last_sql)

    async def test_empty_page_has_no_cursors(self):
        # Act & Assert
        self.assertEqual(await self.filter_set(CampaignFilterParams(limit=3, page=9)).select(), ([], None, None))

    async def test_last_page_that_is_exactly_full_has_no_next_cursor(self):
        # Act
        rows, next_cursor, _ = await self.filter_set(CampaignFilterParams(limit=7)).select()

        # Assert
        self.assertEqual(len(rows), 7)
        self.assertIsNone(next_cursor)

    async def test_filters_and_search_apply_to_every_page(self):
        # Act & Assert
        self.assertEqual(await self.walk(CampaignFilterParams, limit=2, state__ne='live'), [[6, 5], [3, 1]])
        self.assertEqual(await self.walk(CampaignFilterParams, limit=2, state='live', search='campaign'), [[7, 4], [2]])

    async def test_rows_of_columns_carry_the_cursor(self):
        # Arrange
        statement = select(CampaignModel.campaign_id, CampaignModel.created_at).where(CampaignModel.project_id == PROJECT_ID)

        # Act
        rows, next_cursor, _ = await self.filter_set(CampaignFilterParams(limit=3), statement).select()
        following, _, _ = await self.filter_set(CampaignFilterParams(limit=3, cursor=next_cursor), statement).select()

        # Assert
        self.assertEqual((numbers(rows), numbers(following)), ([7, 6, 5], [4, 3, 2]))

    async def test_sqlalchemy_select_returns_models_too(self):
        # Arrange
        statement = sqlalchemy.select(CampaignModel).where(CampaignModel.project_id == PROJECT_ID)

        # Act
        rows, _, _ = await self.filter_set(CampaignFilterParams(limit=2), statement).select()

        # Assert
        self.assertTrue(all(isinstance(row, CampaignModel) for row in rows))
        self.assertEqual(numbers(rows), [7, 6])

    async def test_row_without_the_keyset_field_is_refused(self):
        # Arrange
        statement = select(CampaignModel.campaign_id, CampaignModel.name).where(CampaignModel.project_id == PROJECT_ID)

        # Act & Assert
        with self.assertRaisesRegex(ValueError, "Keyset field 'created_at' is not present in the selected row"):
            await self.filter_set(CampaignFilterParams(limit=3), statement).select()

    async def test_cursor_of_another_ordering_is_refused(self):
        # Arrange
        _, next_cursor, _ = await self.filter_set(CampaignFilterParams(limit=3)).select()

        # Act & Assert
        with self.assertRaisesRegex(ValueError, 'Cannot decode cursor'):
            await self.filter_set(CampaignFilterParams(limit=3, ordering='name', cursor=next_cursor)).select()

        with self.assertRaisesRegex(ValueError, 'Cannot decode cursor'):
            await self.filter_set(CampaignFilterParams(limit=3, cursor='garbage')).select()

    async def test_cursor_with_broken_values_is_refused(self):
        # Arrange: a cursor of this key whose tokens are not a moment and not a UUID
        _, next_cursor, _ = await self.filter_set(CampaignFilterParams(limit=3)).select()
        direction, fingerprint, moment, identifier = str(next_cursor).split('.')

        # Act & Assert
        for cursor in (
            f'{direction}.{fingerprint}.yesterday.{identifier}',
            f'{direction}.{fingerprint}.{moment}.not-a-uuid',
            f'{direction}.{fingerprint}.{"9" * 40}.{identifier}',
        ):
            with self.assertRaisesRegex(ValueError, 'Cannot decode cursor'):
                await self.filter_set(CampaignFilterParams(limit=3, cursor=cursor)).select()

    async def test_ordering_outside_the_contract_is_refused(self):
        # Act & Assert
        with self.assertRaisesRegex(ValueError, "Ordering 'budget' is not one of"):
            await self.filter_set(CampaignFilterParams(ordering='budget')).select()

    async def test_composite_primary_key_is_refused(self):
        # Arrange
        filter_set = FilterSet(
            session=self.session, model=MembershipModel, base_statement=select(MembershipModel), params=FilterParams()
        )

        # Act & Assert
        with self.assertRaisesRegex(ValueError, 'Keyset paging requires a single-column primary key on MembershipModel'):
            await filter_set.select()


class TestCount(FilterSetTestCase):
    async def test_count_applies_the_base_statement_filters_and_search(self):
        # Act & Assert
        self.assertEqual(await self.filter_set(CampaignFilterParams()).count(), 7)
        self.assertEqual(await self.filter_set(CampaignFilterParams(state='live')).count(), 3)
        self.assertEqual(await self.filter_set(CampaignFilterParams(state='live', search='campaign.4')).count(), 1)
        self.assertEqual(await self.filter_set(CampaignFilterParams(state='archived')).count(), 0)

    async def test_count_ignores_the_range(self):
        # Arrange
        _, next_cursor, _ = await self.filter_set(CampaignFilterParams(limit=3)).select()

        # Act & Assert
        self.assertEqual(await self.filter_set(CampaignFilterParams(limit=3, page=2, cursor=next_cursor)).count(), 7)

    async def test_count_of_a_sqlalchemy_select(self):
        # Arrange
        statement = sqlalchemy.select(CampaignModel).where(CampaignModel.project_id == PROJECT_ID)

        # Act & Assert
        self.assertEqual(await self.filter_set(CampaignFilterParams(state__isnull=True), statement).count(), 2)


class TestUpdateByFilters(FilterSetTestCase):
    def update_set(self, params: FilterParams) -> FilterSet:
        return self.filter_set(params, update(CampaignModel).where(col(CampaignModel.project_id) == PROJECT_ID))

    async def test_update_needs_a_value(self):
        # Act & Assert
        with self.assertRaisesRegex(ValueError, 'At least one update value must be provided'):
            await self.update_set(CampaignFilterParams()).update_by_filters(CampaignUpdateParams())

    async def test_everything_matching_is_updated_in_one_statement(self):
        # Act
        result = await self.update_set(CampaignFilterParams(state__isnull=True)).update_by_filters(
            CampaignUpdateParams(state='archived')
        )

        # Assert: the other project's campaign 8 is left alone
        self.assertEqual(result, (2, None))
        self.assertEqual(
            await self.states(),
            {1: 'draft', 2: 'live', 3: 'archived', 4: 'live', 5: 'draft', 6: 'archived', 7: 'live', 8: 'live'},
        )

    async def test_nothing_matching_updates_nothing(self):
        # Act & Assert
        self.assertEqual(
            await self.update_set(CampaignFilterParams(state='archived')).update_by_filters(CampaignUpdateParams(budget=1)),
            (0, None),
        )

    async def test_updated_at_is_set_for_a_model_that_has_it(self):
        # Act
        with patch('ddsqlmodel.filters.filter_set.utc_now', return_value=MOMENT):
            await self.update_set(CampaignFilterParams(state='draft')).update_by_filters(CampaignUpdateParams(budget=1))

        # Assert
        rows = (await self.session.exec(select(CampaignModel.campaign_id, CampaignModel.updated_at))).all()
        updated = {row.campaign_id.int for row in rows if row.updated_at == MOMENT.replace(tzinfo=None)}
        self.assertEqual(updated, {1, 5})

    async def test_explicit_updated_at_wins(self):
        # Arrange
        explicit = MOMENT - timedelta(days=1)

        # Act
        with patch('ddsqlmodel.filters.filter_set.utc_now', return_value=MOMENT):
            await self.update_set(CampaignFilterParams(state='draft')).update_by_filters(
                CampaignUpdateParams(budget=1, updated_at=explicit)
            )

        # Assert
        rows = (await self.session.exec(select(CampaignModel.campaign_id, CampaignModel.updated_at))).all()
        self.assertEqual({row.campaign_id.int for row in rows if row.updated_at == explicit.replace(tzinfo=None)}, {1, 5})

    async def test_model_without_updated_at_gets_none(self):
        # Arrange
        class EventUpdateParams(UpdateParams):
            email: str | None = None

        self.session.add(EventModel(event_id=1, campaign_id=campaign_id(1), kind='open'))
        await self.session.commit()
        filter_set = FilterSet(session=self.session, model=EventModel, base_statement=update(EventModel), params=FilterParams())

        # Act
        result = await filter_set.update_by_filters(EventUpdateParams(email='a@b.c'))

        # Assert
        self.assertEqual(result, (1, None))
        self.assertNotIn('updated_at', self.session.last_sql)

    async def test_limit_updates_one_batch_and_returns_the_cursor_to_continue(self):
        # Arrange
        update_params = CampaignUpdateParams(state='archived')

        # Act
        first = await self.update_set(CampaignFilterParams(limit=3)).update_by_filters(update_params)
        after_first = await self.states()
        second = await self.update_set(CampaignFilterParams(limit=3, cursor=first[1])).update_by_filters(update_params)
        third = await self.update_set(CampaignFilterParams(limit=3, cursor=second[1])).update_by_filters(update_params)
        fourth = await self.update_set(CampaignFilterParams(limit=3, cursor=third[1])).update_by_filters(update_params)

        # Assert: the batches are the pages `select` would return
        self.assertEqual((first[0], second[0], third[0]), (3, 3, 1))
        self.assertEqual({number for number, state in after_first.items() if state == 'archived'}, {7, 6, 5})
        self.assertEqual(fourth, (0, None))
        self.assertEqual(
            {number for number, state in (await self.states()).items() if state == 'archived'}, {1, 2, 3, 4, 5, 6, 7}
        )

    async def test_batch_cursor_is_the_next_cursor_of_the_same_page(self):
        # Arrange
        _, next_cursor, _ = await self.filter_set(CampaignFilterParams(limit=3, state__ne='draft')).select()

        # Act
        updated, cursor = await self.update_set(CampaignFilterParams(limit=3, state__ne='draft')).update_by_filters(
            CampaignUpdateParams(budget=0)
        )

        # Assert
        self.assertEqual((updated, cursor), (3, next_cursor))

    async def test_batch_locks_its_rows_and_skips_the_locked_ones(self):
        # Act
        await self.update_set(CampaignFilterParams(limit=3)).update_by_filters(CampaignUpdateParams(state='archived'))

        # Assert
        sql = self.session.last_sql
        self.assertIn(
            'WITH batch AS (SELECT campaign_model.created_at AS created_at, campaign_model.campaign_id AS campaign_id', sql
        )
        self.assertIn(
            'FROM campaign_model WHERE campaign_model.project_id = %(project_id_1)s '
            'ORDER BY campaign_model.created_at DESC, campaign_model.campaign_id DESC '
            'LIMIT %(param_1)s FOR UPDATE SKIP LOCKED)',
            sql,
        )
        self.assertIn('AND campaign_model.campaign_id = batch.campaign_id', sql)
        self.assertIn('RETURNING campaign_model.created_at, campaign_model.campaign_id', sql)

    async def test_limited_update_walks_forward_only(self):
        # Arrange
        _, next_cursor, _ = await self.filter_set(CampaignFilterParams(limit=3)).select()
        _, _, prev_cursor = await self.filter_set(CampaignFilterParams(limit=3, cursor=next_cursor)).select()

        # Act & Assert
        with self.assertRaisesRegex(ValueError, 'A limited update walks forward only'):
            await self.update_set(CampaignFilterParams(limit=3, cursor=prev_cursor)).update_by_filters(
                CampaignUpdateParams(state='archived')
            )
