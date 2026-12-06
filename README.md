# 风拣 · 老风琴踏板气囊漏压隔段复核

风桥礼堂维护组三位技师使用 `踏风修复记录.csv` 交接老踏风琴。手记容易混淆前风箱、储风箱和封堵阀；短时泄压被当作正常波动，且旧测迹偶被误作复测。风拣记录实物隔段、测迹、实际补缝和后续保压验收。演示为合成台架数据。

## 启动

```bash
cp .env.example .env
docker compose up -d --build --wait
docker compose exec -T backend python -m scripts.seed_demo
docker compose port gateway 80
```

五服务是 Nginx 网关、FastAPI、Python worker、PostgreSQL 和 Redis。宿主端口见 `.env.example`。网关 `/health` 与 `/openapi.json` 可直接访问。通过 `/auth/login` 获取 JWT Bearer。领域模块见 `backend/domain/`，SQL 约束在 `backend/migrations/`。本地安装后端依赖，配置 `DATABASE_URL`、`REDIS_URL`、`PROJECT_ID` 和 `JWT_SECRET`，在 backend 分别运行 `uvicorn main:app`、`python -m core.queue_worker`。播种有一台风琴、两处分隔和 48 条合成参考；自然键幂等。MIT License。

| 角色示例 | 工作 |
|---|---|
| `admin / admin-wangxu-demo` | 录资产、参考段及独立保压验收 |
| `operator / operator-wangxu-demo` | 实物隔离、测迹录入、补缝 |
| `viewer / viewer-wangxu-demo` | 查询原始轨迹、模型和签收据 |

## 当班流程

1. 09:00 查 `ORGAN-WIND` 两级气囊；前级 `BELLOWS-FEED` 须用 `VALVE-W-1`。
2. 09:15 记录隔离凭证，再录八个等距压力点。
3. 09:20 用森林诊断漏压，错误封阀的观测不能写入。
4. 09:40 写修补接缝与实际维修凭证。
5. 10:15 重新采保压，旧序列即使用新编号仍会被拒。
6. 10:30 现场保压仍掉落时验证不签，并重新量取后复核。
7. 10:50 主管按同段、同阀和独立的后续测量签收。

模型以首压归一化，提取保压比例、线性斜率、最大单跳漏压及平均漂移，按 48 树随机森林分类。每类至少十二段；保存证据训练摘要。每只气囊另设实测保压底线。测迹阶段 `before`、`hold` 定义于 `isolations.py` 和迁移；最终通过由签收表派生。

## 拆检派工

为复核"判成不漏"的修前测迹，每班最多拆三只气囊，规则实现于 `domain/teardown.py`：

1. 候选池只含 `before` 阶段、模型判 `leakage=false` 且任何班都未领取的测迹；同班同一只气囊只领一回。
2. 技师 `POST /shifts/{shift}/teardown-orders` 每次领一只，系统按"漏判风险 + 稀少加分"派综合第一，理由写入工单 `reason`。漏判风险在拆检记录每类不足三条时取判不漏概率（越贴近判界 0.50 越可疑），够数后改由拆检结论校准；稀少加分奖励以往很少拆过的掉压走势。
3. 班次名额行级串行化：两名技师同时提交领单也共用三个名额，超出即 409；有候选和余位就接着派，候选耗尽返回 404。
4. `POST /teardown-orders/{id}/result` 登记拆检结论，响应里的 `next_pick` 即按最新历史重挑的下一只；已领走的工单照旧拆，不受重挑影响。
5. 上一班晚到的拆检记录同样进入历史参与下一只挑选，名额仍记在原班（工单班次在领取时固定）。

`GET /shifts/{shift}/teardown-candidates` 查看当前未领候选的实时排名与理由，`GET /shifts/{shift}/teardown-orders` 查看本班工单、名额与拆检结论。

## 目录结构

```text
├── backend/                 FastAPI 应用、业务处理和后台任务
│   ├── main.py              应用入口，注册 API 路由并在启动时执行数据库迁移
│   ├── Dockerfile           构建 API 和 worker 共用的 Python 镜像
│   ├── requirements.txt     Python 依赖清单
│   ├── core/                运行配置、权限、数据库、审计与任务队列
│   │   ├── config.py        读取数据库、Redis 和应用运行配置
│   │   ├── auth_routes.py   登录和身份查询接口
│   │   ├── jobs.py          后台任务入队与状态查询
│   │   └── queue_worker.py  从 PostgreSQL 取任务，执行后记录结果并更新 Redis 心跳
│   ├── domain/              风琴气囊隔段台架、漏压判定及补缝复验
│   │   ├── routes.py        业务 API 的路由入口
│   │   ├── inventory.py     登记风箱、阀门及实际连接段
│   │   ├── isolations.py    保存隔段测试的压力轨迹
│   │   ├── leak_model.py    利用压力变化分析隔段漏压
│   │   ├── repair.py        登记补缝和修复后的保压复验
│   │   ├── teardown.py      每班三只气囊的拆检派工与漏判复核
│   │   ├── teardown_routes.py 拆检领单、候选排名与拆检结论接口
│   │   ├── tasks.py         为 worker 注册本项目的异步任务
│   │   └── seed.py          准备业务演示数据
│   ├── migrations/          按编号执行的 PostgreSQL 迁移，覆盖风琴部件、隔段测量和修复验收
│   │   └── 001_core.sql     创建账号、审计事件和任务队列表
│   └── scripts/             演示环境初始化命令
│       └── seed_demo.py     初始化演示账号并导入业务样例
├── gateway/                 Nginx 网关配置
│   └── default.conf         转发 HTTP 请求到 API，并限制登录频率
├── .env.example             本地启动所需的环境变量示例
└── docker-compose.yml       编排网关、API、worker、PostgreSQL 与 Redis
```
