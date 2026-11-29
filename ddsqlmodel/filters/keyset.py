import base64
from collections.abc import Callable, Sequence
from datetime import UTC, datetime
from hashlib import md5
from typing import Any, Self
from uuid import UUID

from sqlalchemy import inspect as sqlalchemy_inspect, tuple_

from ddsqlmodel.filters.conditions import get_python_type
from ddsqlmodel.filters.cursor import Direction, decode_cursor, encode_cursor
from ddsqlmodel.filters.filter_params import FilterParams

_MICROSECONDS = 1_000_000


def value_to_token(column: Any, value: Any) -> str:
    """
    Compact URL-safe token for a keyset value; `token_to_value` is the inverse and derives the type from the same
    column.
    """
    python_type = get_python_type(column)
    if issubclass(python_type, datetime):
        return str(int(value.timestamp() * _MICROSECONDS))
    if issubclass(python_type, UUID):
        return value.hex
    if issubclass(python_type, str):
        return base64.urlsafe_b64encode(str(value).encode()).decode().rstrip('=')
    return str(value)


def token_to_value(column: Any, token: str) -> Any:
    python_type = get_python_type(column)
    if issubclass(python_type, datetime):
        return datetime.fromtimestamp(int(token) / _MICROSECONDS, tz=UTC)
    if issubclass(python_type, UUID):
        return UUID(token)
    if issubclass(python_type, str):
        return base64.urlsafe_b64decode(token + '=' * (-len(token) % 4)).decode()
    return python_type(token)


def get_row_value(row: Any, field: str) -> Any:
    # A row is either a model instance / a Row with the column selected directly,
    # or a composite Row (entity + extra columns) — then the entity carries the field.
    if hasattr(row, field):
        return getattr(row, field)
    for item in row:
        if hasattr(item, field):
            return getattr(item, field)
    raise ValueError(f"Keyset field '{field}' is not present in the selected row")


class Keyset:
    """
    The key a list is paged by: the effective ordering plus the model's primary key as a unique tiebreaker
    (appended unless the ordering is the primary key itself). The tiebreaker runs in the ordering's direction, so
    the whole key scans one way and the anchor of a page is a single row-value comparison.

    It orders a statement and anchors it at a cursor (`apply`), reads a cursor into the values of its row
    (`decode_cursor`) and writes the cursor of a row (`encode_cursor`).
    """

    def __init__(self, fields: tuple[str, ...], columns: tuple[Any, ...], *, descending: bool) -> None:
        self.fields = fields
        self.columns = columns
        self.descending = descending

    @classmethod
    def build(cls, model: Any, params: FilterParams, resolve_column: Callable[[str], Any]) -> Self:
        default_ordering = type(params).default_ordering
        ordering = params.ordering or default_ordering
        ordering_fields = type(params).ordering_fields
        # Only what the contract names: an ordering field, or its default ordering. Any other column would be
        # sorted by and its values written into the cursors.
        if ordering and ordering != default_ordering and ordering.lstrip('-') not in ordering_fields:
            raise ValueError(f"Ordering '{ordering}' is not one of {ordering_fields}")
        primary_key = sqlalchemy_inspect(model).primary_key
        if len(primary_key) != 1:
            raise ValueError(f'Keyset paging requires a single-column primary key on {model.__name__}')

        fields = [ordering.lstrip('-')] if ordering else []
        if primary_key[0].name not in fields:
            fields.append(primary_key[0].name)
        return cls(
            fields=tuple(fields),
            columns=tuple(resolve_column(field) for field in fields),
            descending=bool(ordering) and ordering.startswith('-'),
        )

    @property
    def fingerprint(self) -> str:
        """Pins the key a cursor was built for: the fields and their direction."""
        signed_fields = (f'-{field}' if self.descending else field for field in self.fields)
        return md5(','.join(signed_fields).encode(), usedforsecurity=False).hexdigest()[:2]

    def scans_descending(self, backwards: bool) -> bool:
        """Whether the scan runs descending: a prev-cursor scans against the ordering."""
        return self.descending != backwards

    def apply(self, statement: Any, anchor: Sequence[Any] | None, backwards: bool) -> Any:
        """
        Order the statement by the key and start it strictly after the anchor in scan order. The anchor is one
        row-value comparison: Postgres turns it into a range condition on the index of the first key, so a page
        starts where the last one ended instead of filtering its way there from the beginning of the range.
        """
        descending = self.scans_descending(backwards)
        if anchor is not None:
            row = tuple_(*self.columns)
            statement = statement.where(row < tuple_(*anchor) if descending else row > tuple_(*anchor))
        return statement.order_by(*(column.desc() if descending else column.asc() for column in self.columns))

    def decode_cursor(self, cursor: str | None) -> tuple[list[Any] | None, bool]:
        """
        The key values of the row a cursor points at, and whether it is a prev-cursor. `ValueError` for a
        malformed cursor or one built for another key.
        """
        if cursor is None:
            return None, False
        tokens, direction = decode_cursor(cursor, self.fingerprint, len(self.fields))
        try:
            anchor = [token_to_value(column, token) for column, token in zip(self.columns, tokens, strict=True)]
        except (ValueError, TypeError, ArithmeticError):  # an OverflowError and `Decimal('abc')` are ArithmeticErrors
            raise ValueError('Cannot decode cursor') from None
        return anchor, direction == 'prev'

    def encode_cursor(self, row: Any, direction: Direction) -> str:
        tokens = [
            value_to_token(column, get_row_value(row, field)) for field, column in zip(self.fields, self.columns, strict=True)
        ]
        return encode_cursor(self.fingerprint, tokens, direction)

    def get_last_row(self, rows: Sequence[Any], backwards: bool) -> Any:
        """The row a scan would have reached last, for rows that come back in no promised order (RETURNING)."""
        pick = min if self.scans_descending(backwards) else max
        return pick(rows, key=lambda row: tuple(get_row_value(row, field) for field in self.fields))


__all__ = ('Keyset', 'get_row_value', 'token_to_value', 'value_to_token')
