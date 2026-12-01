import {
  ArrowDownToLine, ChevronRight, CircleAlert, Database, FlaskConical, GitCompareArrows,
  Layers3, Play, Radio, RotateCw, Settings2, Terminal,
} from "lucide-react";
import { useEffect, useRef, useState } from "react";
import {
  downloadReport, loadWorkspace, runExperiment,
  type CaseRecord, type ExperimentConfig, type Report, type ToolSummary, type Workspace,
} from "./experiment";
import { ReportView } from "./ReportView";

type Completed = { config: ExperimentConfig; report: Report };

function sameConfig(a: ExperimentConfig, b: ExperimentConfig) {
  return a.case_id === b.case_id && a.baseline_version === b.baseline_version
    && a.candidate_version === b.candidate_version && a.auto_probe === b.auto_probe;
}

function configForCase(workspace: Workspace, caseRecord: CaseRecord, autoProbe: boolean): ExperimentConfig {
  const tool = workspace.tools.find((item) => item.tool_name === caseRecord.tool_name);
  if (!tool) throw new Error(`案例 ${caseRecord.case_id} 的工具未注册`);
  return {
    case_id: caseRecord.case_id,
    baseline_version: tool.default_baseline,
    candidate_version: tool.default_candidate,
    auto_probe: autoProbe,
  };
}

