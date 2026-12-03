from __future__ import annotations

import json
from typing import Any

from cut_list.app import review_task
from cut_list.app.review import ReviewError, build_context, execute_tool, run_review
from cut_list.app.service import execute
from cut_list.iface.config import PRODUCT
from cut_list.ports.model_client import ModelError


def _fp() -> str:
    from cut_list.iface import web

    return web.review_task.config_fingerprint(web.settings_store.ai_config() or {})


class ReviewModel:
    """测试桩：从真实工具结果里决定下一步，不预写轨迹。"""

    def __init__(self) -> None:
        self.sent: list[dict[str, Any]] = []

    def plan_trace(self, context: dict[str, Any], history: list[dict[str, Any]]) -> dict[str, Any]:
        self.sent.append({"context": context, "history": history})
        used = [item["tool"] for item in history]
        if context["counts"]["unplaced"] and "unplaced_parts" not in used:
            return {"action": "unplaced_parts", "args": {}, "reason": "先看未排件"}
        if context["counts"]["unplaced"] and "part_context" not in used:
            tag = context["unplaced"][0]["tag"]
            return {"action": "part_context", "args": {"tag": tag}, "reason": "确认关键未排件"}
        if "cut_basis" not in used:
            return {"action": "cut_basis", "args": {}, "reason": "确认是否能出图"}
        return {"action": "finish", "args": {}, "reason": "资料足够"}

    def judge_trace(self, context: dict[str, Any], history: list[dict[str, Any]]) -> dict[str, Any]:
        return {
            "severity": "low",
            "categories": ["未排件", "超板"],
            "rationale": "本机重算显示有超板件，不能直接开料。",
            "citations": [
                {"source": "summary", "label": "", "value": ""},
                {"source": "part:P5-01.reason", "label": "", "value": ""},
                {"source": "tool:2", "label": "", "value": ""},
                {"source": "part:NOT-EXIST.reason", "label": "", "value": ""},
            ],
            "uncertainties": [],
        }

    def explain_trace(
        self, context: dict[str, Any], history: list[dict[str, Any]], judgment: dict[str, Any]
    ) -> dict[str, Any]:
        return {
            "summary": "这张图不能直接开料，先处理超板件。",
            "points": ["超板件换板或改尺寸后必须重新排布。", "利用率只代表本次排布。"],
            "citations": [{"source": "summary", "label": "", "value": ""}],
            "uncertainty": "",
        }

    def generate_memo(
        self,
        context: dict[str, Any],
        history: list[dict[str, Any]],
        judgment: dict[str, Any],
        explanation: dict[str, Any],
    ) -> dict[str, Any]:
        return {
            "title": "开料复核单 · 超板件待处理",
            "body": "## 当前排布\n12 件已排，1 件未排。\n\n## 需要先处理\nP5-01 超板，待处理。",
            "citations": [{"source": "part:P5-01.reason", "label": "", "value": ""}],
        }

    def test_connection(self) -> None:
        return None


class CleanModel(ReviewModel):
    def plan_trace(self, context: dict[str, Any], history: list[dict[str, Any]]) -> dict[str, Any]:
        return {"action": "finish", "args": {}, "reason": "全部排下，摘要已足够"}

    def judge_trace(self, context: dict[str, Any], history: list[dict[str, Any]]) -> dict[str, Any]:
        return {
            "severity": "low",
            "categories": ["全部排下"],
            "rationale": "全部件已排下，可以出图前核对。",
            "citations": [{"source": "summary"}],
            "uncertainties": [],
        }

    def generate_memo(
        self,
        context: dict[str, Any],
        history: list[dict[str, Any]],
        judgment: dict[str, Any],
        explanation: dict[str, Any],
    ) -> dict[str, Any]:
        return {
            "title": "开料复核单 · 全部排下",
            "body": "## 当前排布\n全部件已排下。\n\n## 需要先处理\n没有未排件，核对纹向和锯缝。",
            "citations": [{"source": "summary"}],
        }


def _record(fields: dict[str, str] | None = None) -> dict[str, Any]:
    return execute(fields or PRODUCT["sample"])


