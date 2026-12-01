export type ResultStatus = "passed" | "failed" | "inconclusive";

export type AssertionSpec = {
  step: string;
  type: string;
  code: string;
  path?: string;
  expected?: unknown;
  message?: string;
};

export type CoverageSpec = {
  step: string;
  path: string;
  code: string;
  message: string;
};

export type CaseRecord = {
  case_id: string;
  tool_name: string;
  title: string;
  summary: string;
  question: string;
  arguments: Record<string, unknown>;
  assertions: AssertionSpec[];
  coverage: CoverageSpec[];
};

export type ToolVersion = { version: string; config: Record<string, unknown> };

export type ToolSummary = {
  tool_name: string;
  title: string;
  consumer_adapter: string;
  default_baseline: string;
  default_candidate: string;
  versions: ToolVersion[];
};

export type ExperimentConfig = {
  case_id: string;
  baseline_version: string;
  candidate_version: string;
  auto_probe: boolean;
};

export const steps = [
  { key: "request", label: "用户请求" },
  { key: "tool_call", label: "工具调用" },
  { key: "raw_tool_result", label: "工具响应" },
  { key: "transformed_result", label: "转换结果" },
  { key: "final_answer", label: "最终回复" },
] as const;

export type StepKey = (typeof steps)[number]["key"];

export type Assertion = {
  code: string;
  step: StepKey;
  status: ResultStatus;
  expected: unknown;
  actual: unknown;
};

export type Run = {
  status: ResultStatus;
  first_issue: Assertion | null;
  inputs: {
    tool_name: string;
    tool_version: string;
    adapter_version: string;
    case_sha256: string;
    contract_sha256: string;
    replay_sha256: string | null;
    execution_mode: string;
  };
  trace: Partial<Record<StepKey, Record<string, unknown>>> & {
    final_answer?: Record<string, unknown> & { text?: string };
  };
  assertions: Assertion[];
};

type Probe = {
  kind: string;
  status: "restored" | "not_restored";
  changed_inputs: Record<string, { before: string; after: string }>;
  run: Run;
};

export type Report = {
  report_version: number;
  planner_mode: string;
  case: CaseRecord;
  status: ResultStatus;
  reason: string | null;
  first_failed_step: StepKey | null;
  baseline: Run;
  candidate: Run;
  probe: Probe | null;
};

export type Workspace = {
  planner_mode: string;
  cases: CaseRecord[];
  tools: ToolSummary[];
  defaults: ExperimentConfig;
  initial_report: Report;
};

export const statusLabels: Record<ResultStatus, string> = {
  passed: "通过",
  failed: "失败",
  inconclusive: "证据不足",
};

export const assertionLabels: Record<string, string> = {
  RESPONSE_SCHEMA: "响应结构校验",
  EXPECTED_AMOUNT_FEN: "金额符合业务预期",
  FIXTURE_MISS: "匹配工具回放",
  COUPON_STATUS_ACTIVE: "优惠券状态符合预期",
  COUPON_DISCOUNT_FEN: "优惠券面额符合预期",
  COUPON_HAS_DISCOUNT: "优惠券存在面额",
};

export const reasonLabels: Record<string, string> = {
  UNIT_CHANGE_NOT_EXERCISED: "两版转换结果相同，当前案例未覆盖这次变更。",
  FIXTURE_MISS: "候选版本缺少匹配的工具响应，无法判断是否回归。",
  BASELINE_NOT_PASSED: "基准未通过，当前结果不能用于判断候选版本是否回归。",
  EXPECTED_AMOUNT_FEN: "候选版的换算结果不符合独立业务预期。",
  RESPONSE_SCHEMA: "候选工具响应不符合当前版本的结构约束。",
  COUPON_STATUS_ACTIVE: "候选版返回的状态枚举不符合业务预期。",
};

const amountFormat = new Intl.NumberFormat("zh-CN", {
  style: "currency", currency: "CNY", minimumFractionDigits: 0, maximumFractionDigits: 2,
});

export function money(amountFen: number) {
  return amountFormat.format(amountFen / 100).replace("￥", "¥");
}

export function defaultStep(report: Report): StepKey {
  return report.first_failed_step ?? report.candidate.first_issue?.step
    ?? report.baseline.first_issue?.step ?? "transformed_result";
}

async function request<T>(path: string, init: RequestInit): Promise<T> {
  let response: Response;
  try {
    response = await fetch(`/api/${path}`, init);
  } catch (error) {
    if (init.signal?.aborted) throw error;
    throw new Error("无法连接本地回放服务。请启动后端后重试。");
  }
  if (!response.ok) {
    const body = await response.json().catch(() => null) as { detail?: unknown } | null;
    throw new Error(typeof body?.detail === "string" ? body.detail : "本地回放服务暂不可用，请确认后端已启动。");
  }
  if (!response.headers.get("content-type")?.includes("application/json")) {
    throw new Error("没有收到回放结果，请确认本地后端已启动。");
  }
  return response.json() as Promise<T>;
}

export function loadWorkspace(signal: AbortSignal) {
  return request<Workspace>("cases", { signal });
}

export function runExperiment(config: ExperimentConfig, signal: AbortSignal) {
  return request<Report>("experiments", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(config),
    signal,
  });
}

export function downloadReport(report: Report) {
  const url = URL.createObjectURL(new Blob([JSON.stringify(report, null, 2)], { type: "application/json" }));
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.download = `changeproof-${report.case.case_id}.json`;
  document.body.append(anchor);
  anchor.click();
  anchor.remove();
  window.setTimeout(() => URL.revokeObjectURL(url), 1000);
}
