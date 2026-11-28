from __future__ import annotations

import re
from typing import Any

from cut_list.iface.config import PRODUCT
from cut_list.ports.model_client import ModelError


class FakeModel:
    def propose_cut_list(self, text: str) -> dict[str, Any]:
        return {
            "parts": [
                {"name": "侧板", "width_mm": 600, "height_mm": 400, "quantity": 2, "grain": "顺纹", "source": "侧板 600×400mm 2块"},
                {"name": "搁板", "width_mm": 800, "height_mm": 300, "quantity": 3, "grain": "无纹", "source": "搁板 800×300mm 3块"},
            ],
            "stock": [{"name": "S1", "width_mm": 2440, "height_mm": 1220, "quantity": 2, "source": "板材 2张"}],
            "kerf_mm": 3,
            "missing": [],
            "notes": [],
        }

    def test_connection(self) -> None:
        return None


def test_landing_workbench_help_and_local_scope(client):
    assert client.get("/").status_code == 200
    assert "真实样例" in client.get("/").text
    assert client.get("/app").status_code == 200
    assert client.get("/help").status_code == 200
    assert client.get("/app/me").status_code == 200
    assert client.get("/app/settings").status_code == 200
    assert PRODUCT["scope"] == "local"
    assert "登录" not in client.get("/app").text


def test_run_detail_print_svg_exports_and_copy(client):
    response = client.post("/app/run", data={**PRODUCT["sample"], "source": "test"}, follow_redirects=False)
    assert response.status_code == 303
    url = response.headers["location"]
    assert url.startswith("/app/plans/")
    detail = client.get(url)
    assert detail.status_code == 200
    assert "打印图纸" in detail.text
    assert "件号索引" in detail.text
    assert "P5-01" in detail.text
    printed = client.get(url + "/print")
    assert printed.status_code == 200
    assert "全单：已排 12 件 · 未排 1 件（1 件超板）" in printed.text
    assert "P5-01" in printed.text and "超板" in printed.text
    assert "切序" in printed.text
    assert "切序按同排从左到右、自上而下" in printed.text
    assert client.get(url + "/drawing.svg").status_code == 200
    csv = client.get(url + "/export.csv")
    assert csv.status_code == 200
    assert csv.text.startswith("sheet,part,tag")
    md = client.get(url + "/export.md")
    assert md.status_code == 200
    assert "# 切割排布" in md.text
    record_id = url.rsplit("/", 1)[-1]
    copied = client.get(f"/app/plans/new?copy={record_id}")
    assert "P1,600,400,2,N" in copied.text


def test_settings_save_never_calls_model_and_key_stays_encrypted(client, monkeypatch):
    called = {"n": 0}

    def should_not_call(config):
        called["n"] += 1
        raise AssertionError("保存设置不应联网")

    monkeypatch.setattr("cut_list.iface.web.build_model_client", should_not_call)
    response = client.post("/app/settings/ai", data={
        "base_url": "https://example.com/v1", "model": "fake-model", "api_key": "sk-test-secret-1234",
    }, follow_redirects=False)
    assert response.status_code == 303
    assert called["n"] == 0
    from cut_list.iface import web
    raw = web.settings_store.settings_path.read_text("utf-8")
    assert "sk-test-secret-1234" not in raw
    page = client.get("/app/settings/ai")
    assert "••••1234" in page.text
    assert "sk-test-secret-1234" not in page.text
    assert "已保存" in page.text


def test_user_initiated_test_connection_and_delete_key(client, monkeypatch):
    client.post("/app/settings/ai", data={
        "base_url": "https://example.com/v1", "model": "fake-model", "api_key": "sk-test-secret-1234",
    })
    monkeypatch.setattr("cut_list.iface.web.build_model_client", lambda config: FakeModel())
    assert client.post("/app/settings/ai/test", follow_redirects=False).status_code == 303
    page = client.get("/app/settings/ai")
    assert "上次连接验证通过" in page.text
    assert client.post("/app/settings/ai/delete-key", follow_redirects=False).status_code == 303
    assert "未保存" in client.get("/app/settings/ai").text


def test_assistant_draft_backfill_then_formal_save(client, monkeypatch):
    client.post("/app/settings/ai", data={
        "base_url": "https://example.com/v1", "model": "fake-model", "api_key": "sk-test-secret-1234",
    })
    monkeypatch.setattr("cut_list.iface.web.build_model_client", lambda config: FakeModel())
    page = client.post("/app/assistant", data={"text": "侧板 600×400mm 2块，顺纹；搁板 800×300mm 3块。"})
    assert page.status_code == 200
    assert "待确认" in page.text
    assert "侧板 600×400mm × 2" in page.text
    matched = re.search(r'href="/app/plans/new\?draft=(draft-[a-z0-9]+)"', page.text)
    assert matched, page.text
    draft_id = matched.group(1)
    form = client.get(f"/app/plans/new?draft={draft_id}")
    assert "侧板,600,400,2,Y" in form.text
    fields = {
        "parts": "part,w,h,qty,grain\n侧板,600,400,2,Y\n搁板,800,300,3,N",
        "stock": "sheet,w,h,qty\nS1,2440,1220,2",
        "kerf": "3",
    }
    saved = client.post("/app/run", data=fields, follow_redirects=False)
    assert saved.status_code == 303
    detail = client.get(saved.headers["location"])
    assert "5 件已排" in detail.text


def test_model_failure_keeps_input_and_does_not_fake_draft(client, monkeypatch):
    client.post("/app/settings/ai", data={
        "base_url": "https://example.com/v1", "model": "fake-model", "api_key": "sk-test-secret-1234",
    })
    text = "侧板 600×400mm 2块，纹向忘了写"

    class AuthFail:
        def propose_cut_list(self, value: str) -> dict[str, Any]:
            raise ModelError("auth", "Key 被模型服务拒绝")

        def test_connection(self) -> None:
            raise AssertionError("不应自动测试连接")

    monkeypatch.setattr("cut_list.iface.web.build_model_client", lambda config: AuthFail())
    page = client.post("/app/assistant", data={"text": text})
    assert page.status_code == 422
    assert text in page.text
    assert "Key 被模型服务拒绝" in page.text


def test_bad_input_returns_form_error(client):
    response = client.post("/app/run", data={f["name"]: "" for f in PRODUCT["fields"]})
    assert response.status_code == 400
    assert "alert" in response.text


def test_legacy_record_is_kept_and_points_to_copy(client):
    from cut_list.iface import web
    old_result = {
        "title": "旧版排布", "summary": "旧记录没有结构化图纸。",
        "metrics": [{"label": "已排件数", "value": "3"}],
        "sections": [{"heading": "输入", "type": "text", "text": "旧板材清单"}],
    }
    web.store.save("cut-list", "partial", {"parts": "old", "stock": "old", "kerf": "3"}, old_result, "old-record")
    page = client.get("/app/records/old-record")
    assert page.status_code == 200
    assert "旧版记录" in page.text
    assert "复制参数再排" in page.text
    assert "old" in client.get("/app/plans/new?copy=old-record").text
    assert client.get("/app/records/old-record/print").status_code == 200
