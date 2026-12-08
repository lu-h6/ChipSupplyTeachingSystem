# 芯链 · 芯片采购实验室

芯片供应链教学项目：Java 采购工作台 + MySQL 教学业务库 + Python 智能采购助理。供应商、制造商、EDU 料号、价格与订单均为虚构样本，供课堂演示选型、比价、库存和采购流程。

## 启动

需要 Java 17+、Maven、MySQL 8+；智能体另需 Python 3.11+、Node.js 和已配置的 OpenSandbox / 模型服务。

```bash
mvn clean test package
java -jar target/ChipSupplyTeachingSystem-1.0.0.jar
```

Java 默认运行在 **http://localhost:8081**，首次启动自动创建 `chip_supply_db` 和教学样本。`8080` 留给 OpenSandbox。数据库启动失败会明确报错，不使用前端假数据兜底。

| 配置 | 默认值 / 含义 |
|---|---|
| `SERVER_PORT` | `8081` |
| `CHIP_DB_URL` | `jdbc:mysql://localhost:3306/chip_supply_db?...`，可覆盖完整 JDBC URL |
| `CHIP_DB_USER` | `root` |
| `CHIP_DB_PASSWORD` | `123456`，本地教学默认值 |
| `CHIP_DEMO_DATA` | `true`；`false` 只建表，不插入样本 |

应用使用 `src/main/resources/application.yml` 配置。Java 包名为 `com.chipsupply`，入口为 `ChipSupplyApplication`。

接口日志同时输出到启动控制台和 `logs/chipsupply.log`。每次 `/api/**` 请求会记录方法、路径、开始时间、HTTP 状态及耗时；接口异常由异常处理器记录。请求日志不读取请求体，也不打印请求头。HTTP 状态与响应 JSON 的业务 `code` 分别判断。

教学环境默认开启 MyBatis SQL 调试日志，可查看执行 SQL、绑定参数及返回行数。设置 `CHIP_SQL_LOG_LEVEL=info` 可关闭 SQL 调试日志，接口访问日志仍保留。修改日志配置或 Java 代码后需重启服务。

智能体项目位于本目录的 **ERP_OPENCLAW_bak/**，按要求只更新芯片相关 Markdown 文档，代码、配置、SQL 快照及 Vue 界面保持改造前版本：

```bash
cd ERP_OPENCLAW_bak
python -m pip install -r requirements.txt
npm --prefix frontend ci
python scripts/init_mysql.py
# 可选：使用本次启动的环境变量连接芯片 Java 服务
JAVA_API_BASE_URL=http://localhost:8081/api MCP_PORT=8001 python start_web.py
```

上述启动示例适用于 `ERP_MCP_URL` 未另行指定、8001 空闲的本机环境，不会修改 `.env`。Python 会话库仍按原配置使用 `erp_agent_db`；启动后默认助理界面为 **http://localhost:3000**，聊天 API 为 `8090`。本次恢复代码后未重启智能体或重新执行端到端联调。配置说明见 [智能体 README](ERP_OPENCLAW_bak/README.md)。

## 教学工作台

- **采购总览**：实时物料数、供应商数、本月金额、采购趋势与库存预警。
- **芯片目录**：六类物料，按名称 / MPN / 物料编码检索；查看封装、温度等级、MOQ、交期；新建物料、发起采购。
- **库存监控**：安全库存、预警筛选、入库 / 出库。数量单位为片。
- **采购订单**：分页查询、状态筛选、查看明细、创建订单和更新状态。
- **供应网络**：虚构供应商及信用评级。维护接口仍可通过 API 使用。
- **智能采购助理文档**：芯片查询、供应商比价、补货分析与订单审批的课堂示例，使用原有智能体实现。

订单状态用于记录采购进度，库存通过独立出入库接口登记；更新“已入库”不会重复记入库存。订单金额由后端根据明细重算，校验数量、单价、重复物料和 MOQ。修改订单保留原主单和物流关系；不传明细就保留原明细。

## 同一套业务数据

| 内容 | 数量 / 规则 |
|---|---|
| 芯片分类 | 微控制器、存储芯片、电源管理、模拟芯片、接口芯片、传感芯片 |
| 采购物料 | 24 条；12 个 MPN，每个 MPN 对应两家供应商 |
| 供应商 / 客户 / 员工 | 6 / 3 / 3 个虚构主体 |
| 库存 | 24 条，4 条预警；ESD 教学库位 |
| 采购订单 | 72 笔，日期相对首次初始化当天，覆盖近六个月 |
| 报价页面 | 24 页，固定版本的课堂报价快照 |

**唯一教学目录**：[docs/chip_catalog.json](docs/chip_catalog.json)。

```bash
# 生成 Java SQL、报价 HTML、智能体 Markdown 报价目录；不会连接数据库
python3 scripts/generate_chip_assets.py
# 远程或不同端口部署时指定沙箱能访问的 Java 地址
python3 scripts/generate_chip_assets.py --quote-base-url http://host.docker.internal:8081
```

生成后重新打包 Java，重启智能体以重新上传技能。生成不会覆盖正在使用的数据库；已经初始化的数据库由 `chip_dataset` 版本标记识别，重启不重复加订单或改写用户记录。需要全新课堂样本时使用一个新的空数据库，再配置 `CHIP_DB_URL`。不要把生成器当成现有库的数据同步工具。

也可手动导入（与 Java 启动使用相同 schema 和 seed）：

```bash
mysql -u root -p < docs/database_schema.sql
```

业务表继续使用 `part`、`supplier`、`purchase_order`、`order_detail`、`inventory` 等名称，Java REST `/api/parts` 等接口提供芯片业务字段。Python MCP 工具实现保持原版，可用参数以原工具 Schema 为准。生成器在 `ERP_OPENCLAW_bak` 内只更新 Markdown 报价目录；该目录原有 SQL、YAML 保留原状。新库与原系统数据库分别保留。

## 目录与验证

| 路径 | 用途 |
|---|---|
| `chip-portal/` | 原生 HTML/CSS/JavaScript 采购门户，Maven 打入 static 资源 |
| `src/main/java/com/chipsupply/` | Java 业务 API |
| `src/main/resources/db/` | 唯一运行时 schema 和生成的 seed |
| `scripts/generate_chip_assets.py` | 统一生成教学数据交付文件 |
| `ERP_OPENCLAW_bak/src/agent/` | 原 Python 实现；仅 memory/AGENTS.md 更新芯片业务说明 |
| `ERP_OPENCLAW_bak/src/skills/procurement/` | 芯片分析与报价 Markdown 文档；原 YAML 保留 |
| `ERP_OPENCLAW_bak/frontend/` | 保留原版 Vue 采购助理界面 |

```bash
mvn test
```

接口说明：[docs/API_DOCUMENTATION.md](docs/API_DOCUMENTATION.md)。
Python 原有测试命令见其 README；本轮只核对非 Markdown 文件与备份一致。上轮跨项目联调脚本与智能体截图对应已撤回的 Python 改版，不作为当前版本的验证结论，详见 [验证记录](docs/CHIP_MIGRATION_VALIDATION.md)。

本次替换的页面布局、芯片图形和教学样本在项目内生成，不依赖原商城品牌页面、商品图片或第三方网页素材。既有代码和依赖仍遵循各自授权；更换业务主题不等同于对整个项目进行权利审核。

可选启动示例使用独立 MCP 端口 `8001`，避免复用其他 ERP 项目在 `8000` 的旧业务连接；原配置文件的端口保持不变。
