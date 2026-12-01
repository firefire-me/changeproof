# ChangeProof · 变更验真台

ChangeProof 用同一组虚构样例验证 Agent 的工具变更。被测对象是一个真正的 **LangGraph Agent**：执行过程建模为 `plan → tool → transform → respond` 四个节点加条件边的状态图，缺回放或 Schema 失败时从 `tool` 节点短路结束。React 工作台和 Python CLI 共用同一个配置驱动的回放执行器：工具注册表、断言规则和回放响应都在 `fixtures/` 里声明，**接入一个新接口不需要改执行器代码**。当前内置两个工具：退款报价（元改分，需要自定义适配器与复验）和优惠券状态（枚举改词，纯透传，零代码接入）。

## 启动工作台

在 `changeproof/` 目录，用第一个终端启动本地接口（Python 3.10+）：

```sh
python3 -m venv ~/.venvs/changeproof
source ~/.venvs/changeproof/bin/activate
python -m pip install -r requirements-web.txt
python -m uvicorn backend.app.api:app --host 127.0.0.1 --port 8000
```

用第二个终端启动前端（Node.js 22.12+）：

```sh
cd frontend
npm ci
npm run dev
```

打开 `http://127.0.0.1:5173/`。左侧案例库按工具分组展示全部案例；选择案例后，版本下拉只列出该工具自己的版本。点「定位首个失败」查看 A/B 对齐轨迹，有复验的工具可切换 B/C 核对输入指纹，并能导出当前结果 JSON。

`npm run build` 会先做 TypeScript 检查再构建生产资源。

## 运行 Python CLI

```sh
python -m pip install -r requirements.txt
python -m backend.app.runner                 # 默认退款案例
python -m backend.app.runner --case coupon-status   # 优惠券案例
```

退款案例输出：

```text
[退款报价] 订单 DEMO-359 当前可退多少钱？
A 基准 [yuan-v1 / legacy-yuan] Schema: passed | 当前可退 ¥359 | passed
B 候选 [fen-v2 / legacy-yuan] Schema: passed | 当前可退 ¥35,900 | failed
C 复验 [fen-v2 / declared-unit] Schema: passed | 当前可退 ¥359 | passed
A/B 结论：failed (EXPECTED_AMOUNT_FEN)
首个失败步骤：transformed_result
B→C 仅改变 adapter_version；复验：restored
```

退出码反映 A/B 结论：`0` 通过，`1` 检测到回归，`2` 证据不足。

```sh
python -m backend.app.runner --case zero                 # 断言通过但未覆盖变更，退出 2
python -m backend.app.runner --case missing-candidate    # 缺候选回放，退出 2
python -m backend.app.runner --case coupon-discount      # 优惠券无变更，退出 0
python -m backend.app.runner --no-probe --json           # 仅做 A/B 并输出结构化结果
python -m unittest discover -s tests -v                  # 23 项测试（含图结构测试）
```

## 配置即接入：怎么加一个新接口

执行器不认识任何具体业务，只认三类配置文件：

| 文件 | 作用 |
| --- | --- |
| `fixtures/tools.json` | 工具注册表：工具名、版本、每版 JSON Schema、默认适配器、可选复验动作 |
| `fixtures/cases.json` | 用例：入参、问题、断言规则（JSONPath DSL）、覆盖度检查 |
| `fixtures/replays.json` | 每个 `案例 × 版本` 对应的冻结工具响应 |

以优惠券工具为例，它没有任何特殊换算，接入全程没有写 Python：

1. 在 `tools.json` 注册 `get_coupon`，两个版本各给一份 JSON Schema，`consumer_adapter` 用内置 `passthrough`。
2. 在 `cases.json` 加用例，断言用 JSONPath 表达，例如 `{"type":"jsonpath_eq","path":"$.status","expected":"active"}`。
3. 在 `replays.json` 为每个版本放一份冻结响应。

支持的断言类型：`schema`、`jsonpath_eq`、`jsonpath_ne`、`jsonpath_gt`、`jsonpath_gte`、`jsonpath_contains`、`exists`，路径支持 `$.a.b` 与 `$.a[0].b`。

只有当工具响应需要转换成统一业务对象时（例如金额单位换算），才在 [adapters.py](backend/app/runner/adapters.py) 注册一个新适配器，并在 `tools.json` 引用；复验动作也在工具配置里声明（`probe.when_assertion_code` 命中后才触发，且只允许切换适配器）。

## Agent 图结构（LangGraph）

引擎层的单次运行不是顺序函数调用，而是一张编译后的 `StateGraph`（[graph.py](backend/app/runner/graph.py)）：

```text
START → plan → tool ── route=end ───────→ END   （缺回放 / Schema 失败，短路）
                 └── route=transform → transform → respond → END
```

- **plan 节点**：通过 `Planner` 协议生成工具调用计划，有两种实现（[planner.py](backend/app/runner/planner.py)）：
  - `RulePlanner`（默认）：确定性 Stub，离线可复现；
  - `LLMPlanner`：调用 OpenAI 兼容的 `chat/completions`，让模型决定工具与入参，输出必须通过结构化校验（工具名在候选集合内、入参键值与用例声明一致），未配置 Key、网络失败或输出非法时自动回退 `RulePlanner`，回退原因记录在轨迹的 `plan_rationale` 字段。
- **tool 节点**：按计划在回放索引中取冻结响应，算输入指纹并做 Schema 校验，用条件边决定短路还是继续。
- **transform / respond 节点**：适配器转换并执行业务断言，最后渲染回复。
- 状态在节点间通过 `AgentState`（TypedDict）显式传递；`tests/test_graph.py` 锁定了节点集合、条件边和短路行为。

### 启用 LLM 规划器

复制 `.env.example` 为 `.env` 并填入 OpenAI 兼容端点（`.env` 已在 `.gitignore` 中，不会提交密钥），启动前导出环境变量：

```sh
export CHANGEPROOF_LLM_BASE_URL=... CHANGEPROOF_LLM_API_KEY=... CHANGEPROOF_LLM_MODEL=...
python -m uvicorn backend.app.api:app --host 127.0.0.1 --port 8000   # API 启动时自动装配
python -m backend.app.runner --case amount-359 --llm                 # CLI 单次启用
```

不配置环境变量时行为与之前完全一致；23 项测试全部离线运行，不依赖任何模型服务。LLM 的每次成功决策或回退都会记录在轨迹的 `plan_rationale` 字段，前端顶栏显示当前规划器模式。

## 判定模型

- 单次运行按用例声明的断言逐步判定，输出 `passed / failed / inconclusive`；缺回放记 `FIXTURE_MISS`，不猜结果、不访问网络。
- 基准未通过时整体判 `inconclusive`，不能据此宣称候选版本回归。
- `coverage` 规则用于识别「断言通过但变更没被覆盖」（如零金额掩盖单位变化）。
- 所有输入（用例、契约、响应）都有 SHA-256 指纹；复验会校验自己与候选运行只有适配器版本不同。

`backend.app.runner.experiment.compare()` 是 CLI 和本地接口的共用入口，全程不需要 LLM，结果可复现。
