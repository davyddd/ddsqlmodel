from collections.abc import Sequence
from typing import Any

from ddutils.datetime_helpers import utc_now
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import ScalarResult
from sqlmodel import SQLModel, func, select
from sqlmodel.ext.asyncio.session import AsyncSession

from ddsqlmodel.filters.conditions import build_lookup_condition, build_search_condition
from ddsqlmodel.filters.filter_params import FilterParams
from ddsqlmodel.filters.keyset import Keyset
from ddsqlmodel.filters.lookups import LOOKUP_SEPARATOR, Lookup
from ddsqlmodel.filters.update_params import UpdateParams
from ddsqlmodel.models.mixins.dates import UpdatedDateMixin


class FilterSet(BaseModel):
    """
    Executes a `FilterParams` contract against the database.

    `select()` returns the page objects together with both boundary cursors, `count()` returns the number of
    matching rows, `update_by_filters()` applies an `UpdateParams` contract. The statements are built from the
    base statement: the filters (`ddsqlmodel.filters.conditions`), the search, and the keyset paging
    (`ddsqlmodel.filters.keyset`) whose key is always the effective ordering plus the model's primary key.
    """

    model_config = ConfigDict(arbitrary_types_allowed=True)

    session: AsyncSession
    model: type[SQLModel]
    base_statement: Any
    params: FilterParams
    extra_columns: dict[str, Any] = Field(default_factory=dict)

    def _resolve_column(self, field_name: str) -> Any:
        return self.extra_columns[field_name] if field_name in self.extra_columns else getattr(self.model, field_name)

    def _apply_filters(self, statement: Any) -> Any:
        # Filter fields are `<column>` or `<column>__<lookup>`, see `FilterParams`
        for field_name, value in self.params.values.items():
            column_name, _, lookup_name = field_name.partition(LOOKUP_SEPARATOR)
            column = self._resolve_column(column_name)
            statement = statement.where(build_lookup_condition(column, Lookup(lookup_name or Lookup.EXACT), value))
        return statement

    def _apply_search(self, statement: Any) -> Any:
        search_fields = type(self.params).search_fields
        if not self.params.search or not search_fields:
            return statement
        columns = [(getattr(self.model, field_name), search_type) for field_name, search_type in search_fields.items()]
        return statement.where(build_search_condition(columns, self.params.search))

    def _build_keyset(self) -> Keyset:
        return Keyset.build(self.model, self.params, self._resolve_column)

    async def _exec(self, statement: Any) -> Any:
        # SQLModel's session deprecates `execute`. Its `exec` returns the same result, except for a single-entity
        # `sqlmodel.select`, which it hands back as scalars already.
        return await self.session.exec(statement)

    async def select(self) -> tuple[Sequence[Any], str | None, str | None]:
        """
        One page of objects plus both boundary cursors.

        With `params.cursor` the page is anchored by the fast keyset path (a prev-cursor scans in reverse and is
        flipped back); without one it falls back to `OFFSET (page - 1) * page_size`. One extra row is over-fetched:
        it signals continuation on the scan side, the other side is implied by how we got here (a cursor, or a jump
        past page 1). Returns model instances when a single entity is selected, raw rows otherwise.
        """
        keyset = self._build_keyset()
        anchor, backwards = keyset.decode_cursor(self.params.cursor)
        page_size = self.params.page_size

        statement = self._apply_search(self._apply_filters(self.base_statement))
        statement = keyset.apply(statement, anchor, backwards)
        if anchor is None and self.params.page > 1:
            statement = statement.offset(self.params.offset)
        statement = statement.limit(page_size + 1)

        result = await self._exec(statement)
        single_entity = len(statement.column_descriptions) == 1
        if isinstance(result, ScalarResult):
            rows = list(result.all())
        else:
            rows = list(result.scalars().all() if single_entity else result.all())

        overflow = len(rows) > page_size
        rows = rows[:page_size]
        if backwards:
            rows.reverse()
        if not rows:
            return rows, None, None

        next_exists = True if backwards else overflow
        prev_exists = overflow if backwards else (anchor is not None or self.params.page > 1)
        next_cursor = keyset.encode_cursor(rows[-1], 'next') if next_exists else None
        prev_cursor = keyset.encode_cursor(rows[0], 'prev') if prev_exists else None
        return rows, next_cursor, prev_cursor

    async def count(self) -> int:
        statement = self.base_statement.with_only_columns(func.count())
        statement = self._apply_search(self._apply_filters(statement))
        result = await self._exec(statement)
        return (result.one() if isinstance(result, ScalarResult) else result.scalar()) or 0

    async def update_by_filters(self, update_params: UpdateParams) -> tuple[int, str | None]:
        """
        UPDATE from an Update base_statement: SET from the `UpdateParams` contract, WHERE from the filter fields of
        `params` (same logic as `select`). Returns the rows updated and a cursor.

        With `params.limit` the update is one batch: the `limit` rows that `select` would page first, in the keyset
        order and strictly after `params.cursor`, locked with SKIP LOCKED and updated in place. The cursor returned
        is the one `select` would call `next_cursor`: it points past the last row updated, so the caller loops with
        it, each batch in a transaction of its own, until the update reports no rows. That is how a mass update
        runs without holding one transaction over the whole table. A prev-cursor is refused.

        Without `params.limit` everything matching is updated in one statement and the cursor is None.
        """
        values = update_params.values
        if not values:
            raise ValueError('At least one update value must be provided')
        if issubclass(self.model, UpdatedDateMixin):
            values.setdefault('updated_at', utc_now())

        if self.params.limit is None:
            result = await self._exec(self._apply_filters(self.base_statement.values(**values)))
            return result.rowcount, None

        keyset = self._build_keyset()
        anchor, backwards = keyset.decode_cursor(self.params.cursor)
        if backwards:
            raise ValueError('A limited update walks forward only')

        # The batch is picked under the WHERE of the base statement too: picked from the whole table, it would
        # count rows the UPDATE then leaves alone, and come back short or empty while matching rows remain.
        batch_select = select(*keyset.columns)
        if self.base_statement.whereclause is not None:
            batch_select = batch_select.where(self.base_statement.whereclause)
        batch = (
            keyset.apply(self._apply_filters(batch_select), anchor, backwards)
            .limit(self.params.limit)
            .with_for_update(skip_locked=True)
            .cte('batch')
        )
        # The primary key closes the key (see `Keyset`), and the batch carries it under its name
        primary_key, primary_key_name = keyset.columns[-1], keyset.fields[-1]
        statement = (
            self.base_statement.where(primary_key == batch.c[primary_key_name]).values(**values).returning(*keyset.columns)
        )

        rows = (await self._exec(statement)).all()
        if not rows:
            return 0, None
        return len(rows), keyset.encode_cursor(keyset.get_last_row(rows, backwards), 'next')


__all__ = ('FilterSet',)