export function App() {
  const [workspace, setWorkspace] = useState<Workspace>();
  const [config, setConfig] = useState<ExperimentConfig>();
  const [completed, setCompleted] = useState<Completed>();
  const [error, setError] = useState("");
  const [retry, setRetry] = useState(0);
  const [pending, setPending] = useState(false);
  const running = useRef<AbortController | null>(null);

  useEffect(() => {
    const controller = new AbortController();
    loadWorkspace(controller.signal).then((data) => {
      if (controller.signal.aborted) return;
      setWorkspace(data);
      setConfig(data.defaults);
      setCompleted({ config: data.defaults, report: data.initial_report });
    }).catch((failure: unknown) => {
      if (!controller.signal.aborted) setError((failure as Error).message);
    });
    return () => {
      controller.abort();
      running.current?.abort();
    };
  }, [retry]);

  async function execute(next: ExperimentConfig) {
    if (running.current) return;
    const controller = new AbortController();
    running.current = controller;
    setConfig(next);
    setPending(true);
    setError("");
    try {
      const report = await runExperiment(next, controller.signal);
      if (!controller.signal.aborted) setCompleted({ config: next, report });
    } catch (failure) {
      if (!controller.signal.aborted) setError((failure as Error).message);
    } finally {
      if (running.current === controller) running.current = null;
      if (!controller.signal.aborted) setPending(false);
    }
  }

  const selected = workspace?.cases.find((item) => item.case_id === config?.case_id);
  const selectedTool: ToolSummary | undefined = workspace && selected
    ? workspace.tools.find((item) => item.tool_name === selected.tool_name)
    : undefined;
  const report = completed?.config.case_id === config?.case_id ? completed?.report : undefined;
  const stale = completed && config && report && !sameConfig(completed.config, config);

  return (
    <>
      <header className="topbar">
        <div className="topbar-inner">
          <div className="brand">
            <span className="brand-icon"><GitCompareArrows size={21} strokeWidth={2.4} /></span>
            <strong>ChangeProof<span>.</span></strong>
          </div>
          <span className="topbar-divider" />
          <span className="topbar-section">实验工作台</span>
          {workspace ? (
            <span className="planner-badge" title="plan 节点当前使用的规划器">
              规划器 · {workspace.planner_mode === "llm" ? "LLM" : "规则"}
            </span>
          ) : null}
          <span className={`connection ${workspace ? "is-ready" : ""}`}>
            <Radio size={14} aria-hidden="true" />{workspace ? "本地回放" : error ? "服务未连接" : "正在连接"}
          </span>
        </div>
      </header>

      <main className="page">
        <div className="page-heading">
          <div>
            <p className="page-kicker"><Terminal size={15} aria-hidden="true" /> AGENT TOOL REGRESSION</p>
            <h1>变更验真台</h1>
            <p className="page-subtitle">复跑同一个案例，找出工具变更在哪一步影响了 Agent。</p>
          </div>
          {report ? (
            <button className="secondary-button export-button" type="button" disabled={pending}
              onClick={() => downloadReport(report)}>
              <ArrowDownToLine size={16} /> 导出结果 JSON
            </button>
          ) : null}
        </div>

        {workspace && config && selected && selectedTool ? (
          <div className="workspace">
            <aside className="case-panel surface" aria-labelledby="case-heading">
              <div className="case-heading">
                <Layers3 size={17} /><h2 id="case-heading">案例库</h2>
                <span>{String(workspace.cases.length).padStart(2, "0")}</span>
              </div>
              <div className="case-list">
                {workspace.cases.map((item, index) => (
                  <button type="button" key={item.case_id} aria-pressed={item.case_id === config.case_id}
                    disabled={pending}
                    onClick={() => {
                      if (item.case_id !== config.case_id) {
                        void execute(configForCase(workspace, item, config.auto_probe));
                      }
                    }}>
                    <span className="case-number">{String(index + 1).padStart(2, "0")}</span>
                    <span className="case-copy"><strong>{item.title}</strong><small>{item.summary}</small></span>
                    <ChevronRight size={14} className="case-chevron" />
                  </button>
                ))}
              </div>
              <div className="case-note"><Database size={15} /><span>使用固定工具响应<br />不调用外部服务</span></div>
            </aside>

            <div className="workbench">
              <section className="experiment-panel surface" aria-labelledby="experiment-heading">
                <div className="experiment-heading">
                  <div className="heading-icon"><FlaskConical size={19} /></div>
                  <div className="heading-copy">
                    <p className="experiment-id">{selectedTool.title} · {selected.tool_name}</p>
                    <h2 id="experiment-heading">{selected.question}</h2>
                  </div>
                  <span className="expected">业务断言 <strong>{selected.assertions.length} 条</strong></span>
                </div>
                <form className="controls" onSubmit={(event) => { event.preventDefault(); void execute(config); }}>
                  <div className="settings-label"><Settings2 size={16} />实验配置</div>
                  <label className="select-field">基准版本
                    <select value={config.baseline_version} disabled={pending}
                      onChange={(event) => setConfig({ ...config, baseline_version: event.target.value })}>
                      {selectedTool.versions.map(({ version }) => <option key={version}>{version}</option>)}
                    </select>
                  </label>
                  <label className="select-field">候选版本
                    <select value={config.candidate_version} disabled={pending}
                      onChange={(event) => setConfig({ ...config, candidate_version: event.target.value })}>
                      {selectedTool.versions.map(({ version }) => <option key={version}>{version}</option>)}
                    </select>
                  </label>
                  <label className="probe-toggle"><input type="checkbox" checked={config.auto_probe} disabled={pending}
                    onChange={(event) => setConfig({ ...config, auto_probe: event.target.checked })} />自动复验</label>
                  <button className="primary-button" type="submit" disabled={pending}>
                    {pending ? <RotateCw className="spinner" size={16} /> : <Play size={16} />}
                    {pending ? "运行中…" : "运行对照"}
                  </button>
                </form>
              </section>

              {error ? <div className="message error-message" role="alert"><CircleAlert size={17} />{error}</div> : null}
              {stale && !pending ? <p className="message" role="status">配置已修改，下方仍为上次结果。运行对照以更新。</p> : null}
              {!report && pending ? <div className="message" role="status"><RotateCw size={16} className="spinner" />正在运行对照…</div> : null}
              {report ? (
                <ReportView key={`${report.case.case_id}:${completed?.config.baseline_version}:${completed?.config.candidate_version}:${completed?.config.auto_probe}`}
                  report={report} />
              ) : null}
            </div>
          </div>
        ) : (
          <div className="startup surface" role={error ? "alert" : "status"}>
            {error ? <CircleAlert size={23} /> : <RotateCw className="spinner" size={23} />}
            <div><strong>{error ? "本地服务未就绪" : "正在加载案例"}</strong><p>{error || "正在读取案例并执行默认对照。"}</p></div>
            {error ? <button type="button" className="secondary-button"
              onClick={() => { setError(""); setRetry((value) => value + 1); }}>重新连接</button> : null}
          </div>
        )}
      </main>
    </>
  );
}
