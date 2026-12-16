# Ozon 订单导入系统（MySQL 独立版）

把 Ozon 后台导出的三份 PDF（拣货单 / 根据商品 / 标签）自动解析成结构化订单，
校验数量后写入 **自建 MySQL 数据库**，并生成批次台账、SKU 销量和库存预警报表。

> **完全独立、零外部依赖**
> 本项目自带独立的数据库 `ozon_import`、独立的商品表与订单表，不读取任何外部表格、
> 不写入任何第三方系统，也不包含任何凭据文件。
> 一条命令建库、一条命令导入、一条命令出报表，可独立部署、独立演示。

---

## 一、它能解决什么问题

跨境店铺每天要从 Ozon 后台导出三份 PDF 人工核对再录单，重复劳动且容易错行。
本系统把这些步骤固化成一条可重复执行的流水线：

```
Ozon 三份 PDF  →  解析货号/数量  →  三方数量校验  →  SKU 匹配商品库
                →  事务写入订单/明细/库存流水  →  归档 PDF  →  生成报表
```

处理一批 4 个 SKU、5 件商品的文件，从解析到入库约 1 秒；重复运行不会产生重复订单。

> **数据声明**：仓库内所有商品、货号、价格、库存、批次号、仓库名均为
> `tools/make_sample_pdfs.py` 与 `sql/02_demo_goods.sql` 生成的虚构数据
> （统一 `NX-` 前缀），不含任何真实企业经营数据、客户信息或第三方凭据。

---

## 二、技术栈

| 层 | 选型 |
|---|---|
| 语言 | Python 3.10+ |
| PDF 解析 | pdfplumber（按文字坐标取列，非 OCR） |
| 数据库 | MySQL 8.x / MariaDB 10.6+，InnoDB |
| 驱动 | PyMySQL（参数化查询） |
| 报表 | 纯 HTML + CSS（自包含，可离线打开） |
| 测试 | 自带 14 项自检脚本，无需额外框架 |

---

## 三、数据库设计

五张表 + 两个视图，全部在独立库 `ozon_import` 内：

```
goods 商品主数据
  ↑                    ↑
  │                    │
order_items 订单明细 ──┴── orders 订单主表 ── import_batches 批次台账
  │                                              ↑
  └── inventory_log 库存流水 ────────────────────┘
```

| 表 | 职责 | 关键设计 |
|---|---|---|
| `import_batches` | 批次台账 | `fingerprint` 唯一：三份 PDF 的内容哈希，幂等键；`status` 状态机 |
| `orders` | 订单主表 | `order_no` 唯一；关联批次，级联删除 |
| `order_items` | 订单明细 | `(batch_id, sku, note)` 唯一防重复；`amount` 为生成列；`qty > 0` 约束 |
| `goods` | 商品主数据 | SKU 主键；库存、安全库存、状态枚举 |
| `inventory_log` | 库存流水 | 每次导入写一条负向变动，可回溯 |

视图 `v_batch_summary`、`v_sku_sales` 直接给报表用，报表层不再写复杂 SQL。

---

## 四、核心机制

**1. 严格按列解析，不从标题猜货号**
只取 PDF 右侧「货号列 / 数量列」的文字坐标。商品标题里的 `48 шт`、`IP20`、`220V`
不会被误当成货号或数量——这是人工录单最容易出错的地方。

**2. 三方数量校验**
`文件名件数 = PDF 页眉件数 = 逐行解析合计`，三者必须完全一致，否则整批锁定、
只记录拒绝原因，一行都不写库。

**3. SKU 匹配只有唯一命中才采纳**
归一化（去横杠/空格/大小写）→ 颜色后缀拆分 → 短后缀拆分 → 唯一模糊匹配。
`NX-EL-202BLK` 会拆成 `NX-EL-202` 并写入备注「黑色」；
`NX-HM-102` 已在商品库里，则精确命中、不做拆分；多个候选一律不猜，列出候选让人工确认。

**4. 幂等导入**
同一批文件跑多少次，指纹都相同，第二次直接跳过；明细表还有唯一约束兜底。
网络中断、重复执行、文件改名重跑都不会产生重复订单。

**5. 事务 + 状态机**
订单、明细、库存流水在同一事务内写入，任一步失败整体回滚。
批次状态：`parsed → importing → imported → archived`，异常时 `rejected`。

**6. 归档留痕**
入库成功后三份 PDF 自动移入 `samples/archive/`，重名自动加序号，避免重复处理。

---

## 五、目录结构

```
ozon_mysql_system/
├── src/
│   ├── config.py        配置（路径、数据库连接，全部支持环境变量）
│   ├── db.py            连接管理与事务上下文
│   ├── pdf_parser.py    批次发现、页眉解析、货号列/数量列严格解析
│   ├── sku_resolver.py  SKU 归一化、变体拆分、唯一模糊匹配
│   ├── importer.py      幂等导入、事务写入、归档
│   ├── reporter.py      控制台摘要 + HTML 报表
│   └── cli.py           命令行入口
├── sql/
│   ├── 01_schema.sql    建库建表 + 视图
│   └── 02_demo_goods.sql 演示商品数据
├── tools/
│   └── make_sample_pdfs.py  生成脱敏样例 PDF
├── tests/
│   └── run_checks.py    14 项核心逻辑自检
├── samples/
│   ├── inbox/           待处理 PDF
│   └── archive/         已处理 PDF
├── output/              报表、日志、数据库证据
├── requirements.txt
└── run.sh / run.bat     一键启动
```

