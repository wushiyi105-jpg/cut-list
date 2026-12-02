"""OpenAI 兼容 Chat Completions 适配器；第三方请求只在这里发生。"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import httpx

from cut_list.ports.model_client import ModelError

ROOT = Path(__file__).resolve().parents[2]


class OpenAICompatibleClient:
    def __init__(self, base_url: str, model: str, api_key: str, timeout: float = 45.0,
                 transport: httpx.BaseTransport | None = None) -> None:
        if not base_url.startswith(("https://", "http://")):
            raise ModelError("bad_base_url", "API 地址必须以 http:// 或 https:// 开头")
        self.base_url = base_url.rstrip("/")
        self.model = model
        self._api_key = api_key
        self._timeout = timeout
        self._transport = transport
        self._prompt = (ROOT / "prompts" / "cut_list_extract.md").read_text("utf-8")
        self._prompts = {
            "plan": (ROOT / "prompts" / "cut-list_plan.md").read_text("utf-8"),
            "judge": (ROOT / "prompts" / "cut-list_judge.md").read_text("utf-8"),
            "explain": (ROOT / "prompts" / "cut-list_explain.md").read_text("utf-8"),
            "generate": (ROOT / "prompts" / "cut-list_generate.md").read_text("utf-8"),
        }

    def _endpoint(self) -> str:
        if self.base_url.endswith("/chat/completions"):
            return self.base_url
        return f"{self.base_url}/chat/completions"

    def _request(self, payload: dict[str, Any]) -> dict[str, Any]:
        headers = {"Authorization": f"Bearer {self._api_key}", "Content-Type": "application/json"}
        try:
            with httpx.Client(timeout=self._timeout, transport=self._transport) as client:
                response = client.post(self._endpoint(), headers=headers, json=payload)
        except httpx.TimeoutException as exc:
            raise ModelError("timeout", "模型超时；输入已保留，可继续手填或稍后重试") from exc
        except httpx.RequestError as exc:
            raise ModelError("network", "连不上模型地址；检查 Base URL 和网络后重试") from exc
        if response.status_code in (401, 403):
            raise ModelError("auth", "模型鉴权失败；请在模型设置里替换 Key")
        if response.status_code == 429:
            raise ModelError("rate_limit", "模型限流；输入已保留，稍后重试或先手填")
        if response.status_code >= 400:
            raise ModelError("provider_error", f"模型返回 HTTP {response.status_code}；请检查模型名和地址")
        try:
            return response.json()
        except ValueError as exc:
            raise ModelError("bad_response", "模型没有返回 JSON") from exc

    @staticmethod
    def _content(data: dict[str, Any]) -> str:
        try:
            content: Any = data["choices"][0]["message"]["content"]
        except (KeyError, IndexError, TypeError) as exc:
            raise ModelError("bad_response", "模型响应缺少 choices[0].message.content") from exc
        if not isinstance(content, str) or not content.strip():
            raise ModelError("bad_response", "模型返回了空内容")
        return content.strip()

    @staticmethod
    def _json_object(content: str) -> dict[str, Any]:
        text = content.strip()
        fence = re.search(r"```(?:json)?\s*(\{.*\})\s*```", text, re.S)
        if fence:
            text = fence.group(1)
        try:
            value = json.loads(text)
        except json.JSONDecodeError as exc:
            raise ModelError("bad_json", "模型输出的字段不是有效 JSON；可重新生成或手填") from exc
        if not isinstance(value, dict):
            raise ModelError("bad_json", "模型输出必须是 JSON 对象")
        return value

    def propose_cut_list(self, text: str) -> dict[str, Any]:
        if not text.strip():
            raise ModelError("empty", "没有收到要提取的说明")
        if len(text) > 8000:
            raise ModelError("too_long", "说明超过 8000 字；请删减后重试")
        payload = {
            "model": self.model,
            "temperature": 0,
            "max_tokens": 1800,
            "response_format": {"type": "json_object"},
            "messages": [
                {"role": "system", "content": self._prompt},
                {"role": "user", "content": text},
            ],
        }
        return self._json_object(self._content(self._request(payload)))

    def _chat_json(self, kind: str, payload: dict[str, Any], max_tokens: int = 1600) -> dict[str, Any]:
        body = {
            "model": self.model,
            "temperature": 0,
            "max_tokens": max_tokens,
            "response_format": {"type": "json_object"},
            "messages": [
                {"role": "system", "content": self._prompts[kind]},
                {"role": "user", "content": json.dumps(payload, ensure_ascii=False)},
            ],
        }
        return self._json_object(self._content(self._request(body)))

    def plan_trace(self, context: dict[str, Any], history: list[dict[str, Any]]) -> dict[str, Any]:
        return self._chat_json("plan", {"context": context, "history": history}, max_tokens=500)

    def judge_trace(self, context: dict[str, Any], history: list[dict[str, Any]]) -> dict[str, Any]:
        return self._chat_json("judge", {"context": context, "history": history}, max_tokens=1200)

    def explain_trace(
        self, context: dict[str, Any], history: list[dict[str, Any]], judgment: dict[str, Any],
    ) -> dict[str, Any]:
        return self._chat_json(
            "explain", {"context": context, "history": history, "judgment": judgment}, max_tokens=1200,
        )

    def generate_memo(
        self, context: dict[str, Any], history: list[dict[str, Any]],
        judgment: dict[str, Any], explanation: dict[str, Any],
    ) -> dict[str, Any]:
        return self._chat_json(
            "generate",
            {"context": context, "history": history, "judgment": judgment, "explanation": explanation},
            max_tokens=1800,
        )

    def test_connection(self) -> None:
        payload = {"model": self.model, "messages": [{"role": "user", "content": "ping"}], "max_tokens": 1}
        self._request(payload)


__all__ = ["OpenAICompatibleClient"]
