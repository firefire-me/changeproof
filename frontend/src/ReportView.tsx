import {
  ArrowDownRight, ArrowRight, CircleAlert, CircleCheck, CircleHelp, CodeXml, Fingerprint,
  GitCompareArrows, Repeat2,
} from "lucide-react";
import { useRef, useState } from "react";
import {
  assertionLabels, defaultStep, reasonLabels, statusLabels, steps,
  type Report, type ResultStatus, type Run, type StepKey,
} from "./experiment";

const statusIcons = { passed: CircleCheck, failed: CircleAlert, inconclusive: CircleHelp };

export function StatusBadge({ status, label }: { status: ResultStatus; label?: string }) {
  const Icon = statusIcons[status];
  return <span className={`status-badge ${status}`}><Icon size={13} />{label ?? statusLabels[status]}</span>;
}

function RunSummary({ letter, label, run }: { letter: string; label: string; run: Run }) {
  const answer = run.trace.final_answer?.text;
  const schema = run.assertions.find((item) => item.code === "RESPONSE_SCHEMA");
  return (
    <article className={`run-summary ${run.status}`}>
      <div className="run-heading">
        <span className="run-letter">{letter}</span>
        <h3>{label}</h3>
        <StatusBadge status={run.status} />
      </div>
      <div className={`run-amount ${answer ? "" : "no-amount"}`}>
        {answer ?? "未到达最终回复"}
      </div>
      <div className="run-foot">
        <code>{run.inputs.tool_version}</code>
        <span>Schema {schema ? statusLabels[schema.status] : "未验证"}</span>
      </div>
    </article>
  );
}

function displayValue(value: unknown) {
  if (value === null || value === undefined) return "—";
  return typeof value === "string" ? value : JSON.stringify(value);
}

function StepLane({ letter, label, run, step }: { letter: string; label: string; run: Run; step: StepKey }) {
  const payload = run.trace[step];
  const checks = run.assertions.filter((assertion) => assertion.step === step);
  return (
    <div className="step-lane">
      <div className="lane-heading">
        <span className="run-letter">{letter}</span>
        <strong>{label}</strong>
        <code>{run.inputs.tool_version}</code>
      </div>
      {payload ? <pre>{JSON.stringify(payload, null, 2)}</pre>
        : <div className="no-step">此运行未到达该步骤。</div>}
      {checks.map((check) => (
        <div className={`assertion ${check.status}`} key={check.code}>
          <div className="assertion-heading">
            <strong>{assertionLabels[check.code] ?? check.code}</strong>
            <StatusBadge status={check.status} />
          </div>
          <code className="assertion-code">{check.code}</code>
          <dl className="assertion-values">
            <div><dt>期望</dt><dd>{displayValue(check.expected)}</dd></div>
            <div><dt>实际</dt><dd>{displayValue(check.actual)}</dd></div>
          </dl>
        </div>
      ))}
    </div>
  );
}