def test_context_recomputes_and_tools_only_read_current_plan():
    rec = _record()
    context = build_context(rec)
    assert context["counts"] == {
        "placed": 12,
        "unplaced": 1,
        "oversize": 1,
        "used_sheets": 1,
        "stock_sheets": 3,
        "checks": 4,
        "sheets": 1,
    }
    assert context["layout"]["utilization"] == 82.1
    assert execute_tool("part_context", {"tag": "P5-01"}, context)["status"] == "unplaced"
    assert execute_tool("sheet_context", {"sheet": "S1-1"}, context)["placement_count"] == 12
    try:
        execute_tool("part_context", {"tag": "不存在"}, context)
    except ReviewError as exc:
        assert "不在本次" in str(exc)
    else:
        raise AssertionError("任意件号必须被拒绝")


def test_review_uses_tool_feedback_and_domain_floor():
    model = ReviewModel()
    review = run_review(_record(), model, "test-model")
    tools = [item["tool"] for item in review["tool_trace"]]
    assert tools == ["plan_context", "unplaced_parts", "part_context", "cut_basis", "finish"]
    assert review["stop_reason"] == "finished"
    assert review["judgment"]["severity"] == "high"
    assert "不能" in review["judgment"]["rationale"] or "不能" in review["explanation"]["summary"]
    assert any("来源未定位" in item for item in review["judgment"]["uncertainties"])
    assert "## 当前排布" in review["memo"]["body"]
    assert "## 需要先处理" in review["memo"]["body"]
    assert "待处理" in review["memo"]["body"]
    assert "利用率 82.1%" in review["memo"]["body"]
    assert model.sent
    serialized = json.dumps(model.sent, ensure_ascii=False)
    assert "sk-test" not in serialized
    assert "settings.json" not in serialized


def test_clean_plan_two_step_branch():
    fields = {
        "parts": "part,w,h,qty,grain\nA,600,400,2,N\nB,800,300,2,N",
        "stock": "sheet,w,h,qty\nS1,2440,1220,1",
        "kerf": "3",
    }
    review = run_review(_record(fields), CleanModel(), "test-model")
    tools = [item["tool"] for item in review["tool_trace"]]
    assert tools == ["plan_context", "finish"]
    assert review["judgment"]["severity"] in {"low", "medium"}
    assert "全部件已排下" in review["memo"]["body"] or "没有未排件" in review["memo"]["body"]


def _confirm_fp() -> str:
    from cut_list.iface import web

    return review_task.config_fingerprint(web.settings_store.ai_config() or {})


def test_review_page_consent_save_conflict_and_export(client, monkeypatch):
    client.post(
        "/app/settings/ai",
        data={
            "base_url": "https://example.com/v1",
            "model": "fake-model",
            "api_key": "sk-test-secret-1234",
        },
    )
    monkeypatch.setattr("cut_list.iface.web.build_model_client", lambda config: ReviewModel())
    created = client.post("/app/run", data={**PRODUCT["sample"], "source": "test"}, follow_redirects=False)
    plan_id = created.headers["location"].rsplit("/", 1)[-1]

    consent = client.get(f"/app/plans/{plan_id}/review")
    assert consent.status_code == 200
    assert "会发送" in consent.text and "不会发送" in consent.text
    assert "sk-test-secret-1234" not in consent.text

    refused = client.post(f"/app/plans/{plan_id}/review", data={}, follow_redirects=False)
    assert refused.status_code == 400
    assert "没有向模型发请求" in refused.text

    started = client.post(
        f"/app/plans/{plan_id}/review",
        data={"confirm_send": "yes", "config_fingerprint": _fp()},
        follow_redirects=False,
    )
    assert started.status_code == 303
    review_url = started.headers["location"]
    page = client.get(review_url)
    assert page.status_code == 200
    assert "不可直接开料" in page.text
    assert "P5-01" in page.text
    assert "开料复核单" in page.text
    review_id = review_url.split("?")[0].rsplit("/", 1)[-1]

    saved = client.post(
        f"/app/reviews/{review_id}/memo",
        data={
            "memo_title": "交接版复核单",
            "memo_body": "## 当前排布\n12 件已排，1 件未排。",
            "expected_revision": "1",
        },
        follow_redirects=False,
    )
    assert saved.status_code == 303
    assert "复核单已保存" in client.get(saved.headers["location"]).text

    conflict = client.post(
        f"/app/reviews/{review_id}/memo",
        data={
            "memo_title": "旧页面这次编辑不能丢",
            "memo_body": "## 当前排布\n旧页面正文。",
            "expected_revision": "1",
        },
        follow_redirects=False,
    )
    assert conflict.status_code == 409
    assert "旧页面这次编辑不能丢" in conflict.text
    assert "revision_conflict" in conflict.text

    recovered = client.post(
        f"/app/reviews/{review_id}/memo",
        data={
            "memo_title": "恢复后的复核单",
            "memo_body": "## 当前排布\n12 件已排，1 件未排。",
            "expected_revision": "2",
        },
        follow_redirects=False,
    )
    assert recovered.status_code == 303

    exported = client.get(f"/app/reviews/{review_id}/export.md")
    assert exported.status_code == 200
    assert "恢复后的复核单" in exported.text
    assert "## 当前排布" in exported.text
    assert "工具轨迹" in exported.text


