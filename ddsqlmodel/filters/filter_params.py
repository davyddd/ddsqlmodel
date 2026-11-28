from typing import Any, ClassVar

from ddutils.annotation_helpers import get_annotation_name, get_annotation_without_optional
from pydantic import BaseModel, ConfigDict, create_model

from ddsqlmodel.filters.lookups import FLAG_LOOKUPS, LIST_LOOKUPS, LOOKUP_SEPARATOR, FieldLookups, Lookup, SearchType

DEFAULT_LIMIT = 20

# Instance fields of the query itself, not filter columns (see `values`).
QUERY_FIELDS = frozenset({'ordering', 'search', 'limit', 'page', 'cursor'})


class FilterParams(BaseModel):
    """
    Data-access query contract of a model: what can be filtered (and with which lookups), ordered by, searched on,
    plus the range. One subclass per model, built with `build` and located next to the repository that consumes it.

    `FilterSet` applies instances to SELECT/UPDATE statements. HTTP list endpoints wrap the same contract into a
    `QueryParams` (see `ddsqlmodel.pagination`) and project it back via `QueryParams.filter_params`.

    An instance can be changed in place, and what is assigned is validated: a loop over the pages of a list keeps
    one object and moves its cursor, `params.cursor = next_cursor`.
    """

    model_config = ConfigDict(validate_assignment=True)

    ordering_fields: ClassVar[tuple[str, ...]] = ()
    default_ordering: ClassVar[str | None] = None
    search_fields: ClassVar[dict[str, SearchType]] = {}

    ordering: str | None = None
    search: str | None = None
    limit: int | None = None
    page: int = 1
    # Opaque keyset cursor (see `FilterSet.select`); its composite key is always the effective ordering plus the
    # model's primary key as tiebreaker.
    cursor: str | None = None

    @classmethod
    def build(
        cls,
        name: str,
        filters: type[BaseModel] | None = None,
        ordering_fields: tuple[str, ...] | None = None,
        default_ordering: str | None = None,
        search_fields: dict[str, SearchType] | None = None,
    ) -> type['FilterParams']:  # noqa: UP037 # quoted so ty treats the dynamic model type as unknown
        if ordering_fields:
            if not default_ordering:
                raise ValueError('default_ordering is required when ordering_fields is provided')
            if default_ordering.lstrip('-') not in ordering_fields:
                raise ValueError(f"default_ordering '{default_ordering}' must be one of {ordering_fields}")

        field_definitions: dict[str, Any] = {
            'ordering_fields': (ClassVar[tuple[str, ...]], tuple(ordering_fields or ())),
            'default_ordering': (ClassVar[str | None], default_ordering),
            'search_fields': (ClassVar[dict[str, SearchType]], search_fields or {}),
            'ordering': (str | None, default_ordering),
        }
        if filters:
            for field_name, field_info in filters.model_fields.items():
                field_definitions.update(_expand_lookups(field_name, field_info))
        return create_model(name, __base__=cls, **field_definitions)

    @property
    def page_size(self) -> int:
        return self.limit or DEFAULT_LIMIT

    @property
    def offset(self) -> int:
        return (self.page - 1) * self.page_size

    @property
    def values(self) -> dict[str, Any]:
        """Non-empty filter fields only (query fields like ordering/search excluded)."""
        return {field_name: value for field_name, value in self if field_name not in QUERY_FIELDS and value is not None}


def _expand_lookups(field_name: str, field_info: Any) -> dict[str, Any]:
    """
    One field per declared lookup. EXACT keeps the field as declared. IN and NOT_IN become `<field>__in` and
    `<field>__not_in` of `list[...]`, ISNULL becomes `<field>__isnull: bool`. Every other lookup keeps the
    declared type under `<field>__<lookup>`.
    """
    field_lookups = next((meta for meta in field_info.metadata if isinstance(meta, FieldLookups)), None)
    if field_lookups is None:
        return {field_name: (field_info.annotation, field_info.default)}

    definitions: dict[str, Any] = {}
    for lookup in field_lookups.lookups:
        if lookup is Lookup.EXACT:
            definitions[field_name] = (field_info.annotation, field_info.default)
        elif lookup in LIST_LOOKUPS:
            item_type = _item_type(field_name, field_info.annotation)
            definitions[f'{field_name}{LOOKUP_SEPARATOR}{lookup}'] = (list[item_type] | None, None)  # type: ignore[valid-type]
        elif lookup in FLAG_LOOKUPS:
            definitions[f'{field_name}{LOOKUP_SEPARATOR}{lookup}'] = (bool | None, None)
        else:
            definitions[f'{field_name}{LOOKUP_SEPARATOR}{lookup}'] = (field_info.annotation, None)
    return definitions


def _item_type(field_name: str, annotation: Any) -> Any:
    try:
        return get_annotation_without_optional(annotation)
    except TypeError:
        raise TypeError(
            f"Field '{field_name}' needs a single type for a list lookup, got {get_annotation_name(annotation)}"
        ) from None


__all__ = ('DEFAULT_LIMIT', 'QUERY_FIELDS', 'FilterParams')
