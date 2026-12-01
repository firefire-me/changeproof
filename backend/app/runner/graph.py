"""LangGraph 图结构：把 Agent 的执行过程显式建模为状态 + 节点 + 条件边。

流程：
    START → plan → tool ──(缺回放 / Schema 失败)──→ END
                      └──(通过)→ transform → respond → END

图本身不包含任何模型调用；规划节点通过 Planner 协议注入，
当前实现为确定性 RulePlanner，未来可替换为 LLM Planner 而图与测试不变。
"""
from dataclasses import asdict, dataclass
from typing import Any, Literal, TypedDict

from langgraph.graph import END, START, StateGraph

from .adapters import Adapter, get_adapter
from .planner import Plan, Planner, RulePlanner
from .replay import (
    MISSING,
    AssertionSpec,
    Case,
    JsonObject,
    Replay,
    Suite,
    ToolVersion,
    fingerprint,
    resolve_path,
)

Status = Literal["passed", "failed", "inconclusive"]


def json_safe(value: Any) -> Any:
    if value is MISSING:
        return None
    if isinstance(value, dict):
        return {key: json_safe(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [json_safe(item) for item in value]
    return value


@dataclass(frozen=True)
class RunInputs:
    case_sha256: str
    contract_sha256: str
    replay_sha256: str | None
    tool_name: str
    tool_version: str
    adapter_version: str
    consumer_version: str = "langgraph-tool-consumer-v1"
    execution_mode: str = "frozen-fixtures"


@dataclass(frozen=True)
class Assertion:
    code: str
    step: str
    status: Status
    expected: Any
    actual: Any


@dataclass(frozen=True)
class Run:
    inputs: RunInputs
    trace: dict[str, JsonObject]
    assertions: list[Assertion]

    @property
    def first_failure(self) -> Assertion | None:
        return next((check for check in self.assertions if check.status != "passed"), None)

    def as_report(self) -> JsonObject:
        issue = self.first_failure
        return {
            **asdict(self),
            "status": issue.status if issue else "passed",
            "first_issue": asdict(issue) if issue else None,
        }


def evaluate_assertion(spec: AssertionSpec, payload: JsonObject) -> Assertion:
    actual = resolve_path(payload, spec.path) if spec.path else MISSING
    if spec.type == "exists":
        ok = actual is not MISSING and actual is not None
    elif actual is MISSING:
        ok = False
    elif spec.type == "jsonpath_eq":
        ok = actual == spec.expected
    elif spec.type == "jsonpath_ne":
        ok = actual != spec.expected
    elif spec.type == "jsonpath_gt":
        ok = actual > spec.expected
    elif spec.type == "jsonpath_gte":
        ok = actual >= spec.expected
    elif spec.type == "jsonpath_contains":
        ok = spec.expected in actual
    else:
        raise ValueError(f"不支持的断言类型：{spec.type}")
    return Assertion(
        spec.code, spec.step, "passed" if ok else "failed",
        spec.expected, None if actual is MISSING else actual,
    )


class AgentState(TypedDict, total=False):
    suite: Suite
    case: Case
    tool_version: str
    adapter: Adapter
    version: ToolVersion
    plan: Plan
    inputs: RunInputs
    trace: dict[str, JsonObject]
    checks: list[Assertion]
    payload: JsonObject
    transformed: JsonObject
    route: Literal["transform", "end"]


def plan_node(state: AgentState, planner: Planner) -> AgentState:
    plan = planner.plan(state["case"])
    return {"plan": plan}


def tool_node(state: AgentState) -> AgentState:
    suite, case = state["suite"], state["case"]
    tool = suite.tools[case.tool_name]
    version = tool.versions[state["tool_version"]]
    adapter = state["adapter"]
    plan = state["plan"]

    replay: Replay | None = suite.replays.find(
        case.case_id, state["tool_version"], plan.tool_name, plan.arguments, plan.occurrence
    )
    inputs = RunInputs(
        case_sha256=fingerprint(json_safe(asdict(case))),
        contract_sha256=fingerprint(json_safe(asdict(version))),
        replay_sha256=replay.sha256 if replay else None,
        tool_name=plan.tool_name,
        tool_version=state["tool_version"],
        adapter_version=adapter.name,
    )
    trace: dict[str, JsonObject] = {
        "request": {"case_id": case.case_id, "question": case.question},
        "tool_call": {
            "name": plan.tool_name,
            "arguments": plan.arguments,
            "occurrence": plan.occurrence,
            "plan_rationale": plan.rationale,
        },
    }
    checks: list[Assertion] = []

    if replay is None:
        checks.append(Assertion("FIXTURE_MISS", "tool_call", "inconclusive", "matching tool response", None))
        return {"version": version, "inputs": inputs, "trace": trace, "checks": checks, "route": "end"}

    payload = dict(replay.response)
    trace["raw_tool_result"] = {"payload": payload, "version_config": version.config}
    schema_failed = False
    for spec in case.assertions:
        if spec.step == "raw_tool_result" and spec.type == "schema":
            error = version.response_error(payload)
            checks.append(
                Assertion(spec.code, spec.step, "failed" if error else "passed", "valid", error or "valid")
            )
            schema_failed = schema_failed or bool(error)

    if schema_failed:
        return {
            "version": version, "inputs": inputs, "trace": trace, "checks": checks,
            "payload": payload, "route": "end",
        }
    return {
        "version": version, "inputs": inputs, "trace": trace, "checks": checks,
        "payload": payload, "route": "transform",
    }


def transform_node(state: AgentState) -> AgentState:
    transformed = state["adapter"].transform(state["payload"], state["version"])
    trace = {**state["trace"], "transformed_result": transformed}
    checks = [
        *state["checks"],
        *(
            evaluate_assertion(spec, transformed)
            for spec in state["case"].assertions
            if spec.step == "transformed_result" and spec.type != "schema"
        ),
    ]
    return {"transformed": transformed, "trace": trace, "checks": checks}


def respond_node(state: AgentState) -> AgentState:
    final_answer = {**state["transformed"], "text": state["adapter"].render(state["transformed"])}
    trace = {**state["trace"], "final_answer": final_answer}
    checks = [
        *state["checks"],
        *(
            evaluate_assertion(spec, final_answer)
            for spec in state["case"].assertions
            if spec.step == "final_answer" and spec.type != "schema"
        ),
    ]
    return {"trace": trace, "checks": checks}


def build_agent_graph(planner: Planner) -> Any:
    builder = StateGraph(AgentState)
    builder.add_node("plan", lambda state: plan_node(state, planner))
    builder.add_node("tool", tool_node)
    builder.add_node("transform", transform_node)
    builder.add_node("respond", respond_node)
    builder.add_edge(START, "plan")
    builder.add_edge("plan", "tool")
    builder.add_conditional_edges(
        "tool",
        lambda state: state["route"],
        {"transform": "transform", "end": END},
    )
    builder.add_edge("transform", "respond")
    builder.add_edge("respond", END)
    return builder.compile()


_AGENT_GRAPH = build_agent_graph(RulePlanner())
_COMPILED_GRAPHS: dict[int, Any] = {id(_AGENT_GRAPH): _AGENT_GRAPH}


def get_agent_graph(planner: Planner) -> Any:
    """按规划器实例缓存编译后的图；同一规划器复用同一张图。"""
    key = id(planner)
    if key not in _COMPILED_GRAPHS:
        _COMPILED_GRAPHS[key] = build_agent_graph(planner)
    return _COMPILED_GRAPHS[key]


def execute_run(
    suite: Suite,
    case: Case,
    tool_version: str,
    adapter_name: str,
    planner: Planner | None = None,
) -> Run:
    adapter = get_adapter(adapter_name)
    graph = get_agent_graph(planner) if planner is not None else _AGENT_GRAPH
    final_state: AgentState = graph.invoke({
        "suite": suite,
        "case": case,
        "tool_version": tool_version,
        "adapter": adapter,
    })
    return Run(final_state["inputs"], final_state["trace"], final_state["checks"])
