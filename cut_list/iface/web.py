"""FastAPI + Jinja 页面装配。业务计算在 domain，模型在 adapters。"""

from __future__ import annotations

import csv
import io
import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from html import escape
from pathlib import Path
from typing import Any
from uuid import uuid4

from fastapi import FastAPI, Form, Request
from fastapi.responses import HTMLResponse, JSONResponse, PlainTextResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from pydantic import BaseModel
from starlette.concurrency import run_in_threadpool

from cut_list.adapters.db import init_db, store
from cut_list.adapters.model_api import OpenAICompatibleClient
from cut_list.app import review_task
from cut_list.app.assistant import generate_draft
from cut_list.app.review import ReviewError, review_markdown
from cut_list.app.service import execute
from cut_list.domain.layout import DomainError
from cut_list.iface.config import PRODUCT
from cut_list.iface.settings_store import SettingsError, SettingsStore
from cut_list.ports.model_client import ModelClient, ModelError

ROOT = Path(__file__).resolve().parents[2]
SETTINGS_PATH = ROOT / "data" / "settings.json"
settings_store = SettingsStore(SETTINGS_PATH)
TEMPLATES = Jinja2Templates(directory=str(ROOT / "templates"))
TEMPLATES.env.globals["config_fingerprint"] = (
    lambda: review_task.config_fingerprint(settings_store.ai_config() or {})
)
TEMPLATES.env.globals["current_destination"] = lambda: review_task.destination_label(settings_store.ai_config() or {})
TEMPLATES.env.globals["current_model"] = lambda: (settings_store.ai_config() or {}).get("model", "")
TEMPLATES.env.globals["p"] = PRODUCT
try:
    _dist_version = __import__("importlib.metadata", fromlist=["version"]).version
    PRODUCT["version"] = _dist_version(PRODUCT.get("slug") or PRODUCT["name"].lower())
except Exception:
    pass


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    init_db()
    yield


app = FastAPI(title="Cut List", lifespan=lifespan)
app.mount("/static", StaticFiles(directory=str(ROOT / "static")), name="static")


class DraftRequest(BaseModel):
    text: str = ""


def build_model_client(config: dict[str, str]) -> ModelClient:
    timeout = float(os.getenv("CUT_LIST_AI_TIMEOUT", "45"))
    return OpenAICompatibleClient(config["base_url"], config["model"], config["api_key"], timeout=timeout)


def _model_error(code: str, message: str) -> dict[str, str]:
    return {"code": code, "message": message}


def _make_draft(text: str) -> tuple[dict[str, Any] | None, dict[str, str] | None, dict[str, Any]]:
    view = settings_store.ai_view()
    if not view["configured"]:
        return (
            None,
            _model_error("not_configured", "尚未保存完整的模型地址、模型名和 Key；输入已保留，可继续手填。"),
            view,
        )
    try:
        config = settings_store.ai_config()
        if config is None:
            return None, _model_error("not_configured", "模型 Key 无法读取；请重新录入。"), view
        draft = generate_draft(text, build_model_client(config), model_label=config["model"])
    except ModelError as exc:
        return None, _model_error(exc.code, exc.message), view
    except SettingsError as exc:
        return None, _model_error("settings_error", str(exc)), view
    return draft, None, view


def _save_draft(text: str, draft: dict[str, Any]) -> str:
    draft_id = "draft-" + uuid4().hex[:10]
    result = {
        "title": "AI 字段草稿",
        "summary": draft["summary"],
        "metrics": [],
        "sections": [],
        **draft,
    }
    store.save("assistant-draft", "draft", draft["fields"], result, draft_id)
    return draft_id


def _review_error(code: str, message: str) -> dict[str, str]:
    return {"code": code, "message": message}


def _review_page(
    rec: dict[str, Any],
    *,
    memo_title: str | None = None,
    memo_body: str | None = None,
    conflict: bool = False,
    error: dict[str, str] | None = None,
    notice: str = "",
    revision: int | None = None,
) -> dict[str, Any]:
    review = rec["result"]
    memo = dict(review.get("memo") or {})
    if memo_title is not None:
        memo["title"] = memo_title
    if memo_body is not None:
        memo["body"] = memo_body
    return {
        "rec": rec,
        "review": review,
        "memo": memo,
        "revision": revision if revision is not None else int(review.get("revision", 1) or 1),
        "conflict": conflict,
        "error": error,
        "notice": notice,
    }


