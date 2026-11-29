import operator
from collections.abc import Iterable
from typing import Any

from sqlalchemy import BigInteger, Integer, SmallInteger, TypeDecorator, false, func, or_

from ddsqlmodel.filters.lookups import Lookup, SearchType

_COMPARISONS = {Lookup.LT: operator.lt, Lookup.LTE: operator.le, Lookup.GT: operator.gt, Lookup.GTE: operator.ge}
# The name of the column method per substring lookup; the value is matched literally (`autoescape`)
_SUBSTRINGS = {
    Lookup.CONTAINS: 'contains',
    Lookup.ICONTAINS: 'icontains',
    Lookup.STARTSWITH: 'startswith',
    Lookup.ISTARTSWITH: 'istartswith',
    Lookup.ENDSWITH: 'endswith',
    Lookup.IENDSWITH: 'iendswith',
}


def get_python_type(column: Any) -> type:
    """
    The Python type of the values of a column. A `TypeDecorator` (SQLModel's `AutoString`, the type of a `str`
    field, is one) does not report it, so the type it wraps is asked.
    """
    return _get_column_type(column).python_type


def _get_column_type(column: Any) -> Any:
    column_type = column.type
    if isinstance(column_type, TypeDecorator):
        column_type = column_type.impl_instance
    return column_type


def build_lookup_condition(column: Any, lookup: Lookup, value: Any) -> Any:
    """
    The condition of one filter field. ISNULL takes a flag: `True` is IS NULL, `False` is IS NOT NULL. NE and
    NOT_IN count a row with no value as different too, as Python does: a plain `<>` or `NOT IN` would drop it.
    The substring lookups match the value literally, `%` and `_` included.
    """
    if lookup is Lookup.ISNULL:
        return column.is_(None) if value else column.is_not(None)
    if lookup is Lookup.IN:
        return column.in_(value)
    if lookup is Lookup.NOT_IN:
        return or_(column.is_(None), column.not_in(value))
    if lookup is Lookup.NE:
        return column.is_distinct_from(value)
    if lookup is Lookup.IEXACT:
        return func.lower(column) == func.lower(value)
    if lookup in _COMPARISONS:
        return _COMPARISONS[lookup](column, value)
    if lookup in _SUBSTRINGS:
        return getattr(column, _SUBSTRINGS[lookup])(value, autoescape=True)
    if isinstance(value, list):
        raise ValueError("List values are only allowed with the 'in' and 'not_in' lookups")
    return column == value


def build_search_condition(columns: Iterable[tuple[Any, SearchType]], term: str) -> Any:
    """
    One term against every search column, joined with OR. ILIKE is a case-insensitive substring, matched
    literally. EXACT casts the term to the column type (a UUID, an integer); a column that cannot take the term,
    a number out of its range included, is skipped, and a term no column can take matches nothing.
    """
    conditions = []
    for column, search_type in columns:
        if search_type is SearchType.ILIKE:
            conditions.append(column.icontains(term, autoescape=True))
        elif search_type is SearchType.EXACT:
            try:
                value = get_python_type(column)(term)
            except (ValueError, TypeError, ArithmeticError):  # `Decimal('abc')` raises an ArithmeticError
                continue
            if _fits_column(column, value):
                conditions.append(column == value)
        else:
            raise ValueError(f"Search type '{search_type}' is not supported")
    return or_(*conditions) if conditions else false()


def _fits_column(column: Any, value: Any) -> bool:
    """
    Whether a search term cast to the column type can be compared with the column. An integer outside the range
    of the column's type cannot: the database refuses the whole statement instead of finding no row.
    """
    column_type = _get_column_type(column)
    if not isinstance(column_type, Integer):
        return True
    bits = 16 if isinstance(column_type, SmallInteger) else 64 if isinstance(column_type, BigInteger) else 32
    return -(2 ** (bits - 1)) <= value < 2 ** (bits - 1)


__all__ = ('build_lookup_condition', 'build_search_condition', 'get_python_type')
