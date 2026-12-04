# 租约调度网关

接收执行请求，按任务类型分配带过期时间的租约并核对抗体回执与超时回收。

界面使用 Vue 3 + Vite + TypeScript，服务使用 FastAPI（Python）。
两边各自独立启动，前端 dev server 已关掉自动打开页面，启动后按终端打印的地址手工打开。

## 目录结构

```text
.
├── frontend/                 Vue 3 + Vite + TypeScript 前端
│   ├── src/views/WorkbenchView.vue|tsx  全部模块共享工作台
│   ├── src/data/modules.ts              18个业务模块配置
│   ├── src/api/              统一请求封装
│   └── vite.config.ts        dev server 配置（open: false）
├── backend/                  FastAPI（Python） 后端
│   ├── app/routers/resource.py  通用查询/导出/登记/动作接口
│   ├── app/services/<key>.py    每个模块独立领域逻辑
│   ├── app/services/base.py     共享服务骨架
│   └── app/store.py          内存数据仓库与示例数据
├── .gitignore
└── docker-compose.yml
```

## 启动

### 后端

```bash
cd backend
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
./run.sh
```

健康检查：`curl http://127.0.0.1:8000/api/health`

### 前端

```bash
cd frontend
npm ci
npm run dev
```

前端默认监听 `http://127.0.0.1:5173/`，dev server 不会自动打开浏览器，
需要自己访问。`/api` 由 vite 代理到后端 `http://127.0.0.1:8000`。

## 业务模块

| 模块 | 目录 | 业务对象 | 主要字段 |
| --- | --- | --- | --- |
| 接收端点 | `endpoint` | 接收端点 | 端点地址、协议类型、认证方式 |
| 租约分配 | `lease` | 租约 | 租约编号、任务类型、分配时间 |
| 回执核验 | `callback` | 回执 | 回执编号、关联租约、回执状态 |
| 超时回收 | `timeout` | 超时回收 | 租约编号、超时时长、回收时间 |
| 队列管理 | `queue` | 队列 | 队列名称、最大长度、当前积压 |
| 重试策略 | `retry` | 重试策略 | 策略名称、最大次数、退避间隔 |
| 流量控制 | `throttle` | 流量控制 | 控制名称、窗口时长、请求上限 |
| 执行器状态 | `worker` | 执行器 | 执行器编号、运行状态、当前任务 |
| 路由规则 | `routing` | 路由规则 | 规则名称、匹配条件、目标队列 |
| 审计日志 | `audit` | 审计日志 | 事件时间、事件类型、租约编号 |
| 黑名单 | `blacklist` | 黑名单 | 来源标识、封禁原因、封禁时间 |
| 配额配置 | `quota` | 配额 | 配额名称、周期类型、最大调用 |
| 定时任务 | `schedule` | 定时任务 | 任务名称、cron表达式、上次执行 |
| 依赖检查 | `dependency` | 依赖检查 | 检查名称、前置任务、超时阈值 |
| 优雅停服 | `drain` | 优雅停服 | 停服时间、排空窗口、未完成任务 |
| 告警规则 | `alert` | 告警规则 | 规则名称、监控指标、告警阈值 |
| 检查点 | `checkpoint` | 检查点 | 检查点名称、快照时间、恢复位置 |
| 死信队列 | `deadletter` | 死信 | 死信编号、原始队列、失败原因 |
| 命名空间 | `namespace` | 命名空间 | 空间名称、隔离级别、资源限制 |
| 熔断规则 | `circuit` | 熔断规则 | 规则名称、失败阈值、半开探测 |

## 约定

- 全部模块共享`frontend/src/views/WorkbenchView.vue|tsx`和一套资源路由。
- 各模块的校验和状态流转位于对应的服务文件中。
- 列表接口统一返回 `{ items, total, page, size }`，动作接口统一返回 `{ ok, message }`。
- 状态流转只允许在 `app/services` 里改，路由层不做业务判断。

## 启动凭证（依赖检查 → 定时任务）

依赖检查的核验结论通过「启动凭证」交给定时任务，固定路由在通用资源路由之前注册
（`app/routers/startup.py`），跨模块写回走 `store.edit_many` 单事务。

- 前置轮次：`POST /api/dependency/rounds` 登记日结补算结果（`GET` 可查），
  同一检查+前置+轮次重送走更新；凭证按调度周期采用已补报的最新轮次，
  因此 R1 先运行却晚于 R2 补报时仍记录实际采用的轮次。
- 启动凭证：`POST /api/dependency/vouchers` 领取，记录实际采用的前置轮次、
  超时截止与未就绪前置；同一预定时刻重送只返回同一张凭证（`重复请求=true`）。
- 到点核验：`POST /api/dependency/vouchers/{id}/evaluate`，
  阈值内补齐转「可启动」；等待超过超时阈值则终止为「已超时」，
  截止之后晚到的轮次不能救活凭证，下游任务不得启动。
- 定时任务：`POST /api/schedule/run` 凭凭证启动；无凭证、等待中、已超时都拒绝，
  执行结果回写凭证与依赖待办，重试同一预定时刻只对应一个下游轮次。
- 依赖待办：`GET /api/dependency/todos` 查询，
  `POST /api/dependency/todos/{id}/recompute` 供值班员对未启动轮次补算；
  前置恢复后在新的预定时刻（如 09:20）重新办理凭证即可重新调度。
- 凭证状态：等待中 / 可启动 / 已超时 / 已执行；待办状态：待回写 / 已回写 / 已补算。
- 核验逻辑见 `app/services/dependency.py` 与 `app/services/schedule.py`，
  场景测试见 `backend/tests/test_startup_voucher.py`，前端工作台入口为「启动凭证」。