@app.get("/", response_class=HTMLResponse)
def landing(request: Request):
    sample = execute(PRODUCT["sample"])["result"]
    return TEMPLATES.TemplateResponse(request, "landing.html", {"sample": sample})


@app.get("/app", response_class=HTMLResponse)
def workbench(request: Request):
    if request.query_params.get("draft"):
        return RedirectResponse(f"/app/plans/new?draft={request.query_params['draft']}", status_code=303)
    latest = store.latest("cut-list")
    records = store.list("cut-list", 6)
    return TEMPLATES.TemplateResponse(request, "index.html", {"latest": latest, "records": records})


@app.get("/app/plans/new", response_class=HTMLResponse)
def plan_new(request: Request):
    values: dict[str, str] = {}
    draft = None
    draft_id = request.query_params.get("draft")
    if draft_id:
        rec = store.get(draft_id)
        if rec and rec["kind"] == "assistant-draft":
            draft = rec
            values = {name: str(value) for name, value in rec["fields"].items()}
    elif request.query_params.get("copy"):
        source = store.get(request.query_params["copy"])
        if source and source["kind"] == "cut-list":
            values = {item["name"]: str(source["fields"].get(item["name"], "")) for item in PRODUCT["fields"]}
    elif request.query_params.get("sample"):
        values = dict(PRODUCT["sample"])
    return TEMPLATES.TemplateResponse(
        request,
        "new.html",
        {
            "values": values,
            "draft": draft,
            "error": None,
            "sample": PRODUCT["sample"],
        },
    )


@app.post("/app/run")
async def run_product(request: Request):
    form = await request.form()
    fields = {}
    for item in PRODUCT["fields"]:
        fields[item["name"]] = str(form.get(item["name"], ""))
    try:
        data = execute(fields)
        store.save("cut-list", data["status"], data["fields"], data["result"], data["id"])
    except DomainError as exc:
        return TEMPLATES.TemplateResponse(
            request,
            "new.html",
            {
                "values": fields,
                "draft": None,
                "error": str(exc),
                "sample": PRODUCT["sample"],
            },
            status_code=400,
        )
    return RedirectResponse(f"/app/plans/{data['id']}", status_code=303)


@app.get("/app/plans", response_class=HTMLResponse)
@app.get("/app/records", response_class=HTMLResponse)
def record_list(request: Request):
    return TEMPLATES.TemplateResponse(request, "list.html", {"records": store.list("cut-list", 40)})


@app.get("/app/plans/{record_id}", response_class=HTMLResponse)
@app.get("/app/records/{record_id}", response_class=HTMLResponse)
def record_detail(request: Request, record_id: str):
    rec = store.get(record_id)
    if rec is None:
        return PlainTextResponse("记录不存在", status_code=404)
    return TEMPLATES.TemplateResponse(request, "record.html", {"rec": rec})


def _review_source(record_id: str) -> dict[str, Any] | None:
    rec = store.get(record_id)
    if rec is None or rec["kind"] != "cut-list" or not rec["result"].get("sheets") or not rec["result"].get("layout"):
        return None
    return rec


def _drive_task(state: dict[str, Any], rec: dict[str, Any], config: dict[str, str]) -> dict[str, Any]:
    def save(st: dict[str, Any], expected: int) -> None:
        review_task.save_task(st, expected)

    state = review_task.drive(state, rec, build_model_client(config), config, save)
    if state["status"] == "done" and not state.get("review_id"):
        _save_completed_review(state)
        return state
    expected = int(state["version"])
    state["version"] = expected + 1
    review_task.save_task(state, expected)
    return state


