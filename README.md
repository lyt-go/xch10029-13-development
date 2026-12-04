# 地质灾害隐患点管理系统

地质工程师、监测员和应急指挥员共同管理地质灾害隐患点巡查监测，记录变形数据和触发因素，核验预警等级后启动应急响应方案。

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
│   ├── app/routers/replacement.py  换机批次工作台专用接口（受理表/裁决/分账）
│   ├── app/services/<key>.py    每个模块独立领域逻辑
│   ├── app/services/replacement.py  换机批次、冲突裁决、受理表与读数归属核心逻辑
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
| 隐患点登记 | `hazard_point` | 隐患点 | 隐患点编号、灾害类型、地理位置 |
| 监测设备 | `monitor_device` | 仪器档案 | 设备编号、设备类型、安装位置 |
| 位移监测 | `displacement_data` | 位移数据 | 关联设备、水平位移、垂直位移 |
| 降雨记录 | `rainfall_record` | 降雨数据 | 监测站点、小时雨量、日累计雨量 |
| 巡查路线 | `patrol_route` | 巡查方案 | 路线名称、途经隐患点、巡查周期 |
| 现场检查 | `site_inspect` | 检查记录 | 检查隐患点、检查项目、检查结果 |
| 应急方案 | `emergency_plan` | 应急预案 | 方案名称、适用灾种、响应级别 |
| 疏散演练 | `evacuation_drill` | 演练记录 | 演练方案、演练区域、参与人数 |
| 预警发布 | `early_warning` | 预警信息 | 预警编号、隐患点、预警等级 |
| 避让搬迁 | `relocate_record` | 搬迁档案 | 隐患点、受威胁户数、受威胁人数 |
| 地质调查 | `geology_survey` | 调查报告 | 调查区域、地层岩性、构造特征 |
| 专家评审 | `expert_review` | 评审意见 | 评审项目、评审专家、评审意见 |
| 工程治理 | `engineering_treat` | 治理工程 | 关联隐患点、工程类型、承建单位 |
| 资金拨付 | `fund_allocate` | 资金台账 | 项目名称、资金来源、申请金额 |
| 无人机巡查 | `drone_survey` | 航拍任务 | 任务区域、飞行路线、拍摄分辨率 |
| 卫星InSAR | `satellite_insar` | 形变分析 | 分析区域、数据源、形变速率 |
| 科普宣传 | `public_education` | 宣传活动 | 活动主题、宣传形式、受众群体 |
| 值班安排 | `duty_schedule` | 值班记录 | 值班人员、值班时段、值班区域 |

## 换机批次工作台（测点换机受理）

监测设备原先是单台台账动作，没有整组换机受理能力。现新增**按换机批次批量移交设备**的工作台
（前端路由 `/replacement`，侧边栏「换机批次工作台」；通用模块 key 为 `replacement_batch`，
别名 `device_swap` / `swap_batch` / `device_handover` / `replacement` 指向同一数据），
办理确认后生成位移监测使用的**测点换机受理表**（模块 `swap_handover`，测点主数据模块 `measure_point`）。

### 场景夹具（开箱即演）

- 测点 `CD-601`「后缘主裂缝位移测位」（隐患点 `HP-25001`）：旧设备 `MD-610`、`MD-611`。
- 批次 `SW-605`：**整组换机**，已领受理号 `SL-20261204-605`，含 `MD-610→MD-612`（新机复校中）
  与 `MD-611→MD-613`（已到场）两行；初始「已受理/办理中」，现场未切换。
- 批次 `SW-606`：同一点的**单台批次**，受理号 `SL-20261204-606`，只换 `MD-611→MD-614`，新机先到。
- 同名测位陷阱：`CD-602`（`HP-25002`）与 `CD-601` 测位名称完全相同；已停用设备 `MD-25005`。

### 业务规则（后端 `app/services/replacement.py`）

1. **建批校验明确到设备**：设备不存在、已停用（如 `MD-25005`）、设备不属于目标测点
   （如把 `CD-601` 的 `MD-610` 转到 `CD-602` 同名测位）都会拒绝并在回执中点名具体设备；
   只给同名测位名称时返回 `AMBIGUOUS_POINT` 并列出全部候选测点编号。
