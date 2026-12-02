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

    def plan_trace(self, context: dict[str, Any], history: list[dict[str, Any]]) -> dict[str, Any]:
        """读取已完成工具结果，选择下一步只读工具或结束。"""

    def judge_trace(self, context: dict[str, Any], history: list[dict[str, Any]]) -> dict[str, Any]:
        """基于工具结果给出风险、依据和待核实项。"""

    def explain_trace(
        self, context: dict[str, Any], history: list[dict[str, Any]], judgment: dict[str, Any],
    ) -> dict[str, Any]:
        """解释判断和业务后果。"""

    def generate_memo(
        self, context: dict[str, Any], history: list[dict[str, Any]],
        judgment: dict[str, Any], explanation: dict[str, Any],
    ) -> dict[str, Any]:
        """生成可编辑的开料复核单。"""

    def test_connection(self) -> None:
        """用户主动测试连接；成功返回，失败抛 ModelError。"""


__all__ = ["ModelClient", "ModelError"]