def _save_completed_review(state: dict[str, Any]) -> str:
    if state.get("review_id"):
        return str(state["review_id"])
    review = dict(state.get("result") or {})
    review["revision"] = 1
    review_id = f"review-{state['task_id']}"
    store.save("cut-list-review", "ok", {"plan_id": state["run_id"], "consent": "yes"}, review, review_id)
    expected = int(state["version"])
    state["version"] = expected + 1
    state["review_id"] = review_id
    review_task.save_task(state, expected)
    return review_id


@app.get("/app/plans/{record_id}/review", response_class=HTMLResponse)
def review_consent(request: Request, record_id: str):
    rec = _review_source(record_id)
    if rec is None:
        return PlainTextResponse("这张排布不能做 AI 复核；旧版记录请先重排", status_code=404)
    return TEMPLATES.TemplateResponse(
        request,
        "review_consent.html",
        {
            "rec": rec,
            "ai": settings_store.ai_view(),
            "error": None,
        },
    )


@app.post("/app/plans/{record_id}/review")
async def review_run(request: Request, record_id: str):
    rec = _review_source(record_id)
    if rec is None:
        return PlainTextResponse("这张排布不能做 AI 复核；旧版记录请先重排", status_code=404)
    form = await request.form()
    if str(form.get("confirm_send") or "") != "yes":
        return TEMPLATES.TemplateResponse(
            request,
            "review_consent.html",
            {
                "rec": rec,
                "ai": settings_store.ai_view(),
                "error": _review_error("not_confirmed", "没有确认发送范围；没有向模型发请求。"),
            },
            status_code=400,
        )
    view = settings_store.ai_view()
    if not view["configured"]:
        return TEMPLATES.TemplateResponse(
            request,
            "review_consent.html",
            {
                "rec": rec,
                "ai": view,
                "error": _review_error("not_configured", "尚未保存完整的模型地址、模型名和 Key；排布没有变化。"),
            },
            status_code=422,
        )
    try:
        config = settings_store.ai_config()
        if config is None or str(form.get("config_fingerprint") or "") != review_task.config_fingerprint(config):
            return PlainTextResponse("确认页已过期；请重新打开确认页后再发送。", status_code=409)
        if config is None:
            raise ReviewError("模型 Key 无法读取；请重新录入。")
        token = str(rec.get("created_at") or record_id)
        state = review_task.new_task(rec, config, f"review:{record_id}:{token}", token)
        state, _created = review_task.create_task(state)
        if state["status"] == "done":
            return RedirectResponse(f"/app/reviews/{_save_completed_review(state)}?created=1", status_code=303)
        state = await run_in_threadpool(_drive_task, state, rec, config)
        if state["status"] != "done":
            return RedirectResponse(f"/app/review-tasks/{state['task_id']}", status_code=303)
        return RedirectResponse(f"/app/reviews/{_save_completed_review(state)}?created=1", status_code=303)
    except ModelError as exc:
        return TEMPLATES.TemplateResponse(
            request,
            "review_consent.html",
            {
                "rec": rec,
                "ai": view,
                "error": _review_error(exc.code, exc.message),
            },
            status_code=422,
        )
    except (ReviewError, SettingsError) as exc:
        return TEMPLATES.TemplateResponse(
            request,
            "review_consent.html",
            {
                "rec": rec,
                "ai": view,
                "error": _review_error("review_error", str(exc)),
            },
            status_code=422,
        )


@app.get("/app/review-tasks/{task_id}", response_class=HTMLResponse)
def review_task_page(request: Request, task_id: str):
    state = review_task.get_task(task_id)
    if state is None:
        return PlainTextResponse("复核任务不存在", status_code=404)
    return TEMPLATES.TemplateResponse(
        request, "review_task.html", {"task": state, "rec": _review_source(str(state["run_id"]))}
    )


