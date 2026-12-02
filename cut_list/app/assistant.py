"""AI 草稿用例：模型只提候选，应用层校验、标注待确认，正式保存仍走原用例。"""
from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from cut_list.domain._base import DomainError
from cut_list.domain.layout import parse_mm, parse_qty
from cut_list.ports.model_client import ModelClient


class PartCandidate(BaseModel):
    model_config = ConfigDict(extra="ignore")
    name: str | None = None
    width_mm: Any = None
    height_mm: Any = None
    quantity: Any = None
    grain: str | None = None
    source: str | None = None


class StockCandidate(BaseModel):
    model_config = ConfigDict(extra="ignore")
    name: str | None = None
    width_mm: Any = None
    height_mm: Any = None
    quantity: Any = None
    source: str | None = None


class CutExtraction(BaseModel):
    model_config = ConfigDict(extra="ignore")
    parts: list[PartCandidate] = Field(default_factory=list)
    stock: list[StockCandidate] = Field(default_factory=list)
    kerf_mm: Any = None
    missing: list[Any] = Field(default_factory=list)
    notes: list[Any] = Field(default_factory=list)


def _grain(value: str | None) -> str | None:
    text = (value or "").strip().lower()
    if text in {"y", "顺纹", "纵向", "沿长边", "vertical"}:
        return "Y"
    if text in {"n", "无纹", "横纹", "可旋转", "horizontal", "none"}:
        return "N"
    return None


def _missing_label(item: Any) -> str:
    if isinstance(item, dict):
        field = str(item.get("field") or "字段").strip()
        reason = str(item.get("reason") or "").strip()
        return f"{field}：{reason}" if reason else field
    text = str(item).strip()
    return text or "未识别的字段"


def _clean_text(value: Any, limit: int = 80) -> str:
    return str(value or "").replace("\r", " ").replace("\n", " ").strip()[:limit]


def _quantity(value: Any, label: str) -> int:
    import re

    text = str(value or "").strip()
    # 只接受完整的正整数（可带块/件等单位），不能把 2.5 截成 2，也不能把 2件3块 当成 2。
    matched = re.fullmatch(r"([0-9]+)\s*(?:块|件|张|个|片|pcs?|ea)?", text, re.IGNORECASE)
    if not matched:
        raise DomainError(f"{label}数量必须是正整数：{text or '空'}（小数或非数字先标待确认）")
    return parse_qty(matched.group(1), label)


def generate_draft(text: str, client: ModelClient, model_label: str = "") -> dict[str, Any]:
    """调用模型并把结果整理成草稿；模型失败原样抛出 ModelError。"""
    payload = client.propose_cut_list(text)
    try:
        extraction = CutExtraction.model_validate(payload)
    except ValidationError as exc:
        from cut_list.ports.model_client import ModelError

        raise ModelError("bad_schema", f"模型字段结构不符合约定：{exc.errors()[0].get('msg', '未知')}") from exc

    part_lines: list[str] = []
    stock_lines: list[str] = []
    proposals: list[dict[str, str]] = []
    missing = [_missing_label(item) for item in extraction.missing]
    notes = [_clean_text(item, 160) for item in extraction.notes if str(item).strip()]

    for index, candidate in enumerate(extraction.parts, start=1):
        name = _clean_text(candidate.name, 40)
        try:
            if not name:
                raise DomainError("未识别板件名")
            width = parse_mm(candidate.width_mm, "mm", f"板件 {index} 宽")
            height = parse_mm(candidate.height_mm, "mm", f"板件 {index} 高")
            quantity = _quantity(candidate.quantity, f"板件 {index} ")
            grain = _grain(candidate.grain)
            if grain is None:
                raise DomainError("未识别纹向")
        except DomainError as exc:
            missing.append(str(exc))
            continue
        source = _clean_text(candidate.source, 80)
        part_lines.append(f"{name},{width},{height},{quantity},{grain}")
        proposals.append({
            "field": "parts", "label": f"板件 {index}",
            "value": f"{name} {width}×{height}mm × {quantity} · 纹向 {grain}",
            "status": "待确认", "source": source or "模型输出",
        })

    for index, stock_candidate in enumerate(extraction.stock, start=1):
        name = _clean_text(stock_candidate.name, 24)
        try:
            if not name:
                raise DomainError("未识别板材名")
            width = parse_mm(stock_candidate.width_mm, "mm", f"板材 {index} 宽")
            height = parse_mm(stock_candidate.height_mm, "mm", f"板材 {index} 高")
            quantity = _quantity(stock_candidate.quantity, f"板材 {index} ")
        except DomainError as exc:
            missing.append(str(exc))
            continue
        source = _clean_text(candidate.source, 80)
        stock_lines.append(f"{name},{width},{height},{quantity}")
        proposals.append({
            "field": "stock", "label": f"板材 {index}",
            "value": f"{name} {width}×{height}mm × {quantity}",
            "status": "待确认", "source": source or "模型输出",
        })

    kerf_text = ""
    if extraction.kerf_mm is not None:
        try:
            kerf_text = str(parse_mm(extraction.kerf_mm, "mm", "锯缝", allow_zero=True))
        except DomainError as exc:
            missing.append(str(exc))
    else:
        missing.append("锯缝：原文未提，默认 3mm 需确认")
        kerf_text = "3"
    proposals.append({
        "field": "kerf", "label": "锯缝", "value": f"{kerf_text}mm",
        "status": "待确认", "source": "模型输出或默认值",
    })

    fields = {
        "parts": "part,w,h,qty,grain\n" + "\n".join(part_lines) if part_lines else "",
        "stock": "sheet,w,h,qty\n" + "\n".join(stock_lines) if stock_lines else "",
        "kerf": kerf_text,
    }
    field_count = len(proposals)
    for item in missing:
        proposals.append({"field": "missing", "label": "待确认", "value": item, "status": "待确认", "source": "模型未提供"})

    ready = bool(part_lines and stock_lines)
    return {
        "task_type": "cut-list-plan",
        "target_id": None,
        "base_version": None,
        "model": model_label or "用户配置的模型",
        "fields": fields,
        "field_proposals": proposals,
        "missing": missing,
        "notes": notes,
        "needs_review": True,
        "ready": ready,
        "summary": f"识别 {len(part_lines)} 种板件、{len(stock_lines)} 种板材；{field_count} 个字段候选待核对，{len(missing)} 项缺失。",
    }


__all__ = ["generate_draft", "CutExtraction"]
