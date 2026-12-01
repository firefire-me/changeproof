import argparse
import json

from .experiment import compare
from .planner import create_planner_from_env
from .replay import load_suite


def main() -> int:
    suite = load_suite()
    parser = argparse.ArgumentParser(description="本地复现工具变更对 Agent 的影响")
    parser.add_argument("--case", choices=list(suite.cases), default="amount-359")
    parser.add_argument("--baseline", help="基准工具版本，默认取工具注册表")
    parser.add_argument("--candidate", help="候选工具版本，默认取工具注册表")
    parser.add_argument("--no-probe", action="store_true", help="仅运行 A/B，不执行复验")
    parser.add_argument("--llm", action="store_true", help="启用 LLM 规划器（读取 CHANGEPROOF_LLM_* 环境变量，失败自动回退规则）")
    parser.add_argument("--json", action="store_true", help="输出结构化结果、断言和轨迹")
    args = parser.parse_args()
    planner = create_planner_from_env() if args.llm else None

    case = suite.cases[args.case]
    tool = suite.tools[case.tool_name]
    baseline_version = args.baseline or tool.default_baseline
    candidate_version = args.candidate or tool.default_candidate
    for version in (baseline_version, candidate_version):
        if version not in tool.versions:
            parser.error(f"工具 {case.tool_name} 没有版本 {version}")

    report = compare(
        suite, args.case, baseline_version, candidate_version,
        auto_probe=not args.no_probe, planner=planner,
    )

    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print(f'[{tool.title}] 规划器：{report["planner_mode"]} | {report["case"]["question"]}')
        rows = [("A 基准", report["baseline"]), ("B 候选", report["candidate"])]
        if report["probe"]:
            rows.append(("C 复验", report["probe"]["run"]))
        for label, run in rows:
            inputs = run["inputs"]
            answer = run["trace"].get("final_answer", {}).get("text", "未到达最终回复")
            schema = next((check["status"] for check in run["assertions"] if check["code"] == "RESPONSE_SCHEMA"), "未验证")
            print(f'{label} [{inputs["tool_version"]} / {inputs["adapter_version"]}] '
                  f'Schema: {schema} | {answer} | {run["status"]}')
        reason = f' ({report["reason"]})' if report["reason"] else ""
        print(f'A/B 结论：{report["status"]}{reason}')
        if report["first_failed_step"]:
            print(f'首个失败步骤：{report["first_failed_step"]}')
        if report["probe"]:
            print(f'B→C 仅改变 adapter_version；复验：{report["probe"]["status"]}')

    return {"passed": 0, "failed": 1, "inconclusive": 2}[report["status"]]


if __name__ == "__main__":
    raise SystemExit(main())
