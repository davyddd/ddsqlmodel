from enum import StrEnum

LOOKUP_SEPARATOR = '__'


class Lookup(StrEnum):
    """
    What a filter field does with its value; the member's value is the suffix of the field, `<field>__<lookup>`
    (`EXACT` is the bare field).
    """

    EXACT = 'exact'
    IEXACT = 'iexact'
    NE = 'ne'
    IN = 'in'
    NOT_IN = 'not_in'
    ISNULL = 'isnull'
    LT = 'lt'
    LTE = 'lte'
    GT = 'gt'
    GTE = 'gte'
    CONTAINS = 'contains'
    ICONTAINS = 'icontains'
    STARTSWITH = 'startswith'
    ISTARTSWITH = 'istartswith'
    ENDSWITH = 'endswith'
    IENDSWITH = 'iendswith'


# Lookups that take a list of values, and the one that takes a flag instead of a value
LIST_LOOKUPS = frozenset({Lookup.IN, Lookup.NOT_IN})
FLAG_LOOKUPS = frozenset({Lookup.ISNULL})


class SearchType(StrEnum):
    ILIKE = 'ilike'
    EXACT = 'exact'


class FieldLookups:
    """
    Annotated marker declaring which lookups a filter field allows:

        class CampaignFilters(BaseModel):
            campaign_id: Annotated[CampaignId | None, FieldLookups(Lookup.IN)] = None
            email: Annotated[str | None, FieldLookups(Lookup.EXACT, Lookup.ISNULL)] = None

    `FilterParams.build` expands each declared lookup into its own field (`campaign_id__in: list[CampaignId] | None`,
    `email__isnull: bool | None`, `purchased_at__lt: datetime | None`, ...). Fields without the marker allow EXACT
    only. List values are accepted only through the IN and NOT_IN lookups, never on the bare field.
    """

    def __init__(self, *lookups: Lookup) -> None:
        if not lookups:
            raise ValueError('At least one lookup must be declared')
        self.lookups = tuple(lookups)


__all__ = ('FLAG_LOOKUPS', 'LIST_LOOKUPS', 'LOOKUP_SEPARATOR', 'FieldLookups', 'Lookup', 'SearchType')
