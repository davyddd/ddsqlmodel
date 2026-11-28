from unittest import TestCase

from ddsqlmodel.filters.lookups import LOOKUP_SEPARATOR, FieldLookups, Lookup, SearchType


class TestLookups(TestCase):
    def test_field_lookups_keeps_the_declared_lookups(self):
        # Act
        field_lookups = FieldLookups(Lookup.EXACT, Lookup.IN)

        # Assert
        self.assertEqual(field_lookups.lookups, (Lookup.EXACT, Lookup.IN))

    def test_field_lookups_requires_a_lookup(self):
        # Act & Assert
        with self.assertRaisesRegex(ValueError, 'At least one lookup must be declared'):
            FieldLookups()

    def test_lookups_are_the_suffixes_of_the_filter_fields(self):
        # Act & Assert
        self.assertEqual(LOOKUP_SEPARATOR, '__')
        self.assertEqual(
            [str(lookup) for lookup in Lookup],
            [
                'exact',
                'iexact',
                'ne',
                'in',
                'not_in',
                'isnull',
                'lt',
                'lte',
                'gt',
                'gte',
                'contains',
                'icontains',
                'startswith',
                'istartswith',
                'endswith',
                'iendswith',
            ],
        )
        self.assertEqual([str(search_type) for search_type in SearchType], ['ilike', 'exact'])