@app.post("/app/review-tasks/{task_id}/advance")
def review_task_advance(task_id: str):
    state = review_task.get_task(task_id)
    if state is None:
        return RedirectResponse("/app/plans", status_code=303)
    rec = _review_source(str(state["run_id"]))
    config = settings_store.ai_config()
    if rec is None or config is None:
        return RedirectResponse(f"/app/review-tasks/{task_id}", status_code=303)
    if state["status"] == "done":
        return RedirectResponse(f"/app/reviews/{_save_completed_review(state)}?created=1", status_code=303)
    if state["status"] in ("paused", "failed"):
        try:
            review_task.resume_task(state)
        except review_task.TaskConflict:
            pass
        state = review_task.get_task(task_id) or state
    try:
        state = _drive_task(state, rec, config)
    except review_task.TaskConflict:
        state = review_task.get_task(task_id) or state
    if state["status"] == "done":
        return RedirectResponse(f"/app/reviews/{_save_completed_review(state)}?created=1", status_code=303)
    return RedirectResponse(f"/app/review-tasks/{task_id}", status_code=303)


@app.post("/app/review-tasks/{task_id}/cancel")
def review_task_cancel(task_id: str):
    state = review_task.get_task(task_id)
    if state is not None and state["status"] in ("running", "paused", "failed"):
        try:
            review_task.cancel_task(state, int(state["version"]))
        except review_task.TaskConflict:
            pass
    return RedirectResponse(f"/app/review-tasks/{task_id}", status_code=303)


@app.post("/app/review-tasks/{task_id}/reconfirm")
def review_task_reconfirm(task_id: str, config_fingerprint: str = Form("")):
    state = review_task.get_task(task_id)
    if state is None:
        return RedirectResponse("/app/plans", status_code=303)
    config = settings_store.ai_config()
    if config is None:
        return RedirectResponse(f"/app/review-tasks/{task_id}", status_code=303)
    if state["status"] != "config_changed":
        return RedirectResponse(f"/app/review-tasks/{task_id}", status_code=303)
    if config_fingerprint != review_task.config_fingerprint(config):
        return PlainTextResponse("确认页已过期；请重新打开任务页后再确认。", status_code=409)
    expected = int(state["version"])
    state["version"] = expected + 1
    state["status"] = "running"
    state["config_fingerprint"] = review_task.config_fingerprint(config)
    state["destination"] = review_task.destination_label(config)
    state["model_label"] = config["model"]
    state["deadline_at"] = (datetime.now(timezone.utc) + review_task.TASK_TTL).isoformat()
    state["last_error"] = ""
    review_task.save_task(state, expected)
    return RedirectResponse(f"/app/review-tasks/{task_id}", status_code=303)


@app.post("/app/review-tasks/{task_id}/resume")
def review_task_resume(task_id: str):
    state = review_task.get_task(task_id)
    if state is not None:
        try:
            review_task.resume_task(state)
        except review_task.TaskConflict:
            pass
    return review_task_advance(task_id)


@app.get("/app/reviews/{review_id}", response_class=HTMLResponse)
def review_detail(request: Request, review_id: str):
    rec = store.get(review_id)
    if rec is None or rec["kind"] != "cut-list-review":
        return PlainTextResponse("复核记录不存在", status_code=404)
    return TEMPLATES.TemplateResponse(
        request,
        "review.html",
        _review_page(
            rec,
            notice=(
                "模型已完成复核。"
                if request.query_params.get("created") == "1"
                else "复核单已保存。"
                if request.query_params.get("saved") == "1"
                else ""
            ),
        ),
    )


