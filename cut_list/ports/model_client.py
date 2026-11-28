"""模型调用的端口契约；业务层只依赖这里。"""
from __future__ import annotations

from typing import Any, Protocol


class ModelError(RuntimeError):
    """用户可理解的模型调用失败，带稳定错误码。"""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


class ModelClient(Protocol):
    def propose_cut_list(self, text: str) -> dict[str, Any]:
        """把用户提供的说明整理成板件候选 JSON。"""

    def test_connection(self) -> None:
        """用户主动测试连接；成功返回，失败抛 ModelError。"""


__all__ = ["ModelClient", "ModelError"]
