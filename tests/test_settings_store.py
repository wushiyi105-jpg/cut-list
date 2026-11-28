from __future__ import annotations

import json

from cut_list.iface.settings_store import SettingsStore


def test_key_is_encrypted_and_masked(tmp_path):
    store = SettingsStore(tmp_path / "settings.json", tmp_path / ".settings.key")
    store.save_ai("https://example.com/v1", "fake-model", "sk-test-secret-1234")
    raw = (tmp_path / "settings.json").read_text("utf-8")
    assert "sk-test-secret-1234" not in raw
    data = json.loads(raw)
    assert data["schema_version"] == 2
    assert "api_key" not in data["ai"]
    assert data["ai"]["api_key_ciphertext"]
    view = store.ai_view()
    assert view["configured"] is True
    assert view["key_mask"].endswith("1234")
    assert "sk-test" not in view["key_mask"]
    assert store.ai_config()["api_key"] == "sk-test-secret-1234"


def test_blank_key_preserves_existing_and_delete_removes_it(tmp_path):
    store = SettingsStore(tmp_path / "settings.json", tmp_path / ".settings.key")
    store.save_ai("https://example.com/v1", "fake-model", "sk-first-9999")
    store.save_ai("https://example.com/v1", "fake-model-v2", "")
    assert store.ai_view()["key_mask"].endswith("9999")
    store.delete_key()
    assert store.ai_view()["has_key"] is False
    assert store.ai_config() is None


def test_legacy_plaintext_is_migrated(tmp_path):
    path = tmp_path / "settings.json"
    path.write_text(json.dumps({
        "schema_version": 1,
        "display_name": "老用户",
        "ai": {"base_url": "https://example.com/v1", "model": "old-model", "api_key": "sk-legacy-5678"},
    }), "utf-8")
    store = SettingsStore(path, tmp_path / ".settings.key")
    data = store.read()
    assert "api_key" not in data["ai"]
    assert data["ai"]["api_key_last4"] == "5678"
    assert data["ai"]["last_test_error"] == "key_migrated"
    assert "sk-legacy-5678" not in path.read_text("utf-8")
    assert store.ai_config()["api_key"] == "sk-legacy-5678"