@app.post("/app/reviews/{review_id}/memo")
async def review_memo_save(request: Request, review_id: str):
    rec = store.get(review_id)
    if rec is None or rec["kind"] != "cut-list-review":
        return PlainTextResponse("复核记录不存在", status_code=404)
    form = await request.form()
    title = str(form.get("memo_title") or "").strip()
    body = str(form.get("memo_body") or "").strip()
    try:
        expected = int(str(form.get("expected_revision") or "0"))
    except ValueError:
        expected = 0
    if not title or not body:
        return TEMPLATES.TemplateResponse(
            request,
            "review.html",
            _review_page(
                rec,
                memo_title=title,
                memo_body=body,
                error=_review_error("empty_memo", "复核单标题和正文都不能为空。"),
            ),
            status_code=400,
        )
    review = rec["result"]
    current = int(review.get("revision", 1) or 1)
    if expected != current:
        return TEMPLATES.TemplateResponse(
            request,
            "review.html",
            _review_page(
                rec,
                memo_title=title,
                memo_body=body,
                conflict=True,
                revision=current,
                error=_review_error("revision_conflict", "这个页面已过期；已保留你这次输入，并回填当前版本号。"),
            ),
            status_code=409,
        )
    memo = dict(review.get("memo") or {})
    memo["title"] = title
    memo["body"] = body
    memo["edited_at"] = datetime.now(timezone.utc).isoformat()
    review["memo"] = memo
    review["revision"] = current + 1
    if not store.update_result(review_id, review, status="ok", expected_revision=current):
        latest = store.get(review_id) or rec
        current_latest = int((latest.get("result") or {}).get("revision", 1) or 1)
        return TEMPLATES.TemplateResponse(
            request,
            "review.html",
            _review_page(
                latest,
                memo_title=title,
                memo_body=body,
                conflict=True,
                revision=current_latest,
                error=_review_error("revision_conflict", "这个页面已过期；已保留你这次输入，并回填当前版本号。"),
            ),
            status_code=409,
        )
    return RedirectResponse(f"/app/reviews/{review_id}?saved=1", status_code=303)


@app.get("/app/reviews/{review_id}/export.md", response_class=PlainTextResponse)
def review_export(review_id: str):
    rec = store.get(review_id)
    if rec is None or rec["kind"] != "cut-list-review":
        return PlainTextResponse("复核记录不存在", status_code=404)
    return PlainTextResponse(
        review_markdown(rec["result"]),
        media_type="text/markdown; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{review_id}.md"'},
    )


def _fill_cut_numbers(result: dict[str, Any]) -> None:
    """旧记录没存切序时，按图纸同样规则补算：同排从左到右、自上而下。"""
    for sheet in result.get("sheets") or []:
        placements = sheet.get("placements") or []
        ordered = sorted(placements, key=lambda item: (item.get("y", 0), item.get("x", 0), item.get("tag", "")))
        for sequence, item in enumerate(ordered, start=1):
            item["cut_no"] = sequence
        placements[:] = ordered


@app.get("/app/records/{record_id}/print", response_class=HTMLResponse)
@app.get("/app/plans/{record_id}/print", response_class=HTMLResponse)
def print_sheet(request: Request, record_id: str):
    rec = store.get(record_id)
    if rec is None:
        return PlainTextResponse("记录不存在", status_code=404)
    _fill_cut_numbers(rec["result"])
    return TEMPLATES.TemplateResponse(request, "print.html", {"rec": rec})


@app.get("/app/records/{record_id}/drawing.svg")
@app.get("/app/plans/{record_id}/drawing.svg")
def drawing_svg(record_id: str):
    rec = store.get(record_id)
    if rec is None:
        return PlainTextResponse("记录不存在", status_code=404)
    svg = _drawing_svg(rec)
    if not svg:
        return PlainTextResponse("旧记录没有可下载的结构化图纸，请重新排布", status_code=409)
    return Response(
        svg,
        media_type="image/svg+xml",
        headers={"Content-Disposition": f'attachment; filename="cut-list-{record_id}.svg"'},
    )


@app.get("/app/records/{record_id}/export.md", response_class=PlainTextResponse)
@app.get("/app/plans/{record_id}/export.md", response_class=PlainTextResponse)
def export_md(record_id: str):
    rec = store.get(record_id)
    if rec is None:
        return PlainTextResponse("记录不存在", status_code=404)
    return PlainTextResponse(
        _markdown(rec),
        media_type="text/markdown; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{record_id}.md"'},
    )


@app.get("/app/records/{record_id}/export.csv", response_class=PlainTextResponse)
@app.get("/app/plans/{record_id}/export.csv", response_class=PlainTextResponse)
def export_csv(record_id: str):
    rec = store.get(record_id)
    if rec is None:
        return PlainTextResponse("记录不存在", status_code=404)
    content = rec["result"].get("artifact", {}).get("content", "")
    if not content:
        rows = [{"label": m["label"], "value": m["value"]} for m in rec["result"].get("metrics", [])]
        out = io.StringIO()
        writer = csv.DictWriter(out, fieldnames=["label", "value"])
        writer.writeheader()
        writer.writerows(rows)
        content = out.getvalue()
    return PlainTextResponse(
        content,
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{record_id}.csv"'},
    )


