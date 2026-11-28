"""存储契约：Web、CLI 和测试都只依赖这组方法。"""
from __future__ import annotations

from typing import Any, Protocol


class Store(Protocol):
    def save(self, kind: str, status: str, fields: dict[str, Any], result: dict[str, Any], record_id: str) -> str: ...

    def get(self, record_id: str) -> dict[str, Any] | None: ...

    def list(self, kind: str, limit: int = 20) -> list[dict[str, Any]]: ...

    def latest(self, kind: str) -> dict[str, Any] | None: ...
