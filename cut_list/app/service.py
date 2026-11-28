"""应用用例：执行一次开料排布并返回可持久化结果。"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any
from uuid import uuid4

from cut_list.domain.layout import DomainError, run


def execute(fields: dict[str, Any]) -> dict[str, Any]:
    """执行一次业务任务，返回可直接持久化的结果。"""
    result = run(fields)
    return {
        "id": uuid4().hex[:12],
        "kind": "cut-list",
        "status": result.get("status", "ok"),
        "created_at": datetime.now(timezone.utc).isoformat(),
        "fields": fields,
        "result": result,
        "summary": result.get("summary", ""),
    }


__all__ = ["execute", "DomainError"]
