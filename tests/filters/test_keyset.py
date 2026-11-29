from datetime import UTC, datetime
from decimal import Decimal
from types import SimpleNamespace
from unittest import TestCase
from uuid import UUID

from parameterized import parameterized
from sqlalchemy import DateTime, Integer, Numeric, String, Uuid, column
from sqlmodel import select

from ddsqlmodel.filters.filter_params import FilterParams
from ddsqlmodel.filters.keyset import Keyset, get_row_value, token_to_value, value_to_token
from tests.database import as_postgres
from tests.tables import CampaignModel, MembershipModel

CampaignFilterParams = FilterParams.build(
    'CampaignFilterParams', ordering_fields=('created_at', 'name', 'campaign_id'), default_ordering='-created_at'
)
MOMENT = datetime(2026, 11, 28, 12, 30, 15, 123457, tzinfo=UTC)
CAMPAIGN_ID = UUID(int=7)


def build(params: FilterParams) -> Keyset:
    return Keyset.build(CampaignModel, params, lambda field: getattr(CampaignModel, field))


class TestBuild(TestCase):
    def test_key_is_the_ordering_and_the_primary_key(self):
        # Act
        keyset = build(CampaignFilterParams())

        # Assert
        self.assertEqual((keyset.fields, keyset.descending), (('created_at', 'campaign_id'), True))
        self.assertEqual([column.key for column in keyset.columns], ['created_at', 'campaign_id'])

    def test_ordering_by_the_primary_key_is_the_whole_key(self):
        # Act
        keyset = build(CampaignFilterParams(ordering='campaign_id'))

        # Assert
        self.assertEqual((keyset.fields, keyset.descending), (('campaign_id',), False))

    def test_without_an_ordering_the_primary_key_is_the_key(self):
        # Act
        keyset = build(FilterParams())

        # Assert
        self.assertEqual((keyset.fields, keyset.descending), (('campaign_id',), False))

    def test_ordering_outside_the_contract_is_refused(self):
        # Act & Assert
        with self.assertRaisesRegex(ValueError, "Ordering '-budget' is not one of"):
            build(CampaignFilterParams(ordering='-budget'))

    def test_contract_without_ordering_fields_takes_no_ordering(self):
        # Act & Assert: any column could be named otherwise, and its values would end up in the cursors
        with self.assertRaisesRegex(ValueError, "Ordering 'budget' is not one of"):
            build(FilterParams(ordering='budget'))

    def test_default_ordering_needs_no_ordering_fields(self):
        # Arrange
        params_class = FilterParams.build('NewestFirst', default_ordering='-created_at')

        # Act
        keyset = build(params_class())

        # Assert
        self.assertEqual((keyset.fields, keyset.descending), (('created_at', 'campaign_id'), True))
        with self.assertRaisesRegex(ValueError, "Ordering 'created_at' is not one of"):
            build(params_class(ordering='created_at'))

    def test_composite_primary_key_is_refused(self):
        # Act & Assert
        with self.assertRaisesRegex(ValueError, 'Keyset paging requires a single-column primary key on MembershipModel'):
            Keyset.build(MembershipModel, FilterParams(), lambda field: getattr(MembershipModel, field))

    def test_fingerprint_tells_the_keys_and_the_directions_apart(self):
        # Act
        fingerprints = {
            build(CampaignFilterParams(ordering=ordering)).fingerprint
            for ordering in ('created_at', '-created_at', 'name', '-name', 'campaign_id')
        }

        # Assert
        self.assertEqual(len(fingerprints), 5)
        self.assertEqual(
            build(CampaignFilterParams()).fingerprint, build(CampaignFilterParams(ordering='-created_at')).fingerprint
        )


class TestApply(TestCase):
    @parameterized.expand(
        [
            ('-created_at', False, 'DESC', '<'),
            ('-created_at', True, 'ASC', '>'),
            ('created_at', False, 'ASC', '>'),
            ('created_at', True, 'DESC', '<'),
        ]
    )
    def test_statement_is_ordered_and_anchored_in_scan_order(self, ordering, backwards, direction, comparison):
        # Arrange
        keyset = build(CampaignFilterParams(ordering=ordering))

        # Act
        sql = as_postgres(keyset.apply(select(CampaignModel.name), [MOMENT, CAMPAIGN_ID], backwards))

        # Assert
        self.assertIn(
            f'WHERE (campaign_model.created_at, campaign_model.campaign_id) {comparison} (%(param_1)s, %(param_2)s) '
            f'ORDER BY campaign_model.created_at {direction}, campaign_model.campaign_id {direction}',
            sql,
        )

    def test_without_an_anchor_the_statement_is_only_ordered(self):
        # Act
        sql = as_postgres(build(CampaignFilterParams()).apply(select(CampaignModel.name), None, False))

        # Assert
        self.assertEqual(
            sql,
            'SELECT campaign_model.name FROM campaign_model '
            'ORDER BY campaign_model.created_at DESC, campaign_model.campaign_id DESC',
        )


