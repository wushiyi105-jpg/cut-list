"""AI 开料复核：判断能否开料、解释原因、生成复核单，并用只读工具做有限规划。

模型只读取应用层整理过的本次排布结果、未排件和领域层校验；板材、件号、
纹向、锯缝、坐标和利用率由 ``domain.layout.run()`` 重新计算，模型不能改
数量或几何结果。工具不接受任意路径、SQL、未登记板材或件号。
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any, Callable, Literal

from pydantic import BaseModel, Field, ValidationError

from cut_list.domain.layout import DomainError, run
from cut_list.ports.model_client import ModelClient, ModelError

MAX_STEPS = 5
MAX_TEXT = 6000
LIMITS = "只依据本机这次排布结果和领域层校验；不验证实际板材余料、锯台精度、纹向标识、材料瑕疵或车间操作。"
ALLOWED_TOOLS = {
    "plan_context": "读取本次排布摘要、指标、板材利用率和未排件数量；无参数。",
    "unplaced_parts": "读取未排件、超板件和原因；无参数。",
    "sheet_context": "读取一张板材的尺寸、利用率和逐件坐标；参数只能是本次结果里的 sheet。",
    "part_context": "读取一个件号的板件、尺寸、纹向、所在板材或未排原因；参数只能是本次结果里的 tag。",
    "cut_basis": "读取开料规则、优先动作和是否可出图；无参数。",
    "finish": "资料足够时结束规划；无参数。",
}
SHEET_FIELDS = {"name", "width", "height", "util", "placement_count", "used_area", "waste_area"}
PART_FIELDS = {
    "status",
    "part",
    "dims",
    "grain",
    "sheet",
    "x",
    "y",
    "w",
    "h",
    "rotated",
    "cut_no",
    "reason",
    "oversize",
}


class ReviewError(ValueError):
    """用户可读的复核失败；页面保留原排布并给重试入口。"""


class Citation(BaseModel):
    source: str = Field(default="", max_length=120)
    label: str = Field(default="", max_length=160)
    value: str = Field(default="", max_length=240)


class Judgment(BaseModel):
    severity: Literal["none", "low", "medium", "high"]
    categories: list[str] = Field(default_factory=list, max_length=8)
    rationale: str = Field(min_length=1, max_length=2000)
    citations: list[Citation] = Field(default_factory=list, max_length=12)
    uncertainties: list[str] = Field(default_factory=list, max_length=8)


class Explanation(BaseModel):
    summary: str = Field(min_length=1, max_length=2000)
    points: list[str] = Field(default_factory=list, max_length=8)
    citations: list[Citation] = Field(default_factory=list, max_length=12)
    uncertainty: str = Field(default="", max_length=600)


class Memo(BaseModel):
    title: str = Field(min_length=1, max_length=160)
    body: str = Field(min_length=1, max_length=MAX_TEXT)
    citations: list[Citation] = Field(default_factory=list, max_length=12)


class PlanDecision(BaseModel):
    action: str = Field(min_length=1, max_length=40)
    args: dict[str, Any] = Field(default_factory=dict)
    reason: str = Field(default="", max_length=600)


def _num(value: Any, default: int | float = 0) -> int | float:
    if isinstance(value, bool):
        return int(value)
    if isinstance(value, (int, float)):
        return value
    try:
        return float(value or default)
    except (TypeError, ValueError):
        return default


def _text(value: Any, limit: int = 240) -> str:
    return str(value if value is not None else "")[:limit]


def _public_context(context: dict[str, Any]) -> dict[str, Any]:
    """发给模型的摘要不包含内部私有键和逐件完整底板。"""
    return {key: value for key, value in context.items() if not key.startswith("_")}


def _sheet_rows(result: dict[str, Any]) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for sheet in result.get("sheets") or []:
        placements = [item for item in sheet.get("placements") or [] if isinstance(item, dict)]
        rows.append(
            {
                "name": _text(sheet.get("name"), 60),
                "width": int(_num(sheet.get("width"))),
                "height": int(_num(sheet.get("height"))),
                "util": round(float(_num(sheet.get("util"))), 1),
                "placement_count": len(placements),
                "used_area": int(_num(sheet.get("used_area"))),
                "waste_area": int(_num(sheet.get("waste_area"))),
            }
        )
    return rows


def _full_sheets(result: dict[str, Any]) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for sheet in result.get("sheets") or []:
        placements: list[dict[str, Any]] = []
        for item in sheet.get("placements") or []:
            if not isinstance(item, dict):
                continue
            placements.append(
                {
                    "tag": _text(item.get("tag"), 60),
                    "part": _text(item.get("part"), 80),
                    "dims": _text(item.get("dims"), 40),
                    "w": int(_num(item.get("w"))),
                    "h": int(_num(item.get("h"))),
                    "x": int(_num(item.get("x"))),
                    "y": int(_num(item.get("y"))),
                    "rotated": bool(item.get("rotated")),
                    "grain": _text(item.get("grain"), 4),
                    "cut_no": int(_num(item.get("cut_no"))),
                }
            )
        rows.append(
            {
                "name": _text(sheet.get("name"), 60),
                "width": int(_num(sheet.get("width"))),
                "height": int(_num(sheet.get("height"))),
                "util": round(float(_num(sheet.get("util"))), 1),
                "placements": placements,
            }
        )
    return rows


def _unplaced_rows(result: dict[str, Any]) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for item in result.get("unplaced") or []:
        if not isinstance(item, dict):
            continue
        rows.append(
            {
                "tag": _text(item.get("tag"), 60),
                "part": _text(item.get("part"), 80),
                "dims": _text(item.get("dims"), 40),
                "w": int(_num(item.get("w"))),
                "h": int(_num(item.get("h"))),
                "grain": _text(item.get("grain"), 4),
                "reason": _text(item.get("reason"), 160),
                "oversize": bool(item.get("oversize")),
            }
        )
    return rows


def build_context(record: dict[str, Any]) -> dict[str, Any]:
    """以原表单重算本次排布，避免信任可能被改过的结果 JSON。"""
    fields = record.get("fields") or {}
    try:
        result = run({key: str(value or "") for key, value in fields.items()})
    except DomainError as exc:
        raise ReviewError(f"这次排布数据不完整，先回排布页修复：{exc}") from exc
    sheets = _sheet_rows(result)
    full_sheets = _full_sheets(result)
    unplaced = _unplaced_rows(result)
    layout = result.get("layout") or {}
    placed = int(_num(layout.get("placed")))
    counts = {
        "placed": placed,
        "unplaced": len(unplaced),
        "oversize": sum(1 for item in unplaced if item["oversize"]),
        "used_sheets": int(_num(layout.get("used_sheets"))),
        "stock_sheets": int(_num(layout.get("stock_sheets"))),
        "checks": len(result.get("checks") or []),
        "sheets": len(sheets),
    }
    metrics = [
        {
            "label": _text(item.get("label"), 40),
            "value": _text(item.get("value"), 80),
            "tone": _text(item.get("tone"), 20),
        }
        for item in result.get("metrics") or []
        if isinstance(item, dict)
    ]
    checks = [_text(item, 300) for item in result.get("checks") or []]
    summary = _text(result.get("summary"), 2000)
    record_id = _text(record.get("id"), 40)
    status = _text(record.get("status") or result.get("status"), 20)
    return {
        "record_id": record_id,
        "title": _text(result.get("title", "切割排布"), 160),
        "summary": summary,
        "status": status,
        "status_label": {"ok": "全部排下", "partial": "部分未排"}.get(status, status),
        "counts": counts,
        "metrics": metrics,
        "checks": checks,
        "sheets": sheets,
        "unplaced": unplaced,
        "layout": {
            "kerf_mm": int(_num(layout.get("kerf_mm"))),
            "utilization": round(float(_num(layout.get("utilization"))), 1),
            "waste_area_mm2": int(_num(layout.get("waste_area_mm2"))),
            "part_area_mm2": int(_num(layout.get("part_area_mm2"))),
        },
        "source": {
            "record_id": record_id,
            "created_at": _text(record.get("created_at"), 40),
        },
        "allowed_tools": ALLOWED_TOOLS,
        "limits": LIMITS,
        "_sheets": full_sheets,
        "_unplaced": unplaced,
    }


def _tool_plan_context(context: dict[str, Any]) -> dict[str, Any]:
    counts = context["counts"]
    return {
        "title": context["title"],
        "summary": context["summary"],
        "status": context["status"],
        "status_label": context["status_label"],
        "metrics": context["metrics"],
        "counts": counts,
        "utilization": context["layout"]["utilization"],
        "kerf_mm": context["layout"]["kerf_mm"],
        "sheets": context["sheets"],
        "unplaced_tags": [item["tag"] for item in context["_unplaced"]],
        "quick_summary": (
            f"{counts['placed']} 件已排，{counts['unplaced']} 件未排"
            f"（{counts['oversize']} 件超板）；使用 {counts['used_sheets']}/{counts['stock_sheets']} 张板，"
            f"利用率 {context['layout']['utilization']}%。"
        ),
    }


def _tool_unplaced_parts(context: dict[str, Any]) -> dict[str, Any]:
    rows = context["_unplaced"]
    return {
        "unplaced": rows,
        "count": len(rows),
        "oversize": sum(1 for item in rows if item["oversize"]),
        "primary_tag": rows[0]["tag"] if rows else "",
        "summary": (
            f"{len(rows)} 件未排，其中 {sum(1 for item in rows if item['oversize'])} 件超板；"
            + ("先看 " + "、".join(item["tag"] for item in rows[:4]) if rows else "没有未排件。")
        ),
        "limits": LIMITS,
    }


def _tool_sheet_context(context: dict[str, Any], args: dict[str, Any]) -> dict[str, Any]:
    if set(args) - {"sheet"}:
        raise ReviewError("sheet_context 只接受 sheet 参数")
    name = _text(args.get("sheet"), 60).strip()
    if not name:
        raise ReviewError("sheet_context 需要本次结果里的 sheet")
    sheet = next((item for item in context["_sheets"] if item["name"] == name), None)
    if sheet is None:
        raise ReviewError("板材不在本次排布结果中，不能读取任意记录")
    return {
        **sheet,
        "placement_count": len(sheet["placements"]),
        "summary": (
            f"{sheet['name']}：{sheet['width']}×{sheet['height']}mm，"
            f"{len(sheet['placements'])} 件，利用率 {sheet['util']}%。"
        ),
        "meaning": "坐标、件号和利用率来自领域层重算，不是模型排版。",
    }


def _tool_part_context(context: dict[str, Any], args: dict[str, Any]) -> dict[str, Any]:
    if set(args) - {"tag"}:
        raise ReviewError("part_context 只接受 tag 参数")
    tag = _text(args.get("tag"), 60).strip()
    if not tag:
        raise ReviewError("part_context 需要本次结果里的 tag")
    for sheet in context["_sheets"]:
        for item in sheet["placements"]:
            if item["tag"] == tag:
                return {
                    **item,
                    "status": "placed",
                    "sheet": sheet["name"],
                    "summary": f"{tag} {item['part']} {item['dims']}mm 在 {sheet['name']} 的 ({item['x']},{item['y']})。",
                    "meaning": "件号、尺寸、纹向和坐标来自领域层重算。",
                }
    for item in context["_unplaced"]:
        if item["tag"] == tag:
            return {
                **item,
                "status": "unplaced",
                "sheet": "",
                "summary": f"{tag} {item['part']} {item['dims']}mm 未排：{item['reason']}。",
                "meaning": "未排原因来自领域层；换板或改尺寸后需重新排布。",
            }
    raise ReviewError("件号不在本次排布结果中，不能读取任意记录")


def _tool_cut_basis(context: dict[str, Any]) -> dict[str, Any]:
    counts = context["counts"]
    unplaced = context["_unplaced"]
    actions: list[str] = []
    if unplaced:
        tags = "、".join(item["tag"] for item in unplaced[:4])
        actions.append(f"先处理未排件：{tags}。超板件换更大板材，余料不足件补板或调整尺寸后重排。")
    if any(item["oversize"] for item in unplaced):
        actions.append("超板件不能靠旋转解决，必须换板或改尺寸；不要直接下料。")
    util = context["layout"]["utilization"]
    if util < 65 and counts["placed"]:
        actions.append(f"当前利用率 {util}% 偏低，检查板材规格和件号组合，确认是否值得合并或换板。")
    if not actions:
        actions.append("全部件已排下；核对纹向、锯缝、板材标识和打印件号后出图。")
    return {
        "counts": counts,
        "unplaced": unplaced,
        "rules": (
            "顺纹件不可旋转；相邻件至少留锯缝；超板件必须换板或改尺寸；利用率只说明本次排布，不代表实际余料一定可用。"
        ),
        "can_cut": counts["unplaced"] == 0,
        "blocking_tags": [item["tag"] for item in unplaced],
        "actions": actions,
        "limits": LIMITS,
        "summary": (
            f"{counts['unplaced']} 件未排，{counts['oversize']} 件超板；当前不能直接出图。"
            if unplaced
            else "全部件已排下，可进入打印和车间核对。"
        ),
    }


def execute_tool(name: str, args: dict[str, Any], context: dict[str, Any]) -> dict[str, Any]:
    if name not in ALLOWED_TOOLS:
        raise ReviewError(f"未登记的工具：{name}")
    if not isinstance(args, dict):
        raise ReviewError("工具参数必须是对象")
    if name == "finish":
        return {"summary": "规划结束", "finished": True}
    if name not in {"sheet_context", "part_context"} and args:
        raise ReviewError(f"{name} 不接受参数")
    if name == "plan_context":
        return _tool_plan_context(context)
    if name == "unplaced_parts":
        return _tool_unplaced_parts(context)
    if name == "sheet_context":
        return _tool_sheet_context(context, args)
    if name == "part_context":
        return _tool_part_context(context, args)
    if name == "cut_basis":
        return _tool_cut_basis(context)
    raise ReviewError(f"未登记的工具：{name}")


def _as_text(value: Any) -> str:
    if isinstance(value, bool):
        return "是" if value else "否"
    if isinstance(value, list):
        return "；".join(str(item) for item in value) if value else "无"
    return str(value)


def _resolve_source(
    context: dict[str, Any],
    history: list[dict[str, Any]],
    source: str,
) -> tuple[str, str] | None:
    source = source.strip()
    if source == "summary":
        return "排布摘要", context["summary"]
    if source.startswith("metric:"):
        label = source.split(":", 1)[1]
        metric = next((item for item in context["metrics"] if item["label"] == label), None)
        if metric is None:
            return None
        return f"指标 · {label}", metric["value"]
    if source.startswith("sheet:"):
        rest = source.split(":", 1)[1]
        name, _, field = rest.partition(".")
        sheet = next((item for item in context["sheets"] if item["name"] == name), None)
        if sheet is None:
            return None
        if not field:
            field = "util"
        if field not in SHEET_FIELDS:
            return None
        return f"板材 · {name} · {field}", _as_text(sheet[field])
    if source.startswith("part:"):
        rest = source.split(":", 1)[1]
        tag, _, field = rest.partition(".")
        row: dict[str, Any] | None = None
        for sheet in context["_sheets"]:
            for item in sheet["placements"]:
                if item["tag"] == tag:
                    row = {**item, "status": "placed", "sheet": sheet["name"]}
                    break
            if row:
                break
        if row is None:
            row = next(
                ({**item, "status": "unplaced", "sheet": ""} for item in context["_unplaced"] if item["tag"] == tag),
                None,
            )
        if row is None:
            return None
        if not field:
            field = "dims"
        if field not in PART_FIELDS:
            return None
        return f"件号 · {tag} · {field}", _as_text(row.get(field, ""))
    if source.startswith("check:"):
        try:
            index = int(source.split(":", 1)[1])
        except ValueError:
            return None
        if not 1 <= index <= len(context["checks"]):
            return None
        return f"校验 · 第 {index} 条", context["checks"][index - 1]
    if source.startswith("tool:"):
        try:
            step_no = int(source.split(":", 1)[1])
        except ValueError:
            return None
        step = next((item for item in history if int(item.get("step", 0)) == step_no), None)
        if step is None or step.get("error"):
            return None
        return f"工具 {step['tool']} 第 {step_no} 步", str(step.get("summary") or "")[:200]
    return None


def _normalize_citations(
    context: dict[str, Any],
    history: list[dict[str, Any]],
    raw: list[Citation],
) -> tuple[list[dict[str, str]], list[str]]:
    citations: list[dict[str, str]] = []
    dropped: list[str] = []
    seen: set[str] = set()
    for citation in raw:
        source = citation.source.strip()
        if not source or source in seen:
            continue
        resolved = _resolve_source(context, history, source)
        if resolved is None:
            dropped.append(source)
            continue
        label, value = resolved
        citations.append({"source": source, "label": label, "value": value})
        seen.add(source)
    return citations, dropped


SEVERITY_RANK = {"none": 0, "low": 1, "medium": 2, "high": 3}


def _floor(context: dict[str, Any]) -> str:
    counts = context["counts"]
    if counts["unplaced"] or counts["oversize"]:
        return "high"
    util = float(context["layout"]["utilization"])
    if counts["placed"] and (util < 65 or any(item["util"] < 55 for item in context["sheets"])):
        return "medium"
    if counts["placed"]:
        return "low"
    return "none"


def _parse_judgment(
    payload: dict[str, Any],
    context: dict[str, Any],
    history: list[dict[str, Any]],
) -> dict[str, Any]:
    try:
        judgment = Judgment.model_validate(payload)
    except ValidationError as exc:
        raise ReviewError(f"模型判断字段不符合约定：{exc.errors()[0].get('msg', '校验失败')}") from None
    citations, dropped = _normalize_citations(context, history, judgment.citations)
    floor = _floor(context)
    severity: str = judgment.severity
    if SEVERITY_RANK[severity] < SEVERITY_RANK[floor]:
        severity = floor
    counts = context["counts"]
    uncertainties = [str(item)[:400] for item in judgment.uncertainties] + [f"来源未定位：{item}" for item in dropped]
    if counts["unplaced"]:
        note = f"当前有 {counts['unplaced']} 件未排，其中 {counts['oversize']} 件超板，不能当作可直接开料。"
        if not any("未排" in item or "超板" in item for item in uncertainties):
            uncertainties.append(note)
    if not any("实际板材" in item or "车间" in item for item in uncertainties):
        uncertainties.append(LIMITS)
    return {
        "severity": severity,
        "categories": [str(item)[:60] for item in judgment.categories],
        "rationale": judgment.rationale,
        "citations": citations,
        "uncertainties": uncertainties,
    }


def _parse_explanation(
    payload: dict[str, Any],
    context: dict[str, Any],
    history: list[dict[str, Any]],
) -> dict[str, Any]:
    try:
        explanation = Explanation.model_validate(payload)
    except ValidationError as exc:
        raise ReviewError(f"模型解释字段不符合约定：{exc.errors()[0].get('msg', '校验失败')}") from None
    citations, dropped = _normalize_citations(context, history, explanation.citations)
    counts = context["counts"]
    fact = (
        f"领域层结果：{counts['placed']} 件已排，{counts['unplaced']} 件未排"
        f"（{counts['oversize']} 件超板）；使用 {counts['used_sheets']}/{counts['stock_sheets']} 张板，"
        f"利用率 {context['layout']['utilization']}%，锯缝 {context['layout']['kerf_mm']}mm。"
    )
    points = [fact] + [str(item)[:500] for item in explanation.points]
    uncertainty = explanation.uncertainty
    if dropped:
        uncertainty = (uncertainty + "；" if uncertainty else "") + f"来源未定位：{', '.join(dropped)}"
    if not uncertainty:
        uncertainty = LIMITS
    return {
        "summary": explanation.summary,
        "points": points,
        "citations": citations,
        "uncertainty": uncertainty,
    }


def _append_block(body: str, text: str) -> str:
    if not text or text in body:
        return body
    room = MAX_TEXT - len(text) - 2
    if room <= 0:
        return text[:MAX_TEXT]
    return (body[:room].rstrip() + "\n\n" + text).strip()


def _replace_section(body: str, heading: str, content: str) -> str:
    """用领域层事实替换模型写的同名段落，避免模型改数字。"""
    marker = f"## {heading}"
    lines = body.splitlines()
    out: list[str] = []
    skipping = False
    found = False
    for line in lines:
        if line.strip().startswith("## "):
            if line.strip() == marker:
                out.append(marker)
                out.append(content)
                out.append("")
                skipping = True
                found = True
                continue
            skipping = False
        if not skipping:
            out.append(line)
    if not found:
        out.append("")
        out.append(marker)
        out.append(content)
    return "\n".join(out).strip()


def _ensure_sections(body: str, context: dict[str, Any]) -> str:
    counts = context["counts"]
    facts = (
        f"{counts['placed']} 件已排，{counts['unplaced']} 件未排（{counts['oversize']} 件超板）；"
        f"使用 {counts['used_sheets']}/{counts['stock_sheets']} 张板，"
        f"利用率 {context['layout']['utilization']}%，锯缝 {context['layout']['kerf_mm']}mm。"
    )
    actions = _tool_cut_basis(context)["actions"]
    body = _replace_section(body, "当前排布", facts)
    sections = [
        ("需要先处理", "；".join(actions) if actions else "没有未排件，核对纹向、锯缝和板材标识后出图。"),
        ("交接给下一班", "把本次图纸、件号 CSV、打印页和未排件清单一并交接；换板或改尺寸后重新排布。"),
        ("边界", LIMITS),
    ]
    for heading, content in sections:
        if f"## {heading}" not in body:
            body = _append_block(body, f"## {heading}\n{content}")
    if counts["unplaced"] and "待处理" not in body:
        body = _append_block(body, f"待处理：{counts['unplaced']} 件未排，处理前不能直接开料。")
    if counts["unplaced"] and "可直接开料" in body:
        body = _append_block(body, "更正：当前仍有未排件，不能写成可直接开料。")
    actual = str(context["layout"]["utilization"])
    if actual not in body.split("## 当前排布", 1)[-1].split("##", 1)[0]:
        body = _append_block(body, f"口径更正：本次本机重算利用率为 {actual}%，以本页指标为准。")
    return body[:MAX_TEXT]


def _parse_memo(
    payload: dict[str, Any],
    context: dict[str, Any],
    history: list[dict[str, Any]],
) -> dict[str, Any]:
    try:
        memo = Memo.model_validate(payload)
    except ValidationError as exc:
        raise ReviewError(f"模型生成字段不符合约定：{exc.errors()[0].get('msg', '校验失败')}") from None
    citations, dropped = _normalize_citations(context, history, memo.citations)
    body = _ensure_sections(memo.body.strip(), context)
    if not body:
        raise ReviewError("模型没有生成可保存的开料复核单")
    return {
        "title": memo.title,
        "body": body,
        "citations": citations,
        "dropped_sources": dropped,
        "saved_at": "",
        "edited_at": "",
    }


def run_review(
    record: dict[str, Any], client: ModelClient, model_label: str = "", tool_executor: Callable[..., Any] | None = None
) -> dict[str, Any]:
    tool_call = tool_executor or execute_tool

    context = build_context(record)
    public = _public_context(context)
    first = tool_call("plan_context", {}, context)
    history: list[dict[str, Any]] = [
        {
            "step": 1,
            "tool": "plan_context",
            "args": {},
            "summary": first["quick_summary"],
            "result": first,
        }
    ]
    stop_reason = "max_steps"
    for step_no in range(2, MAX_STEPS + 1):
        try:
            raw = client.plan_trace(public, history)
            decision = PlanDecision.model_validate(raw)
        except ModelError:
            raise
        except ValidationError:
            stop_reason = "invalid_action"
            break
        if decision.action == "finish":
            stop_reason = "finished"
            history.append(
                {
                    "step": step_no,
                    "tool": "finish",
                    "args": {},
                    "summary": decision.reason or "模型判断资料已足够，结束规划",
                    "result": {},
                }
            )
            break
        key_args = json.dumps(decision.args, ensure_ascii=False, sort_keys=True)
        if any(
            item["tool"] == decision.action
            and json.dumps(item.get("args", {}), ensure_ascii=False, sort_keys=True) == key_args
            for item in history
        ):
            stop_reason = "duplicate_action"
            history.append(
                {
                    "step": step_no,
                    "tool": decision.action,
                    "args": decision.args,
                    "error": "重复调用同一工具和参数，已停止",
                    "summary": "重复动作，已停止",
                }
            )
            break
        try:
            tool_result = tool_call(decision.action, decision.args, context)
        except ReviewError as exc:
            stop_reason = "tool_error"
            history.append(
                {
                    "step": step_no,
                    "tool": decision.action,
                    "args": decision.args,
                    "error": str(exc),
                    "summary": f"工具失败：{exc}",
                }
            )
            continue
        history.append(
            {
                "step": step_no,
                "tool": decision.action,
                "args": decision.args,
                "summary": str(tool_result.get("summary") or "工具返回结果"),
                "result": tool_result,
            }
        )
    judgment = _parse_judgment(client.judge_trace(public, history), context, history)
    explanation = _parse_explanation(client.explain_trace(public, history, judgment), context, history)
    memo = _parse_memo(client.generate_memo(public, history, judgment, explanation), context, history)
    severity_label = {
        "none": "无需复核",
        "low": "可出图",
        "medium": "先核对",
        "high": "不可直接开料",
    }.get(judgment["severity"], judgment["severity"])
    return {
        "mode": "cut-list-review",
        "source_record_id": context["record_id"],
        "source": context["source"],
        "title": f"开料复核 · {context['title']}",
        "status": context["status"],
        "status_label": context["status_label"],
        "revision": 1,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "model_label": model_label,
        "sent_scope": {
            "fields": "排布摘要、指标、板材尺寸/利用率、逐件尺寸与坐标、未排原因、工具返回",
            "excluded": "模型 Base URL、模型名、Key、设置文件、服务器路径和原始表单对象",
        },
        "judgment": judgment,
        "explanation": explanation,
        "memo": memo,
        "tool_trace": history,
        "stop_reason": stop_reason,
        "severity_label": severity_label,
        "metrics": context["metrics"],
        "counts": context["counts"],
        "summary": f"{severity_label} · {judgment['rationale'][:80]}",
    }


def review_markdown(review: dict[str, Any]) -> str:
    memo = review.get("memo") or {}
    judgment = review.get("judgment") or {}
    explanation = review.get("explanation") or {}
    lines = [
        f"# {memo.get('title', '开料复核单')}",
        "",
        f"- 源排布：{review.get('source_record_id', '')}",
        f"- 判断：{review.get('severity_label', '')}",
        f"- 状态：{review.get('status_label', '')}",
        "",
        "## 判断",
        "",
        str(judgment.get("rationale", "")),
        "",
    ]
    for item in judgment.get("uncertainties", []):
        lines.append(f"- 待核实：{item}")
    lines += ["", "### 判断引用", ""]
    for item in judgment.get("citations", []):
        lines.append(f"- `{item['source']}` · {item['label']}：{item['value']}")
    lines += ["", "## 解释", "", str(explanation.get("summary", "")), ""]
    for item in explanation.get("points", []):
        lines.append(f"- {item}")
    if explanation.get("uncertainty"):
        lines += ["", f"待核实：{explanation['uncertainty']}"]
    lines += ["", "## 工具轨迹", "", "| 步 | 工具 | 返回摘要 | 错误 |", "| --- | --- | --- | --- |"]
    for step in review.get("tool_trace", []):
        lines.append(
            f"| {step.get('step', '')} | `{step.get('tool', '')}` | "
            f"{str(step.get('summary', '')).replace('|', '/')} | {str(step.get('error', '') or '').replace('|', '/')} |"
        )
    lines += ["", "## 开料复核单", "", str(memo.get("body", "")), ""]
    if memo.get("edited_at"):
        lines.append(f"最后编辑：{memo['edited_at']}")
    return "\n".join(lines).rstrip() + "\n"


__all__ = [
    "ALLOWED_TOOLS",
    "Citation",
    "Explanation",
    "Judgment",
    "Memo",
    "PlanDecision",
    "ReviewError",
    "build_context",
    "execute_tool",
    "review_markdown",
    "run_review",
]