def _markdown(rec: dict[str, Any]) -> str:
    lines = [f"# {rec['result']['title']}", "", rec["result"]["summary"], ""]
    for metric in rec["result"].get("metrics", []):
        lines.append(f"- **{metric['label']}**：{metric['value']}")
    for section in rec["result"].get("sections", []):
        lines += ["", f"## {section['heading']}"]
        if section.get("type") == "table":
            lines.append("| " + " | ".join(section["columns"]) + " |")
            lines.append("| " + " | ".join("---" for _ in section["columns"]) + " |")
            for row in section["rows"]:
                lines.append("| " + " | ".join(str(value) for value in row) + " |")
        elif section.get("type") == "list":
            for item in section.get("items", []):
                lines.append(f"- {item}")
        else:
            lines.append(section.get("text", ""))
    return "\n".join(lines) + "\n"


@app.get("/app/assistant", response_class=HTMLResponse)
def assistant(request: Request):
    return TEMPLATES.TemplateResponse(
        request,
        "assistant.html",
        {
            "proposal": None,
            "text": "",
            "draft_id": None,
            "error": None,
            "ai": settings_store.ai_view(),
        },
    )


@app.post("/app/assistant", response_class=HTMLResponse)
async def assistant_run(request: Request, text: str = Form("")):
    text = text.strip()
    if not text:
        return TEMPLATES.TemplateResponse(
            request,
            "assistant.html",
            {
                "proposal": None,
                "text": "",
                "draft_id": None,
                "error": _model_error("empty", "没有收到说明；输入已保留，可继续手填。"),
                "ai": settings_store.ai_view(),
            },
            status_code=400,
        )
    draft, error, view = _make_draft(text)
    if error:
        return TEMPLATES.TemplateResponse(
            request,
            "assistant.html",
            {
                "proposal": None,
                "text": text,
                "draft_id": None,
                "error": error,
                "ai": view,
            },
            status_code=422,
        )
    assert draft is not None
    draft_id = _save_draft(text, draft)
    return TEMPLATES.TemplateResponse(
        request,
        "assistant.html",
        {
            "proposal": draft,
            "text": text,
            "draft_id": draft_id,
            "error": None,
            "ai": view,
        },
    )


@app.post("/api/assistant/drafts")
def api_assistant_draft(payload: DraftRequest):
    text = payload.text.strip()
    if not text:
        return JSONResponse(status_code=400, content={"error": _model_error("empty", "text 不能为空")})
    draft, error, view = _make_draft(text)
    if error:
        return JSONResponse(status_code=422, content={"error": error, "configured": view["configured"]})
    assert draft is not None
    draft_id = _save_draft(text, draft)
    return {
        "draft_id": draft_id,
        "summary": draft["summary"],
        "fields": draft["fields"],
        "field_proposals": draft["field_proposals"],
        "missing": draft["missing"],
        "needs_review": draft["needs_review"],
        "source": draft["model"],
    }


@app.post("/api/assistant/drafts/{draft_id}/apply")
def api_apply_draft(draft_id: str):
    rec = store.get(draft_id)
    if rec is None or rec["kind"] != "assistant-draft":
        return JSONResponse(status_code=404, content={"error": _model_error("not_found", "草稿不存在")})
    return {"redirect": f"/app/plans/new?draft={draft_id}", "fields": rec["fields"], "requires_confirmation": True}


@app.get("/app/me", response_class=HTMLResponse)
def me(request: Request):
    return TEMPLATES.TemplateResponse(
        request,
        "me.html",
        {
            "settings": settings_store.read(),
            "ai": settings_store.ai_view(),
            "records": store.list("cut-list", 5),
        },
    )


@app.get("/app/settings", response_class=HTMLResponse)
def settings_page(request: Request):
    return TEMPLATES.TemplateResponse(
        request,
        "settings.html",
        {
            "settings": settings_store.read(),
            "ai": settings_store.ai_view(),
        },
    )


