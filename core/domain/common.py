from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Generic, TypeVar

T = TypeVar("T")


@dataclass(frozen=True)
class Error:
    """
    Универсальная ошибка доменного/прикладного слоя.
    """
    code: str
    message: str
    details: dict[str, Any] = field(default_factory=dict)


@dataclass
class Result(Generic[T]):
    """
    Результат операции.

    Используется вместо исключений для ожидаемых бизнес-ошибок:
    - not found;
    - invalid transition;
    - access denied;
    - validation error.
    """
    ok: bool
    value: T | None = None
    error: Error | None = None

    @classmethod
    def success(cls, value: T) -> "Result[T]":
        return cls(ok=True, value=value, error=None)

    @classmethod
    def failure(cls, error: Error) -> "Result[T]":
        return cls(ok=False, value=None, error=error)

    @property
    def is_error(self) -> bool:
        return not self.ok