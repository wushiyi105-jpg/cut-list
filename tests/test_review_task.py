"""复核任务：检查点重放、取消、幂等、并发与预算。"""

from __future__ import annotations

import json
from concurrent.futures import ThreadPoolExecutor

from test_review import ReviewModel

from cut_list.adapters.db import store
from cut_list.app import review as review_mod
from cut_list.app import review_task
from cut_list.app.service import execute
from cut_list.iface.config import PRODUCT
from cut_list.ports.model_client import ModelError

CONFIG = {"base_url": "https://api.example.com/v1", "model": "fake-model", "api_key": "sk-test"}


class FlakyModel(ReviewModel):
    def __init__(self, fail_times: int = 1) -> None:
        super().__init__()
        self.fail_times = fail_times
        self.plan_calls = 0

    def plan_trace(self, context, history):
        self.plan_calls += 1
        if self.plan_calls <= self.fail_times:
            raise ModelError("timeout", "模型请求超时")
        return super().plan_trace(context, history)


class CountingModel(ReviewModel):
    def __init__(self) -> None:
        super().__init__()
        self.calls = 0

    def plan_trace(self, context, history):
        self.calls += 1
        return super().plan_trace(context, history)

    def judge_trace(self, context, history):
        self.calls += 1
        return super().judge_trace(context, history)

    def explain_trace(self, context, history, judgment):
        self.calls += 1
        return super().explain_trace(context, history, judgment)

    def generate_memo(self, context, history, judgment, explanation):
        self.calls += 1
        return super().generate_memo(context, history, judgment, explanation)


def _record() -> dict:
    data = execute(PRODUCT["sample"])
    store.save("cut-list", data["status"], data["fields"], data["result"], data["id"])
    rec = store.get(data["id"])
    assert rec is not None
    return rec


def _save(state: dict, expected: int) -> None:
    review_task.save_task(state, expected)


def _drive(state: dict, rec: dict, client) -> dict:
    state = review_task.drive(state, rec, client, CONFIG, _save)
    expected = int(state["version"])
    state["version"] = expected + 1
    review_task.save_task(state, expected)
    return state


def _task(rec: dict, key: str) -> dict:
    state = review_task.new_task(rec, CONFIG, key, str(rec["created_at"]))
    created, _ = review_task.create_task(state)
    return created


def test_failure_resumes_without_replaying_finished_tool(monkeypatch):
    rec = _record()
    executed: list[str] = []
    real = review_mod.execute_tool

    def spy(name, args, context):
        executed.append(name)
        return real(name, args, context)

    monkeypatch.setattr(review_mod, "execute_tool", spy)
    model = FlakyModel(fail_times=1)
    state = _task(rec, "resume-key")

    state = _drive(state, rec, model)
    assert state["status"] == "paused"
    assert "超时" in state["last_error"]
    assert executed == ["plan_context"]
    assert len(state["journal"]) == 1

    state = review_task.resume_task(state)
    state = _drive(state, rec, model)
    assert state["status"] == "done"
    assert executed.count("plan_context") == 1
    assert state["result"]["tool_trace"][-1]["tool"] == "finish"


def test_cancel_stops_before_next_call():
    rec = _record()
    state = _task(rec, "cancel-key")
    state = _drive(state, rec, FlakyModel(fail_times=1))
    cancelled = review_task.cancel_task(state, int(state["version"]))
    model = CountingModel()
    after = _drive(cancelled, rec, model)
    assert after["status"] == "cancelled"
    assert model.calls == 0


def test_idempotency_key_reuses_task():
    rec = _record()
    first = _task(rec, "same-key")
    again, is_new = review_task.create_task(review_task.new_task(rec, CONFIG, "same-key", str(rec["created_at"])))
    assert is_new is False
    assert again["task_id"] == first["task_id"]


def test_concurrent_checkpoint_single_writer():
    rec = _record()
    state = _task(rec, "concurrent-key")
    state = review_task.drive(state, rec, FlakyModel(fail_times=1), CONFIG, _save)
    expected = int(state["version"])

    def write(mark: str):
        copy = json.loads(json.dumps(state))
        copy["last_error"] = mark
        copy["version"] = expected + 1
        try:
            review_task.save_task(copy, expected)
            return "ok"
        except review_task.TaskConflict:
            return "conflict"

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(write, ["a", "b"]))
    assert sorted(results) == ["conflict", "ok"]


def test_budget_stops_before_model_call():
    rec = _record()
    state = _task(rec, "budget-key")
    state["model_calls"] = review_task.MAX_MODEL_CALLS
    model = CountingModel()
    state = _drive(state, rec, model)
    assert state["status"] == "paused"
    assert "上限" in state["last_error"]
    assert model.calls == 0


class AlwaysTimeout(CountingModel):
    def plan_trace(self, context, history):
        self.calls += 1
        raise ModelError("timeout", "模型请求超时")


def test_failed_attempts_count_toward_budget():
    rec = _record()
    state = _task(rec, "failed-budget-key")
    model = AlwaysTimeout()
    for _ in range(review_task.MAX_MODEL_CALLS):
        state = _drive(state, rec, model)
        assert state["status"] == "paused"
        state = review_task.resume_task(state)
    assert state["attempts"] == review_task.MAX_MODEL_CALLS
    state = _drive(state, rec, model)
    assert state["status"] == "paused"
    assert "上限" in state["last_error"]
    assert model.calls == review_task.MAX_MODEL_CALLS


def test_two_drivers_same_task_only_one_calls_model():
    rec = _record()
    baseline = CountingModel()
    _drive(_task(rec, "baseline-key"), rec, baseline)
    state = _task(rec, "lease-key")
    model = CountingModel()
    start = __import__("threading").Barrier(2)

    def run() -> str:
        start.wait()
        try:
            _drive(dict(state), rec, model)
            return "done"
        except review_task.TaskConflict:
            return "conflict"

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda _: run(), range(2)))
    assert sorted(results) == ["conflict", "done"]
    assert model.calls == baseline.calls