class TestCursor(TestCase):
    def test_cursor_of_a_row_is_read_back_as_its_key_values(self):
        # Arrange
        keyset = build(CampaignFilterParams())
        row = SimpleNamespace(created_at=MOMENT, campaign_id=CAMPAIGN_ID)

        # Act
        next_cursor = keyset.encode_cursor(row, 'next')
        prev_cursor = keyset.encode_cursor(row, 'prev')

        # Assert
        self.assertEqual(next_cursor, f'n.{keyset.fingerprint}.1795869015123457.{CAMPAIGN_ID.hex}')
        self.assertEqual(keyset.decode_cursor(next_cursor), ([MOMENT, CAMPAIGN_ID], False))
        self.assertEqual(keyset.decode_cursor(prev_cursor), ([MOMENT, CAMPAIGN_ID], True))

    def test_no_cursor_is_no_anchor(self):
        # Act & Assert
        self.assertEqual(build(CampaignFilterParams()).decode_cursor(None), (None, False))

    def test_cursor_of_another_key_is_refused(self):
        # Arrange
        cursor = build(CampaignFilterParams(ordering='name')).encode_cursor(
            SimpleNamespace(name='welcome', campaign_id=CAMPAIGN_ID), 'next'
        )

        # Act & Assert
        with self.assertRaisesRegex(ValueError, 'Cannot decode cursor'):
            build(CampaignFilterParams()).decode_cursor(cursor)

    @parameterized.expand([('moment', 'yesterday', CAMPAIGN_ID.hex), ('identifier', '1795869015123457', 'not-a-uuid')])
    def test_cursor_with_a_broken_value_is_refused(self, _name, moment, identifier):
        # Arrange
        keyset = build(CampaignFilterParams())

        # Act & Assert
        with self.assertRaisesRegex(ValueError, 'Cannot decode cursor'):
            keyset.decode_cursor(f'n.{keyset.fingerprint}.{moment}.{identifier}')

    def test_last_row_is_picked_by_the_key_in_scan_order(self):
        # Arrange
        keyset = build(CampaignFilterParams())
        rows = [
            SimpleNamespace(created_at=MOMENT, campaign_id=UUID(int=2)),
            SimpleNamespace(created_at=MOMENT, campaign_id=UUID(int=1)),
            SimpleNamespace(created_at=MOMENT.replace(year=2027), campaign_id=UUID(int=3)),
        ]

        # Act & Assert: descending, the smallest key is reached last
        self.assertIs(keyset.get_last_row(rows, backwards=False), rows[1])
        self.assertIs(keyset.get_last_row(rows, backwards=True), rows[2])


class TestTokens(TestCase):
    @parameterized.expand(
        [
            ('moment', column('c', DateTime(timezone=True)), MOMENT, '1795869015123457'),
            ('uuid', column('c', Uuid), CAMPAIGN_ID, '00000000000000000000000000000007'),
            ('string', column('c', String), 'a.b c/d', 'YS5iIGMvZA'),
            ('integer', column('c', Integer), 42, '42'),
            ('decimal', column('c', Numeric), Decimal('10.50'), '10.50'),
        ]
    )
    def test_value_becomes_a_token_and_back(self, _name, key_column, value, token):
        # Act & Assert
        self.assertEqual(value_to_token(key_column, value), token)
        self.assertEqual(token_to_value(key_column, token), value)

    def test_token_that_is_no_decimal_is_refused(self):
        # Arrange: `Decimal('abc')` raises an ArithmeticError, not a ValueError
        keyset = Keyset(fields=('c',), columns=(column('c', Numeric),), descending=False)

        # Act & Assert
        with self.assertRaisesRegex(ValueError, 'Cannot decode cursor'):
            keyset.decode_cursor(f'n.{keyset.fingerprint}.abc')

    def test_token_of_a_string_holds_no_separator(self):
        # Act & Assert
        self.assertNotIn('.', value_to_token(CampaignModel.name, 'a.b.c'))
        self.assertEqual(token_to_value(CampaignModel.name, value_to_token(CampaignModel.name, 'a.b.c')), 'a.b.c')


class TestRowValue(TestCase):
    def test_value_is_read_off_the_row_or_off_the_model_inside_it(self):
        # Arrange
        model = SimpleNamespace(campaign_id=CAMPAIGN_ID)

        # Act & Assert
        self.assertEqual(get_row_value(model, 'campaign_id'), CAMPAIGN_ID)
        self.assertEqual(get_row_value((model, True), 'campaign_id'), CAMPAIGN_ID)

    def test_missing_field_is_refused(self):
        # Act & Assert
        with self.assertRaisesRegex(ValueError, "Keyset field 'created_at' is not present in the selected row"):
            get_row_value((SimpleNamespace(campaign_id=CAMPAIGN_ID), True), 'created_at')