function TracePanel({ report }: { report: Report }) {
  const [step, setStep] = useState<StepKey>(() => defaultStep(report));
  const [compareProbe, setCompareProbe] = useState(false);
  const heading = useRef<HTMLHeadingElement>(null);
  const probeRun = compareProbe ? report.probe?.run : undefined;
  const left = probeRun ? report.candidate : report.baseline;
  const right = probeRun ?? report.candidate;
  const diagnosticStep = report.first_failed_step ?? report.candidate.first_issue?.step ?? report.baseline.first_issue?.step;
  const selectedLabel = steps.find((item) => item.key === step)?.label;

  function openIssue() {
    if (!diagnosticStep) return;
    setStep(diagnosticStep);
    heading.current?.focus();
  }

  return (
    <section className="trace-panel surface" aria-labelledby="trace-heading">
      <div className="panel-heading">
        <div className="heading-icon"><GitCompareArrows size={18} /></div>
        <div className="heading-copy">
          <h2 id="trace-heading">双轨迹对照</h2>
          <p>两次运行按执行步骤对齐</p>
        </div>
        {report.probe ? (
          <div className="mode-switch" role="group" aria-label="选择对照组">
            <button type="button" aria-pressed={!compareProbe} onClick={() => setCompareProbe(false)}>A / B</button>
            <button type="button" aria-pressed={compareProbe} onClick={() => setCompareProbe(true)}>B / C</button>
          </div>
        ) : null}
      </div>

      {report.reason ? (
        <div className={`diagnostic ${report.status}`}>
          <CircleAlert size={18} />
          <p><strong>{report.status === "failed" ? "发现回归" : "证据不足"}</strong>
            <span>{reasonLabels[report.reason] ?? report.reason}</span></p>
          {diagnosticStep ? (
            <button type="button" className="text-button" onClick={openIssue}>
              {report.first_failed_step ? "定位首个失败" : "查看对应步骤"} <ArrowDownRight size={14} />
            </button>
          ) : null}
        </div>
      ) : null}

      <div className="steps" role="group" aria-label="执行步骤">
        {steps.map((item, index) => (
          <button type="button" className={item.key === report.first_failed_step ? "issue-step" : undefined}
            key={item.key} aria-pressed={step === item.key} onClick={() => setStep(item.key)}>
            <span className="step-number">{String(index + 1).padStart(2, "0")}</span>
            {item.label}
            {item.key === report.first_failed_step ? <span className="step-indicator" aria-label="首个失败步骤" /> : null}
          </button>
        ))}
      </div>

      <div className="step-detail">
        <div className="step-title">
          <h3 ref={heading} tabIndex={-1}>{selectedLabel}</h3><code>{step}</code>
        </div>
        <div className="step-lanes">
          <StepLane letter={probeRun ? "B" : "A"} label={probeRun ? "候选" : "基准"} run={left} step={step} />
          <StepLane letter={probeRun ? "C" : "B"} label={probeRun ? "复验" : "候选"} run={right} step={step} />
        </div>
      </div>
    </section>
  );
}

export function ReportView({ report }: { report: Report }) {
  const { probe } = report;
  const sameReplay = probe && report.candidate.inputs.replay_sha256 !== null
    && probe.run.inputs.replay_sha256 === report.candidate.inputs.replay_sha256;
  const sameContract = probe && probe.run.inputs.contract_sha256 === report.candidate.inputs.contract_sha256;

  return (
    <>
      <section className="results" aria-label="运行结果">
        <RunSummary letter="A" label="基准" run={report.baseline} />
        <RunSummary letter="B" label="候选" run={report.candidate} />
        {probe ? <RunSummary letter="C" label="复验" run={probe.run} /> : null}
      </section>
      <TracePanel report={report} />
      {probe ? (
        <section className="probe-panel surface" aria-labelledby="probe-heading">
          <div className="panel-heading">
            <div className="heading-icon"><Repeat2 size={18} /></div>
            <div className="heading-copy">
              <h2 id="probe-heading">单变量复验</h2>
              <p>原始 A/B 结论保留，复验单独记录</p>
            </div>
            <StatusBadge status={probe.run.status} label={probe.status === "restored" ? "断言已恢复" : "断言未恢复"} />
          </div>
          {Object.entries(probe.changed_inputs).map(([name, { before, after }]) => (
            <div className="probe-change" key={name}>
              <span><CodeXml size={17} /> {name === "adapter_version" ? "切换适配器" : name}</span>
              <code>{before}</code><ArrowRight size={15} /><code>{after}</code>
            </div>
          ))}
          <details className="fingerprints">
            <summary><Fingerprint size={15} /> 输入指纹
              {sameReplay && sameContract ? <span>工具契约和响应一致</span> : null}
            </summary>
            <dl>
              <dt>B · 工具响应 SHA-256</dt><dd>{report.candidate.inputs.replay_sha256 ?? "—"}</dd>
              <dt>C · 工具响应 SHA-256</dt><dd>{probe.run.inputs.replay_sha256 ?? "—"}</dd>
              <dt>B · 工具契约 SHA-256</dt><dd>{report.candidate.inputs.contract_sha256}</dd>
              <dt>C · 工具契约 SHA-256</dt><dd>{probe.run.inputs.contract_sha256}</dd>
            </dl>
          </details>
        </section>
      ) : null}
    </>
  );
}
