from unittest import TestCase
from uuid import UUID

from parameterized import parameterized
from sqlalchemy import BigInteger, Integer, Numeric, SmallInteger, String, Uuid, column

from ddsqlmodel.filters.conditions import build_lookup_condition, build_search_condition, get_python_type
from ddsqlmodel.filters.lookups import Lookup, SearchType
from tests.database import as_postgres
from tests.tables import CampaignModel

NAME = column('name', String)
BUDGET = column('budget', Integer)
CAMPAIGN_ID = column('campaign_id', Uuid)


class TestLookupCondition(TestCase):
    @parameterized.expand(
        [
            (Lookup.EXACT, 'a', 'name = %(name_1)s'),
            (Lookup.IEXACT, 'a', 'lower(name) = lower(%(lower_1)s)'),
            (Lookup.NE, 'a', 'name IS DISTINCT FROM %(name_1)s'),
            (Lookup.IN, ['a', 'b'], 'name IN (__[POSTCOMPILE_name_1])'),
            (Lookup.NOT_IN, ['a', 'b'], 'name IS NULL OR (name NOT IN (__[POSTCOMPILE_name_1]))'),
            (Lookup.ISNULL, True, 'name IS NULL'),
            (Lookup.ISNULL, False, 'name IS NOT NULL'),
            (Lookup.LT, 'a', 'name < %(name_1)s'),
            (Lookup.LTE, 'a', 'name <= %(name_1)s'),
            (Lookup.GT, 'a', 'name > %(name_1)s'),
            (Lookup.GTE, 'a', 'name >= %(name_1)s'),
            (Lookup.CONTAINS, 'a', "name LIKE '%%' || %(name_1)s || '%%' ESCAPE '/'"),
            (Lookup.ICONTAINS, 'a', "name ILIKE '%%' || %(name_1)s || '%%' ESCAPE '/'"),
            (Lookup.STARTSWITH, 'a', "name LIKE %(name_1)s || '%%' ESCAPE '/'"),
            (Lookup.ISTARTSWITH, 'a', "name ILIKE %(name_1)s || '%%' ESCAPE '/'"),
            (Lookup.ENDSWITH, 'a', "name LIKE '%%' || %(name_1)s ESCAPE '/'"),
            (Lookup.IENDSWITH, 'a', "name ILIKE '%%' || %(name_1)s ESCAPE '/'"),
        ]
    )
    def test_lookup_is_built_as(self, lookup, value, expected):
        # Act & Assert
        self.assertEqual(as_postgres(build_lookup_condition(NAME, lookup, value)), expected)

    def test_every_lookup_has_a_condition(self):
        # Act & Assert: a lookup without a branch of its own would fall through to equality
        for lookup in Lookup:
            value = ['a'] if lookup in {Lookup.IN, Lookup.NOT_IN} else 'a'
            sql = as_postgres(build_lookup_condition(NAME, lookup, value))
            self.assertEqual(sql == 'name = %(name_1)s', lookup is Lookup.EXACT, lookup)

    def test_substring_value_is_escaped(self):
        # Act
        condition = build_lookup_condition(NAME, Lookup.CONTAINS, '50%_off/')

        # Assert
        self.assertEqual(condition.compile().params, {'name_1': '50/%/_off//'})

    def test_list_on_equality_is_refused(self):
        # Act & Assert
        with self.assertRaisesRegex(ValueError, "List values are only allowed with the 'in' and 'not_in' lookups"):
            build_lookup_condition(NAME, Lookup.EXACT, ['a'])


class TestSearchCondition(TestCase):
    def test_columns_are_joined_with_or(self):
        # Act
        condition = build_search_condition([(NAME, SearchType.ILIKE), (BUDGET, SearchType.EXACT)], '30')

        # Assert
        self.assertEqual(as_postgres(condition), "(name ILIKE '%%' || %(name_1)s || '%%' ESCAPE '/') OR budget = %(budget_1)s")
        self.assertEqual(condition.compile().params, {'name_1': '30', 'budget_1': 30})

    def test_exact_casts_the_term_and_skips_a_column_that_cannot_take_it(self):
        # Act
        condition = build_search_condition([(CAMPAIGN_ID, SearchType.EXACT), (BUDGET, SearchType.EXACT)], str(UUID(int=4)))

        # Assert
        self.assertEqual(as_postgres(condition), 'campaign_id = %(campaign_id_1)s')
        self.assertEqual(condition.compile().params, {'campaign_id_1': UUID(int=4)})

    def test_term_no_column_can_take_matches_nothing(self):
        # Act & Assert
        self.assertEqual(as_postgres(build_search_condition([(BUDGET, SearchType.EXACT)], 'thirty')), 'false')
        self.assertEqual(as_postgres(build_search_condition([], 'thirty')), 'false')

    def test_exact_skips_a_number_out_of_the_range_of_the_column(self):
        # Act: the database would refuse the statement for a number an integer column cannot hold
        condition = build_search_condition([(BUDGET, SearchType.EXACT), (NAME, SearchType.ILIKE)], '79261234567')

        # Assert
        self.assertNotIn('budget', as_postgres(condition))
        self.assertEqual(condition.compile().params, {'name_1': '79261234567'})
        self.assertEqual(as_postgres(build_search_condition([(BUDGET, SearchType.EXACT)], '79261234567')), 'false')

    @parameterized.expand(
        [
            (SmallInteger, 32767, 32768),
            (Integer, 2147483647, 2147483648),
            (BigInteger, 9223372036854775807, 9223372036854775808),
        ]
    )
    def test_exact_takes_an_integer_up_to_the_edge_of_the_column_type(self, column_type, largest, too_large):
        # Arrange
        columns = [(column('c', column_type), SearchType.EXACT)]

        # Act & Assert
        for term, taken in ((largest, True), (-largest - 1, True), (too_large, False), (-too_large - 1, False)):
            self.assertEqual(as_postgres(build_search_condition(columns, str(term))) != 'false', taken, term)

    def test_exact_skips_a_decimal_column_given_no_number(self):
        # Act & Assert
        self.assertEqual(as_postgres(build_search_condition([(column('price', Numeric), SearchType.EXACT)], 'abc')), 'false')

    def test_unknown_search_type_is_refused(self):
        # Act & Assert
        with self.assertRaisesRegex(ValueError, "Search type 'regex' is not supported"):
            build_search_condition([(NAME, 'regex')], 'a')  # type: ignore[list-item]


class TestPythonType(TestCase):
    def test_plain_types(self):
        # Act & Assert
        self.assertIs(get_python_type(BUDGET), int)
        self.assertIs(get_python_type(CAMPAIGN_ID), UUID)

    def test_string_field_of_a_model_is_a_string(self):
        # Act & Assert: SQLModel wraps `str` in a `TypeDecorator`, which does not report the type itself
        self.assertIs(get_python_type(CampaignModel.name), str)
        self.assertIs(get_python_type(CampaignModel.state), str)
        self.assertIs(get_python_type(CampaignModel.campaign_id), UUID)