def test_review_model_failure_does_not_save_review(client, monkeypatch):
    client.post(
        "/app/settings/ai",
        data={
            "base_url": "https://example.com/v1",
            "model": "fake-model",
            "api_key": "sk-test-secret-1234",
        },
    )
    created = client.post("/app/run", data={**PRODUCT["sample"], "source": "test"}, follow_redirects=False)
    plan_id = created.headers["location"].rsplit("/", 1)[-1]

    class FailModel(ReviewModel):
        def plan_trace(self, context: dict[str, Any], history: list[dict[str, Any]]) -> dict[str, Any]:
            raise ModelError("auth", "Key 被模型服务拒绝")

    monkeypatch.setattr("cut_list.iface.web.build_model_client", lambda config: FailModel())
    response = client.post(f"/app/plans/{plan_id}/review", data={"confirm_send": "yes", "config_fingerprint": _fp()})
    assert response.status_code == 200
    assert "Key 被模型服务拒绝" in response.text
    assert "复核已暂停" in response.text


class FeedbackModel(ReviewModel):
    """同一张排布里按上一步工具的真实返回或错误改选动作。"""

    def plan_trace(self, context, history):
        last = history[-1]
        if last["tool"] == "plan_context":
            return {"action": "unplaced_parts", "args": {}, "reason": "先读未排件"}
        if last["tool"] == "unplaced_parts":
            if last.get("error"):
                return {"action": "cut_basis", "args": {}, "reason": "未排件读取失败，改看开料依据"}
            count = int(last.get("result", {}).get("count", 0))
            if count > 0:
                return {
                    "action": "part_context",
                    "args": {"tag": last["result"]["primary_tag"]},
                    "reason": "读到未排件，核对第一件",
                }
            return {"action": "cut_basis", "args": {}, "reason": "工具返回无未排件，改看开料依据"}
        return {"action": "finish", "args": {}, "reason": "资料足够"}


def test_same_planner_branches_on_controlled_tool_result(monkeypatch):
    import cut_list.app.review as review_mod

    record = _record()
    real = review_mod.execute_tool
    mode = {"value": "dirty"}

    def controlled(name, args, context):
        if name == "unplaced_parts":
            if mode["value"] == "error":
                raise review_mod.ReviewError("未排件暂时不可读")
            if mode["value"] == "clean":
                return {
                    "unplaced": [],
                    "count": 0,
                    "oversize": 0,
                    "primary_tag": "",
                    "summary": "没有未排件。",
                    "limits": "",
                }
        return real(name, args, context)

    monkeypatch.setattr(review_mod, "execute_tool", controlled)
    model = FeedbackModel()

    dirty = run_review(record, model, "test-model")
    assert dirty["tool_trace"][1]["tool"] == "unplaced_parts"
    assert dirty["tool_trace"][2]["tool"] == "part_context"
    assert dirty["tool_trace"][2]["args"]["tag"] == dirty["tool_trace"][1]["result"]["primary_tag"]

    mode["value"] = "clean"
    clean = run_review(record, model, "test-model")
    assert clean["tool_trace"][1]["result"]["count"] == 0
    assert clean["tool_trace"][2]["tool"] == "cut_basis"

    mode["value"] = "error"
    failed = run_review(record, model, "test-model")
    assert "不可读" in failed["tool_trace"][1]["error"]
    assert failed["tool_trace"][2]["tool"] == "cut_basis"
