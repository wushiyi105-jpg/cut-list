from __future__ import annotations

from typing import Any

import pytest

from cut_list.app.assistant import generate_draft
from cut_list.ports.model_client import ModelError


class FakeModel:
    def __init__(self, payload: Any) -> None:
        self.payload = payload

    def propose_cut_list(self, text: str) -> dict[str, Any]:
        assert "600×400" in text
        return self.payload

    def test_connection(self) -> None:
        return None


def _payload() -> dict[str, Any]:
    return {
        "parts": [
            {"name": "侧板", "width_mm": 600, "height_mm": 400, "quantity": "2块", "grain": "顺纹", "source": "侧板 600×400mm 2块"},
            {"name": "搁板", "width_mm": "800mm", "height_mm": "30cm", "quantity": 3, "grain": "无纹", "source": "搁板 800×300mm 3块"},
        ],
        "stock": [
            {"name": "S1", "width_mm": 2440, "height_mm": 1220, "quantity": 2, "source": "板材 2440×1220mm 2张"},
        ],
        "kerf_mm": "3mm",
        "missing": [{"field": "封边", "reason": "原文未提"}],
        "notes": ["尺寸统一按毫米"],
    }


def test_draft_builds_editable_fields_and_marks_confirmation():
    draft = generate_draft("侧板 600×400mm 2块，顺纹；搁板 800×300mm 3块。", FakeModel(_payload()), "fake-model")
    assert "侧板,600,400,2,Y" in draft["fields"]["parts"]
    assert "搁板,800,300,3,N" in draft["fields"]["parts"]
    assert "S1,2440,1220,2" in draft["fields"]["stock"]
    assert draft["fields"]["kerf"] == "3"
    assert draft["needs_review"] is True
    assert draft["ready"] is True
    assert "4 个字段候选待核对" in draft["summary"]
    assert all(item["status"] == "待确认" for item in draft["field_proposals"])
    assert any("封边" in item for item in draft["missing"])


def test_missing_grain_is_not_silently_invented():
    payload = _payload()
    payload["parts"][1]["grain"] = ""
    draft = generate_draft("侧板 600×400mm 2块；搁板 800×300mm 3块。", FakeModel(payload), "fake-model")
    assert len(draft["fields"]["parts"].strip().splitlines()) == 2  # 表头 + 侧板
    assert any("未识别纹向" in item for item in draft["missing"])


def test_fractional_quantity_is_not_truncated_and_stays_pending():
    payload = _payload()
    payload["parts"][0]["quantity"] = "2.5块"
    draft = generate_draft("侧板 600×400mm 2.5块；搁板 800×300mm 3块。", FakeModel(payload), "fake-model")
    assert "侧板,600,400" not in draft["fields"]["parts"]
    assert any("数量必须是正整数" in item and "2.5" in item for item in draft["missing"])
    assert not any(item["label"] == "板件 1" for item in draft["field_proposals"])


def test_bad_model_schema_is_a_stable_error():
    with pytest.raises(ModelError, match="字段结构"):
        generate_draft("侧板 600×400mm 2块", FakeModel({"parts": "不是数组"}), "fake-model")


def test_model_failure_is_not_swallowed():
    class Failing:
        def propose_cut_list(self, text: str) -> dict[str, Any]:
            raise ModelError("auth", "Key 被拒绝")

        def test_connection(self) -> None:
            raise AssertionError("不应自动测试连接")

    with pytest.raises(ModelError, match="Key 被拒绝"):
        generate_draft("侧板 600×400mm 2块", Failing(), "fake-model")
