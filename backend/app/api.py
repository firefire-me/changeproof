from dataclasses import asdict
from functools import lru_cache

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, ConfigDict

from .runner.experiment import compare, json_safe
from .runner.planner import create_planner_from_env
from .runner.replay import load_suite

app = FastAPI(title="ChangeProof Local API")

# 启动时装配一次：配置了 LLM 环境变量则用 LLMPlanner，否则确定性 RulePlanner
planner = create_planner_from_env()


class ExperimentRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    case_id: str = "amount-359"
    baseline_version: str | None = None
    candidate_version: str | None = None
    auto_probe: bool = True


@lru_cache(maxsize=1)
def suite():
    return load_suite()


@app.post("/api/experiments")
def run_experiment(config: ExperimentRequest):
    fixtures = suite()
    if config.case_id not in fixtures.cases:
        raise HTTPException(404, "找不到此案例。")
    case = fixtures.cases[config.case_id]
    tool = fixtures.tools[case.tool_name]
    baseline_version = config.baseline_version or tool.default_baseline
    candidate_version = config.candidate_version or tool.default_candidate
    if any(version not in tool.versions for version in (baseline_version, candidate_version)):
        raise HTTPException(422, f"所选版本不属于工具 {case.tool_name}。")
    return compare(
        fixtures, config.case_id, baseline_version, candidate_version,
        auto_probe=config.auto_probe, planner=planner,
    )


@app.get("/api/cases")
def get_workspace():
    fixtures = suite()
    first_case = next(iter(fixtures.cases.values()))
    first_tool = fixtures.tools[first_case.tool_name]
    defaults = ExperimentRequest(
        case_id=first_case.case_id,
        baseline_version=first_tool.default_baseline,
        candidate_version=first_tool.default_candidate,
    )
    return {
        "planner_mode": planner.mode,
        "cases": [json_safe(asdict(case)) for case in fixtures.cases.values()],
        "tools": [
            {
                "tool_name": tool.tool_name,
                "title": tool.title,
                "consumer_adapter": tool.consumer_adapter,
                "default_baseline": tool.default_baseline,
                "default_candidate": tool.default_candidate,
                "versions": [
                    {"version": version.version, "config": version.config}
                    for version in tool.versions.values()
                ],
            }
            for tool in fixtures.tools.values()
        ],
        "defaults": defaults.model_dump(),
        "initial_report": run_experiment(defaults),
    }
