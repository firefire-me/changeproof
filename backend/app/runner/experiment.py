"""A/B 对照编排：两次调用同一张 LangGraph Agent 图，再决定是否单变量复验。"""
from dataclasses import asdict

from .graph import Run, json_safe, execute_run
from .planner import Planner
from .replay import JsonObject, Suite, resolve_path

STEPS = ("request", "tool_call", "raw_tool_result", "transformed_result", "final_answer")

__all__ = ["compare", "json_safe", "Run", "STEPS"]


def compare(
    suite: Suite,
    case_id: str,
    baseline_version: str,
    candidate_version: str,
    *,
    auto_probe: bool = True,
    planner: Planner | None = None,
) -> JsonObject:
    case = suite.cases[case_id]
    tool = suite.tools[case.tool_name]
    baseline = execute_run(suite, case, baseline_version, tool.consumer_adapter, planner)
    candidate = execute_run(suite, case, candidate_version, tool.consumer_adapter, planner)

    base_issue, cand_issue = baseline.first_failure, candidate.first_failure
    if base_issue:
        status, reason = "inconclusive", (
            "BASELINE_NOT_PASSED" if base_issue.status == "failed" else base_issue.code
        )
    elif cand_issue:
        status, reason = cand_issue.status, cand_issue.code
    else:
        gap = next((
            spec for spec in case.coverage
            if resolve_path(baseline.trace[spec.step], spec.path)
            == resolve_path(candidate.trace[spec.step], spec.path)
        ), None)
        status, reason = ("inconclusive", gap.code) if gap else ("passed", None)

    probe = None
    if (
        auto_probe and tool.probe and status == "failed"
        and cand_issue is not None and cand_issue.code == tool.probe.when_assertion_code
    ):
        rerun = execute_run(suite, case, candidate_version, tool.probe.adapter, planner)
        original_inputs = asdict(candidate.inputs)
        changed_inputs = {
            name: {"before": original_inputs[name], "after": value}
            for name, value in asdict(rerun.inputs).items()
            if original_inputs[name] != value
        }
        if changed_inputs.keys() != {"adapter_version"}:
            raise RuntimeError("复验只能改变适配器版本")
        probe = {
            "kind": tool.probe.kind,
            "status": "restored" if not rerun.first_failure else "not_restored",
            "changed_inputs": changed_inputs,
            "run": rerun.as_report(),
        }

    return {
        "report_version": 1,
        "planner_mode": planner.mode if planner is not None else "rule",
        "case": json_safe(asdict(case)),
        "status": status,
        "reason": reason,
        "first_failed_step": cand_issue.step if status == "failed" and cand_issue else None,
        "baseline": baseline.as_report(),
        "candidate": candidate.as_report(),
        "probe": probe,
    }