@app.post("/app/settings")
def save_profile(display_name: str = Form("本机用户"), unit: str = Form("mm")):
    settings_store.save_profile(display_name, unit)
    return RedirectResponse("/app/settings?saved=profile", status_code=303)


@app.get("/app/settings/ai", response_class=HTMLResponse)
def settings_ai(request: Request):
    return TEMPLATES.TemplateResponse(
        request,
        "settings_ai.html",
        {
            "settings": settings_store.read(),
            "ai": settings_store.ai_view(),
            "saved": request.query_params.get("saved") == "1",
            "key_deleted": request.query_params.get("key") == "deleted",
        },
    )


@app.post("/app/settings/ai")
def save_ai(base_url: str = Form(""), model: str = Form(""), api_key: str = Form("")):
    settings_store.save_ai(base_url, model, api_key)
    return RedirectResponse("/app/settings/ai?saved=1", status_code=303)


@app.post("/app/settings/ai/test")
def test_ai():
    try:
        config = settings_store.ai_config()
    except SettingsError:
        settings_store.mark_test(False, "settings_error")
        return RedirectResponse("/app/settings/ai", status_code=303)
    if config is None:
        settings_store.mark_test(False, "not_configured")
        return RedirectResponse("/app/settings/ai", status_code=303)
    try:
        build_model_client(config).test_connection()
    except ModelError as exc:
        settings_store.mark_test(False, exc.code)
        return RedirectResponse("/app/settings/ai", status_code=303)
    except SettingsError:
        settings_store.mark_test(False, "settings_error")
        return RedirectResponse("/app/settings/ai", status_code=303)
    settings_store.mark_test(True)
    return RedirectResponse("/app/settings/ai", status_code=303)


@app.post("/app/settings/ai/delete-key")
def delete_ai_key():
    settings_store.delete_key()
    return RedirectResponse("/app/settings/ai?key=deleted", status_code=303)


@app.get("/help", response_class=HTMLResponse)
def help_page(request: Request):
    return TEMPLATES.TemplateResponse(request, "help.html", {})


def _drawing_svg(rec: dict[str, Any]) -> str:
    """从同一份结果生成可下载的多板 SVG，不让页面另算一遍。"""
    sheets = rec.get("result", {}).get("sheets") or []
    if not sheets:
        return ""
    pad = 90
    width = max(sheet["width"] for sheet in sheets) + pad * 2
    heights = [sheet["height"] + pad * 2 + 60 for sheet in sheets]
    total = sum(heights)
    parts: list[str] = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{total}" viewBox="0 0 {width} {total}">',
        f'<rect width="{width}" height="{total}" fill="#fbf6e8"/>',
    ]
    offset = 0
    for sheet, box_height in zip(sheets, heights):
        parts.append(f'<g transform="translate(0 {offset})">')
        parts.append(
            f'<text x="{pad}" y="42" font-family="Georgia,serif" font-size="28" fill="#322a1f">'
            f"{escape(rec['result']['title'])} · {escape(sheet['name'])}</text>"
        )
        parts.append(
            f'<rect x="{pad}" y="{pad}" width="{sheet["width"]}" height="{sheet["height"]}" '
            f'fill="#f4ecd9" stroke="#8e7957" stroke-width="3"/>'
        )
        for item in sheet["placements"]:
            x, y = pad + item["x"], pad + item["y"]
            parts.append(
                f'<rect x="{x}" y="{y}" width="{item["w"]}" height="{item["h"]}" '
                f'fill="#d9c6a3" stroke="#6e5b40" stroke-width="2"/>'
            )
            parts.append(
                f'<text x="{x + 8}" y="{y + 34}" font-family="Cascadia Mono,monospace" '
                f'font-size="30" fill="#322a1f">{escape(item["tag"])}</text>'
            )
            parts.append(
                f'<text x="{x + 8}" y="{y + 66}" font-family="Cascadia Mono,monospace" '
                f'font-size="24" fill="#675b49">{item["w"]}×{item["h"]}</text>'
            )
        parts.append("</g>")
        offset += box_height
    parts.append("</svg>")
    return "\n".join(parts)
