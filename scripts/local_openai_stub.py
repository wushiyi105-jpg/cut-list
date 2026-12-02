"""本地 OpenAI 兼容桩，只用于截图和分支证据，不是真实模型。

启动：python scripts/local_openai_stub.py --port 8765
"""
from __future__ import annotations

import argparse
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any


def _plan(payload: dict[str, Any]) -> dict[str, Any]:
    user = json.loads(payload["messages"][-1]["content"])
    context = user.get("context") or {}
    history = user.get("history") or []
    used = [item.get("tool") for item in history]
    counts = context.get("counts") or {}
    if counts.get("unplaced") and "unplaced_parts" not in used:
        return {"action": "unplaced_parts", "args": {}, "reason": "先确认未排件"}
    if counts.get("unplaced") and "part_context" not in used:
        tags = context.get("unplaced") or []
        tag = tags[0].get("tag") if tags else ""
        return {"action": "part_context", "args": {"tag": tag}, "reason": "确认关键未排件"}
    if "cut_basis" not in used:
        return {"action": "cut_basis", "args": {}, "reason": "确认能否出图"}
    return {"action": "finish", "args": {}, "reason": "资料足够"}


def _judge(payload: dict[str, Any]) -> dict[str, Any]:
    user = json.loads(payload["messages"][-1]["content"])
    context = user.get("context") or {}
    counts = context.get("counts") or {}
    unplaced = context.get("unplaced") or []
    if counts.get("unplaced"):
        rationale = (
            f"本机重算：{counts.get('placed', 0)} 件已排，{counts.get('unplaced', 0)} 件未排"
            f"（{counts.get('oversize', 0)} 件超板），不能直接开料。"
        )
        citations = [
            {"source": "summary"},
            {"source": f"part:{unplaced[0]['tag']}.reason" if unplaced else "summary"},
            {"source": "tool:2"},
        ]
    else:
        rationale = f"本机重算：{counts.get('placed', 0)} 件已排，没有未排件，可进入出图前核对。"
        citations = [{"source": "summary"}, {"source": "tool:2"}]
    return {
        "severity": "low",
        "categories": ["未排件", "超板"] if counts.get("unplaced") else ["全部排下"],
        "rationale": rationale,
        "citations": citations,
        "uncertainties": ["实际余料和锯台精度未验证。"],
    }


def _explain(payload: dict[str, Any]) -> dict[str, Any]:
    user = json.loads(payload["messages"][-1]["content"])
    context = user.get("context") or {}
    counts = context.get("counts") or {}
    if counts.get("unplaced"):
        summary = "这张图不能直接开料，先处理超板件再重排。"
        points = [
            f"{counts.get('unplaced', 0)} 件未排，其中 {counts.get('oversize', 0)} 件超板。",
            "超板件换更大板材，或改尺寸后重新排布；不能靠旋转解决。",
            "利用率只代表本次排布，不代表实际余料一定可用。",
        ]
    else:
        summary = "全部件已排下，可以进入打印和车间核对。"
        points = ["没有未排件。", "核对纹向、锯缝、板材标识和打印件号后再下料。"]
    return {
        "summary": summary,
        "points": points,
        "citations": [{"source": "summary"}],
        "uncertainty": "实际余料、锯台精度、纹向标识和车间操作未验证。",
    }


def _memo(payload: dict[str, Any]) -> dict[str, Any]:
    user = json.loads(payload["messages"][-1]["content"])
    context = user.get("context") or {}
    counts = context.get("counts") or {}
    unplaced = context.get("unplaced") or []
    utilization = (context.get("layout") or {}).get("utilization", 0)
    if counts.get("unplaced"):
        first = unplaced[0] if unplaced else {"tag": "未排件", "reason": "超板"}
        body = (
            f"## 当前排布\n{counts.get('placed', 0)} 件已排，{counts.get('unplaced', 0)} 件未排"
            f"（{counts.get('oversize', 0)} 件超板）；使用 {counts.get('used_sheets', 0)}/"
            f"{counts.get('stock_sheets', 0)} 张板，利用率 {utilization}%。\n\n"
            f"## 需要先处理\n{first.get('tag')} {first.get('reason')}；待处理，不能直接开料。\n\n"
            "## 交接给下一班\n把图纸、件号 CSV、打印页和未排件清单一并交接；换板或改尺寸后重新排布。\n\n"
            "## 边界\n本次只验证排布规则，没有验证实际余料、锯台精度、纹向标识、材料瑕疵或车间操作。"
        )
    else:
        body = (
            f"## 当前排布\n{counts.get('placed', 0)} 件已排，没有未排件；"
            f"使用 {counts.get('used_sheets', 0)}/{counts.get('stock_sheets', 0)} 张板。\n\n"
            "## 需要先处理\n核对纹向、锯缝、板材标识和打印件号。\n\n"
            "## 交接给下一班\n把图纸、件号 CSV 和打印页一并交接；换板或改尺寸后重新排布。\n\n"
            "## 边界\n本次只验证排布规则，没有验证实际余料、锯台精度、纹向标识、材料瑕疵或车间操作。"
        )
    return {
        "title": "开料复核单 · 超板件待处理" if counts.get("unplaced") else "开料复核单 · 全部排下",
        "body": body,
        "citations": [{"source": "summary"}],
    }


class Handler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:  # noqa: N802
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(b'{"ok":true}')

    def do_POST(self) -> None:  # noqa: N802
        length = int(self.headers.get("Content-Length", "0"))
        payload = json.loads(self.rfile.read(length) or b"{}")
        messages = payload.get("messages") or []
        system = messages[0].get("content", "") if messages else ""
        if "只读复核规划器" in system:
            content = _plan(payload)
        elif "复核判断器" in system:
            content = _judge(payload)
        elif "解释器" in system:
            content = _explain(payload)
        elif "复核单生成器" in system:
            content = _memo(payload)
        else:
            content = {"ok": True}
        body = json.dumps({"choices": [{"message": {"content": json.dumps(content, ensure_ascii=False)}}]},
                          ensure_ascii=False).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *_args: Any) -> None:
        return


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args()
    ThreadingHTTPServer(("127.0.0.1", args.port), Handler).serve_forever()


if __name__ == "__main__":
    main()