---

## 六、快速开始

### 1. 建库

```bash
mysql -u root -p < sql/01_schema.sql
mysql -u root -p < sql/02_demo_goods.sql

# 创建专用账号（示例）
CREATE USER 'ozon_app'@'localhost' IDENTIFIED BY '你的密码';
GRANT ALL PRIVILEGES ON ozon_import.* TO 'ozon_app'@'localhost';
```

### 2. 配置连接

```bash
cp .env.example .env      # 按需修改
```

或直接通过环境变量传入：`DB_HOST / DB_PORT / DB_USER / DB_PASSWORD / DB_NAME`。

### 3. 样例 PDF

`samples/archive/` 已自带 2 个虚构批次的成品 PDF，把它们复制到 `samples/inbox/` 即可直接跑。
需要重新生成（例如想改商品或件数）时：

```bash
python3 tools/make_sample_pdfs.py   # 依赖本机 chromium，用于把 HTML 渲染成 PDF
```

### 4. 运行

```bash
./run.sh import --dry-run    # 只解析校验，不写库
./run.sh import              # 正式导入
./run.sh report              # 终端报表 + output/report.html
./run.sh status              # 批次状态统计
```

Windows 用 `run.bat import` 等，参数相同。

---

## 七、已实际运行的结果

| 项目 | 结果 |
|---|---|
| 样例批次 1 | `ozon-20260210-C__5`：4 个 SKU / 5 件，校验 5=5=5，入库金额 147.80 |
| 样例批次 2 | `ozon-20260211-D__4`：3 个 SKU / 4 件，校验 4=4=4，入库金额 108.30 |
| 合计 | 2 个批次 / 9 件 / 256.10 |
| 幂等重跑 | 同批文件再次运行提示「该批次已入库，跳过」，订单数不变 |
| 核心自检 | 14 项全部通过（解析、三方校验、SKU 匹配、指纹） |
| 库存预警 | `NX-EL-201`、`NX-OF-402` 两条低于安全线被识别 |

证据文件：`output/import_run.log`、`output/idempotent_check.log`、`output/tests.log`、
`output/db_evidence.txt`、`output/report.html`、`output/report_screenshot.png`。

---

## 八、设计取舍与已知限制

**为什么按坐标取列，而不是用正则全文匹配**
商品标题里全是数字——`300ml`、`0.5mm`、`A4`、`10支`——全文正则很容易把这些当成货号或数量。
改成按表头定位列边界、只取右侧两列文字，误判基本消失。

**为什么直连 MySQL，不引 ORM**
五张表、十几条 SQL，引 ORM 只会多一层调试成本和部署依赖。
参数化查询 + 事务上下文已经够用，出问题能直接看到原始 SQL。

**为什么用文件指纹做幂等，而不是订单号**
导出文件里没有稳定订单号，文件名还会被人工改名。三份文件的内容哈希对"同一批"更敏感，
改名重跑照样能识别，不需要依赖任何人自觉。

**为什么单进程跑，没上消息队列**
一批 5～10 件、单次 1 秒左右，上队列是过度设计。等到每天几百批时，
把 `import` 子命令改成常驻轮询即可，表结构不用动。

**已知限制（写在明面上）**
- 一次只扫一个收件目录，多店铺要拆成多实例或多库；
- PDF 版式一改（列位置变化），表头锚点要同步调整；
- 库存流水只记变动，没有期初结存，月度盘点要另做快照；
- 报表是静态 HTML，没有分页，几千行以上会明显变慢。

---

## 九、打包成可执行文件（可选）

Python 项目本身不需要编译即可运行。若需要交付单个可执行文件：

```bash
pip install pyinstaller
pyinstaller -F -n ozon-import src/cli.py
```

生成的 `dist/ozon-import(.exe)` 可直接在目标机器运行，仍通过环境变量读取数据库配置。

---

## 十、边界说明

- **全部样例均为脚本生成的虚构数据**：商品名、货号（`NX-*`）、价格、库存、
  批次号、仓库名、日期都由 `tools/make_sample_pdfs.py` 与 `sql/02_demo_goods.sql` 造出，
  不涉及任何真实店铺、真实客户或历史订单。
- 接入自己的店铺只需把 Ozon 后台导出的三份 PDF 按
  `ozon-<批次>__<件数>.pdf / -1.pdf / -2.pdf` 放入 `samples/inbox/`。
- 数据库连接信息通过环境变量注入；示例账号 `ozon_app` 的密码仅为本机演示用，部署时请自行更换。
- 不含任何第三方平台 API 凭据，运行过程中不向任何外部服务发起请求。
- 商品库中的价格字段为统一的 `price`（DECIMAL），不绑定任何特定币种，可自行按业务约定使用。