2. **批次重投幂等**：相同 `批次编号` 重复提交直接回查原批次与受理号，`replayed=true`，不新建移交。
3. **同测点同时段唯一有效对应**：确认切换按 `(测点编号, 旧设备编号, 生效时间区间)` 裁决；
   冲突行不写受理表，回执返回在先**实际办成的一台**（批次/受理号/新旧机/生效时间）
   与**另一台仍在等待什么**（如 `MD-610` 等 `MD-612` 复校完成）。
4. **工作台可中断/恢复**：`SW-605` 受理后可「中断办理」，中断期间确认被拒绝；
   `SW-606` 到场切换后「恢复办理」`SW-605`，复校完成的行通过「标记复校完成」续作。
5. **位移按受理表判定设备有效性**：`GET /api/replacement/resolve-device` 依据生效时段回答
   某笔读数在旧机还是新机上有效；补到的旧读数走 `POST /api/replacement/supplement-reading`，
   始终按**原采集设备 + 原采集时间**入账（`入账类别=旧设备迟报`），晚于切换时刻的旧时段补录会被拒绝。
6. **新旧分账**：`GET /api/replacement/ledger?point=CD-601` 分「旧设备迟报账」「新设备采集账」
   （另有旧机常规账与归属异常待核）；设备档案在确认时联动（旧机→已停用、新机→正常运行）。
7. **按测点关联两处详情**：监测设备与位移数据均带 `测点编号`；
   `GET /api/replacement/points/{测点编号}` 聚合测点资料、设备（含停用旧机）、批次、受理表、
   位移读数与办理时间线，换机后仍可回查原测位资料；`/api/chain/hazard_point/HP-25001` 同样聚合。

### 主要接口（均返回 `{ok, message, ...}` 风格回执）

| 方法与路径 | 作用 |
| --- | --- |
| `GET /api/replacement/overview` | 工作台总览与待办/冲突行 |
| `GET /api/replacement/points` / `/points/{ref}` / `/points/{ref}/form` | 测点列表/详情/正式受理表 |
| `GET|POST /api/replacement/batches` | 批次清单（keyword/status/point）/ 建批（含 items，重投幂等，默认自动受理） |
| `POST /api/replacement/batches/{ref}/accept\|interrupt\|resume` | 受理发号 / 中断工作台 / 恢复办理 |
| `POST /api/replacement/batches/{ref}/confirm` | 确认切换，体 `{effective_time, line_ids[], remark}`，返回逐行 outcome 与裁决摘要 |
| `POST /api/replacement/batches/{ref}/lines/{line_id}/readiness` | 标记新仪器复校完成/就绪（未办设备续作） |
| `GET /api/replacement/forms` | 受理表明细台账（point/batch/status 过滤） |
| `GET /api/replacement/resolve-device?point=&device=&time=` | 按受理表判定读数有效设备 |
| `GET /api/replacement/ledger?point=` | 旧设备迟报 / 新设备采集等分账 |
| `POST /api/replacement/supplement-reading` | 补录交割前旧读数（原设备原时段） |
| `/api/replacement_batch`（通用 CRUD + `/{id}/actions`） | 通用工作台入口，动作 `受理/中断办理/恢复办理/确认切换`，动作体支持 `effective_time`、`line_ids` |

### 场景自检

```bash
# 51 项 HTTP 端到端断言（自动起临时库与 8011 端口服务，不污染 runtime/）
cd /workspace/backend && .venv/bin/python /workspace/verify/verify_scenario.py
# 5 项领域规则单元测试
cd /workspace/backend && .venv/bin/python -m unittest tests.test_replacement_domain -v
```

## 约定

- 全部模块共享`frontend/src/views/WorkbenchView.vue|tsx`和一套资源路由。
- 各模块的校验和状态流转位于对应的服务文件中。
- 列表接口统一返回 `{ items, total, page, size }`，动作接口统一返回 `{ ok, message }`。
- 状态流转只允许在 `app/services` 里改，路由层不做业务判断。
