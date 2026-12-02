"""生成 Cut List v0.1.3 的两条真实工具分支证据。"""
from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from cut_list.app.review import build_context, run_review
from cut_list.app.service import execute
from cut_list.iface.config import PRODUCT


class BranchModel:
    def plan_trace(self, context: dict[str, Any], history: list[dict[str, Any]]) -> dict[str, Any]:
        used = [item["tool"] for item in history]
        if context["counts"]["unplaced"] and "unplaced_parts" not in used:
            return {"action": "unplaced_parts", "args": {}, "reason": "先看未排件"}
        if context["counts"]["unplaced"] and "part_context" not in used:
            return {"action": "part_context", "args": {"tag": context["unplaced"][0]["tag"]}, "reason": "确认关键未排件"}
        if "cut_basis" not in used:
            return {"action": "cut_basis", "args": {}, "reason": "确认能否出图"}
        return {"action": "finish", "args": {}, "reason": "资料足够"}

    def judge_trace(self, context: dict[str, Any], history: list[dict[str, Any]]) -> dict[str, Any]:
        tag = context["unplaced"][0]["tag"] if context["unplaced"] else ""
        return {
            "severity": "low",
            "categories": ["未排件", "超板"] if tag else ["全部排下"],
            "rationale": "本机重算显示有超板件，不能直接开料。" if tag else "全部件已排下。",
            "citations": [{"source": "summary"}] + ([{"source": f"part:{tag}.reason"}] if tag else []),
            "uncertainties": [],
        }

    def explain_trace(self, context: dict[str, Any], history: list[dict[str, Any]], judgment: dict[str, Any]) -> dict[str, Any]:
        return {
            "summary": "先处理超板件再重排。" if context["unplaced"] else "可进入打印和车间核对。",
            "points": ["本机结果只代表本次排布。"],
            "citations": [{"source": "summary"}],
            "uncertainty": "",
        }

    def generate_memo(self, context: dict[str, Any], history: list[dict[str, Any]], judgment: dict[str, Any], explanation: dict[str, Any]) -> dict[str, Any]:
        if context["unplaced"]:
            body = (
                "## 当前排布\n12 件已排，1 件未排。\n\n"
                "## 需要先处理\nP5-01 超板，待处理。\n\n"
                "## 交接给下一班\n图纸和未排清单一起交接。\n\n"
                "## 边界\n实际余料和锯台精度未验证。"
            )
        else:
            body = (
                "## 当前排布\n全部件已排下。\n\n"
                "## 需要先处理\n核对纹向和锯缝。\n\n"
                "## 交接给下一班\n图纸和 CSV 一起交接。\n\n"
                "## 边界\n实际余料和锯台精度未验证。"
            )
        return {"title": "开料复核单", "body": body, "citations": [{"source": "summary"}]}

    def test_connection(self) -> None:
        return None


class CleanModel(BranchModel):
    def plan_trace(self, context: dict[str, Any], history: list[dict[str, Any]]) -> dict[str, Any]:
        return {"action": "finish", "args": {}, "reason": "全部排下，摘要已足够"}


def _case(name: str, fields: dict[str, str], model: BranchModel) -> dict[str, Any]:
    record = execute(fields)
    review = run_review(record, model, "local-stub")
    memo = review["memo"]
    context = build_context(record)
    return {
        "name": name,
        "record_id": record["id"],
        "counts": review["counts"],
        "layout": context["layout"],
        "stop_reason": review["stop_reason"],
        "severity": review["judgment"]["severity"],
        "severity_label": review["severity_label"],
        "tool_trace": [
            {"step": item["step"], "tool": item["tool"], "args": item.get("args", {}),
             "summary": item.get("summary", ""), "error": item.get("error", "")}
            for item in review["tool_trace"]
        ],
        "memo_title": memo["title"],
        "memo_has_pending": "待处理" in memo["body"],
        "memo_has_four_sections": all(
            heading in memo["body"] for heading in ["## 当前排布", "## 需要先处理", "## 交接给下一班", "## 边界"]
        ),
        "memo_sha256": hashlib.sha256(memo["body"].encode("utf-8")).hexdigest(),
        "memo_body": memo["body"],
    }


def main() -> None:
    clean_fields = {
        "parts": "part,w,h,qty,grain\nA,600,400,2,N\nB,800,300,2,N",
        "stock": "sheet,w,h,qty\nS1,2440,1220,1",
        "kerf": "3",
    }
    data = {
        "version": "v0.1.3",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "cases": [
            _case("partial-oversize", PRODUCT["sample"], BranchModel()),
            _case("all-placed", clean_fields, CleanModel()),
        ],
    }
    path = Path("assets/evidence/cut-list-v0.1.3-plan-branches.json")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"path": str(path), "cases": [{"name": c["name"], "tools": [t["tool"] for t in c["tool_trace"]], "severity": c["severity"]} for c in data["cases"]]}, ensure_ascii=False))


if __name__ == "__main__":
    main()
