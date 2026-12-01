"""规划器：规则 Stub 与 LLM 两种实现，共用同一个 Planner 协议。

设计原则：
- RulePlanner 离线、确定性，是默认实现和兜底实现；
- LLMPlanner 走 OpenAI 兼容的 chat/completions，输出必须通过结构化校验，
  未配置 Key、网络失败、JSON 非法或计划不合法时一律回退 RulePlanner，
  保证回归测试离线可跑、结论可复现；
- 不引入新依赖，HTTP 用标准库 urllib，密钥只从环境变量读取、不写日志。
"""
import json
import os
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import Protocol

from .replay import Case, JsonObject

ENV_BASE_URL = "CHANGEPROOF_LLM_BASE_URL"
ENV_API_KEY = "CHANGEPROOF_LLM_API_KEY"
ENV_MODEL = "CHANGEPROOF_LLM_MODEL"
DEFAULT_TIMEOUT_SECONDS = 10


@dataclass(frozen=True)
class Plan:
    tool_name: str
    arguments: JsonObject
    occurrence: int
    rationale: str


class Planner(Protocol):
    mode: str

    def plan(self, case: Case) -> Plan:
        ...


class RulePlanner:
    """确定性 Stub：用例已声明工具与入参，规划结果固定。"""

    mode = "rule"

    def plan(self, case: Case) -> Plan:
        return Plan(
            tool_name=case.tool_name,
            arguments=dict(case.arguments),
            occurrence=1,
            rationale="case-declared-tool",
        )


class ChatClient(Protocol):
    def complete(self, messages: list[dict[str, str]]) -> str:
        ...


class OpenAICompatibleClient:
    """最小 OpenAI 兼容 chat/completions 客户端（urllib 实现，无第三方依赖）。"""

    def __init__(self, base_url: str, api_key: str, model: str, timeout: int = DEFAULT_TIMEOUT_SECONDS):
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.model = model
        self.timeout = timeout

    def complete(self, messages: list[dict[str, str]]) -> str:
        payload = json.dumps({
            "model": self.model,
            "messages": messages,
            "temperature": 0,
            "response_format": {"type": "json_object"},
        }).encode("utf-8")
        request = urllib.request.Request(
            f"{self.base_url}/chat/completions",
            data=payload,
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {self.api_key}",
            },
            method="POST",
        )
        with urllib.request.urlopen(request, timeout=self.timeout) as response:
            body = json.loads(response.read().decode("utf-8"))
        return body["choices"][0]["message"]["content"]


class LLMPlanner:
    """让模型决定调哪个工具、传什么入参；平台侧做确定性校验和兜底。"""

    def __init__(
        self,
        client: ChatClient,
        model: str,
        fallback: Planner | None = None,
        allowed_tools: tuple[str, ...] | None = None,
    ):
        self.client = client
        self.model = model
        self.fallback = fallback or RulePlanner()
        self.allowed_tools = allowed_tools
        self.mode = "llm"

    def plan(self, case: Case) -> Plan:
        try:
            raw = self.client.complete(self._messages(case))
            parsed = json.loads(raw)
            return self._validate(parsed, case)
        except (urllib.error.URLError, TimeoutError, OSError, ValueError, KeyError, TypeError) as error:
            return self._fallback(case, f"{type(error).__name__}:{error}")

    def _messages(self, case: Case) -> list[dict[str, str]]:
        allowed = list(self.allowed_tools) if self.allowed_tools else [case.tool_name]
        argument_keys = sorted(case.arguments.keys())
        system = (
            "你是 Agent 的工具规划节点。只输出一个 JSON 对象，不要输出任何解释。"
            "字段：tool_name（字符串）、arguments（对象）、occurrence（整数，固定为 1）。"
            "tool_name 必须来自给定候选；arguments 的键必须与给定参数键一致，值从用户问题中提取。"
        )
        user = json.dumps({
            "question": case.question,
            "allowed_tools": allowed,
            "argument_keys": argument_keys,
        }, ensure_ascii=False)
        return [
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ]

    def _validate(self, parsed: object, case: Case) -> Plan:
        if not isinstance(parsed, dict):
            raise ValueError("模型输出不是 JSON 对象")
        tool_name = parsed.get("tool_name")
        arguments = parsed.get("arguments")
        occurrence = parsed.get("occurrence", 1)
        allowed = self.allowed_tools or (case.tool_name,)
        if tool_name not in allowed:
            raise ValueError(f"工具名不在候选集合：{tool_name!r}")
        if not isinstance(arguments, dict) or arguments != case.arguments:
            raise ValueError("入参键值与用例声明不一致")
        if not isinstance(occurrence, int) or occurrence != 1:
            raise ValueError("occurrence 必须为整数 1")
        return Plan(tool_name, arguments, occurrence, f"llm:{self.model}")

    def _fallback(self, case: Case, reason: str) -> Plan:
        plan = self.fallback.plan(case)
        return Plan(plan.tool_name, plan.arguments, plan.occurrence, f"llm-fallback:{reason}")


def create_planner_from_env() -> Planner:
    """按环境变量装配规划器；缺少配置时返回 RulePlanner，绝不抛异常。"""
    base_url = os.environ.get(ENV_BASE_URL)
    api_key = os.environ.get(ENV_API_KEY)
    model = os.environ.get(ENV_MODEL)
    if not (base_url and api_key and model):
        return RulePlanner()
    client = OpenAICompatibleClient(base_url, api_key, model)
    return LLMPlanner(client, model)
