from typing import Any, ClassVar, Generic, Self, TypeVar, cast

from ddutils.convertors import convert_camel_case_to_snake_case
from pydantic import BaseModel
from sqlalchemy.orm import declared_attr
from sqlmodel import MetaData, SQLModel
from sqlmodel.main import SQLModelMetaclass

EntityT = TypeVar('EntityT', bound=BaseModel)

# https://alembic.sqlalchemy.org/en/latest/naming.html
NAMING_CONVENTION = {
    'all_column_names': lambda constraint, _table: '_'.join([column.name for column in constraint.columns.values()]),
    'ix': 'ix__%(table_name)s__%(all_column_names)s',
    'uq': 'uq__%(table_name)s__%(all_column_names)s',
    'ck': 'ck__%(table_name)s__%(constraint_name)s',
    'fk': 'fk__%(table_name)s__%(all_column_names)s__%(referred_table_name)s',
    'pk': 'pk__%(table_name)s',
}


metadata = MetaData(naming_convention=NAMING_CONVENTION)  # type: ignore


class BaseSQLModelMeta(SQLModelMetaclass):
    def __new__(cls, name: str, bases: tuple[type, ...], namespace: dict[str, Any], **kwargs: Any) -> Any:
        new_cls = super().__new__(cls, name, bases, namespace, **kwargs)
        if kwargs.get('table') and not hasattr(new_cls, '_entity_class'):
            raise TypeError(f'{name} must specify entity type: class {name}(BaseSQLModel[YourEntity], table=True)')
        return new_cls


class BaseSQLModel(SQLModel, Generic[EntityT], metaclass=BaseSQLModelMeta):
    """
    Base of the table models, bound to the entity a row is read into: `class ProfileModel(BaseSQLModel[Profile],
    table=True)`. The table is named after the class in snake case, every constraint and index after
    `NAMING_CONVENTION`, and all models share `metadata` (what Alembic's `target_metadata` takes).

    `to_entity` and `from_entity` map a row to its entity and back by field name; override them when the mapping
    is not one to one.
    """

    metadata = metadata

    _entity_class: ClassVar[type[BaseModel]]

    @declared_attr  # type: ignore
    def __tablename__(cls) -> str:
        return convert_camel_case_to_snake_case(cls.__name__)

    def __class_getitem__(cls, params: type[Any] | tuple[type[Any], ...]) -> Any:  # type: ignore[invalid-method-override]
        result = super().__class_getitem__(params)
        if not isinstance(params, TypeVar):
            result._entity_class = params
        return result

    def to_entity(self, **extra_fields: Any) -> EntityT:
        """
        Entity from the model row; `extra_fields` carries entity fields that are not model columns (e.g. computed
        SELECT expressions like a derived `state`).
        """
        data = {field: getattr(self, field) for field in self._entity_class.model_fields if hasattr(self, field)}
        return cast('EntityT', self._entity_class(**{**data, **extra_fields}))

    @classmethod
    def from_entity(cls, entity: EntityT) -> Self:
        return cls.model_validate(entity.model_dump(mode='json'))


__all__ = ('NAMING_CONVENTION', 'BaseSQLModel', 'metadata')
