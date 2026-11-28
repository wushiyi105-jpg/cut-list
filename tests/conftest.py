"""测试固定使用临时数据库和临时设置文件，不碰仓库里的真实记录与 Key。"""
from __future__ import annotations

import os
import tempfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

os.environ["CUT_LIST_DB"] = str(Path(tempfile.mkdtemp(prefix="cut-list-tests-")) / "test.db")


@pytest.fixture()
def client(tmp_path, monkeypatch):
    from cut_list.adapters.db import Base, SqlStore, engine

    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)

    from cut_list.iface import web
    from cut_list.iface.settings_store import SettingsStore

    monkeypatch.setattr(web, "store", SqlStore())
    monkeypatch.setattr(web, "settings_store", SettingsStore(
        tmp_path / "settings.json", tmp_path / ".settings.key"
    ))
    return TestClient(web.app)
