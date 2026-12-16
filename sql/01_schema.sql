-- ============================================================
-- 01_schema.sql
-- Ozon 订单导入系统（MySQL 独立版）数据库结构
--
-- 重要说明：
--   本库为全新独立库 `ozon_import`，与任何第三方系统、外部表格
--   均无关联，不读写任何外部数据源。
--   兼容 MySQL 8.x / MariaDB 10.6+
-- ============================================================

CREATE DATABASE IF NOT EXISTS ozon_import
  DEFAULT CHARACTER SET utf8mb4
  COLLATE utf8mb4_general_ci;

USE ozon_import;

DROP VIEW  IF EXISTS v_sku_sales;
DROP VIEW  IF EXISTS v_batch_summary;
DROP TABLE IF EXISTS inventory_log;
DROP TABLE IF EXISTS order_items;
DROP TABLE IF EXISTS orders;
DROP TABLE IF EXISTS import_batches;
DROP TABLE IF EXISTS goods;

-- ------------------------------------------------------------
-- 1. 商品主数据
-- ------------------------------------------------------------
CREATE TABLE goods (
  sku           VARCHAR(40)   NOT NULL COMMENT '商品货号（业务主键）',
  product_name  VARCHAR(200)  NOT NULL COMMENT '产品名称',
  category      VARCHAR(60)   NOT NULL DEFAULT '未分类' COMMENT '类目',
  color         VARCHAR(30)   NOT NULL DEFAULT '' COMMENT '颜色',
  price         DECIMAL(10,2) NOT NULL DEFAULT 0.00 COMMENT '售价',
  stock_qty     INT           NOT NULL DEFAULT 0 COMMENT '当前库存',
  safety_stock  INT           NOT NULL DEFAULT 5 COMMENT '安全库存',
  status        ENUM('在售','下架','缺货') NOT NULL DEFAULT '在售' COMMENT '状态',
  created_at    DATETIME      NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT '创建时间',
  PRIMARY KEY (sku),
  KEY idx_goods_category (category),
  KEY idx_goods_status (status)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='商品主数据表';

-- ------------------------------------------------------------
-- 2. 导入批次台账 —— 幂等控制的核心
--    同一批 3 个 PDF 的指纹唯一，重复运行不会重复入库
-- ------------------------------------------------------------
CREATE TABLE import_batches (
  id             BIGINT       NOT NULL AUTO_INCREMENT COMMENT '批次ID',
  batch_label    VARCHAR(80)  NOT NULL COMMENT '批次标识，如 ozon-20260210-C__5',
  fingerprint    CHAR(64)     NOT NULL COMMENT '三份PDF内容哈希，幂等键',
  file_total     INT          NOT NULL COMMENT '文件名声明件数',
  pdf_total      INT              NULL COMMENT 'PDF页眉声明件数',
  parsed_total   INT              NULL COMMENT '逐行解析件数',
  status         ENUM('parsed','importing','imported','archived','rejected')
                              NOT NULL DEFAULT 'parsed' COMMENT '批次状态机',
  reject_reason  VARCHAR(300) NOT NULL DEFAULT '' COMMENT '拦截原因',
  created_at     DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT '创建时间',
  imported_at    DATETIME         NULL COMMENT '入库完成时间',
  PRIMARY KEY (id),
  UNIQUE KEY uk_batch_fingerprint (fingerprint),
  KEY idx_batch_status (status),
  KEY idx_batch_label (batch_label)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='导入批次台账';

-- ------------------------------------------------------------
-- 3. 订单主表（一个批次一张订单）
-- ------------------------------------------------------------
CREATE TABLE orders (
  id          BIGINT      NOT NULL AUTO_INCREMENT COMMENT '订单ID',
  batch_id    BIGINT      NOT NULL COMMENT '所属导入批次',
  order_no    VARCHAR(60) NOT NULL COMMENT '订单号/批次号',
  platform    VARCHAR(20) NOT NULL DEFAULT 'Ozon' COMMENT '平台',
  order_date  DATE        NOT NULL COMMENT '下单日期',
  warehouse   VARCHAR(60) NOT NULL DEFAULT '' COMMENT '发货仓库',
  total_qty   INT         NOT NULL DEFAULT 0 COMMENT '订单总件数',
  status      ENUM('待发货','已发货','已完成','已取消') NOT NULL DEFAULT '待发货' COMMENT '订单状态',
  created_at  DATETIME    NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT '创建时间',
  PRIMARY KEY (id),
  UNIQUE KEY uk_order_no (order_no),
  KEY idx_order_batch (batch_id),
  KEY idx_order_date (order_date),
  CONSTRAINT fk_order_batch FOREIGN KEY (batch_id)
      REFERENCES import_batches(id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='订单主表';

-- ------------------------------------------------------------
-- 4. 订单明细（一个批次内 同SKU+同备注 只有一行）
-- ------------------------------------------------------------
CREATE TABLE order_items (
  id          BIGINT        NOT NULL AUTO_INCREMENT COMMENT '明细ID',
  order_id    BIGINT        NOT NULL COMMENT '所属订单',
  batch_id    BIGINT        NOT NULL COMMENT '所属批次（冗余，便于按批次查询）',
  sku         VARCHAR(40)   NOT NULL COMMENT '商品货号',
  qty         INT           NOT NULL COMMENT '数量',
  unit_price  DECIMAL(10,2) NOT NULL DEFAULT 0.00 COMMENT '单价',
  amount      DECIMAL(12,2) GENERATED ALWAYS AS (qty * unit_price) STORED COMMENT '金额（数量×单价）',
  note        VARCHAR(100)  NOT NULL DEFAULT '' COMMENT '备注（颜色/变体）',
  created_at  DATETIME      NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT '创建时间',
  PRIMARY KEY (id),
  UNIQUE KEY uk_batch_sku_note (batch_id, sku, note),
  KEY idx_item_order (order_id),
  KEY idx_item_sku (sku),
  CONSTRAINT chk_item_qty CHECK (qty > 0),
  CONSTRAINT fk_item_order FOREIGN KEY (order_id)
      REFERENCES orders(id) ON DELETE CASCADE,
  CONSTRAINT fk_item_batch FOREIGN KEY (batch_id)
      REFERENCES import_batches(id) ON DELETE CASCADE,
  CONSTRAINT fk_item_goods FOREIGN KEY (sku)
      REFERENCES goods(sku) ON DELETE RESTRICT
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='订单明细表';

-- ------------------------------------------------------------
-- 5. 库存流水（每次导入产生的出库记录，可回溯）
-- ------------------------------------------------------------
CREATE TABLE inventory_log (
  id          BIGINT      NOT NULL AUTO_INCREMENT COMMENT '流水ID',
  batch_id    BIGINT      NOT NULL COMMENT '所属批次',
  sku         VARCHAR(40) NOT NULL COMMENT '商品货号',
  change_qty  INT         NOT NULL COMMENT '变动数量：出库为负',
  reason      VARCHAR(30) NOT NULL DEFAULT '订单出库' COMMENT '变动原因',
  created_at  DATETIME    NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT '变动时间',
  PRIMARY KEY (id),
  KEY idx_log_batch (batch_id),
  KEY idx_log_sku (sku),
  CONSTRAINT fk_log_batch FOREIGN KEY (batch_id)
      REFERENCES import_batches(id) ON DELETE CASCADE,
  CONSTRAINT fk_log_goods FOREIGN KEY (sku)
      REFERENCES goods(sku) ON DELETE RESTRICT
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='库存变动流水';

-- ------------------------------------------------------------
-- 6. 报表视图
-- ------------------------------------------------------------
CREATE VIEW v_batch_summary AS
SELECT  b.id            AS batch_id,
        b.batch_label,
        b.status,
        b.file_total,
        b.pdf_total,
        b.parsed_total,
        o.order_no,
        o.order_date,
        COUNT(i.id)     AS sku_count,
        COALESCE(SUM(i.qty), 0)    AS total_qty,
        COALESCE(SUM(i.amount), 0) AS total_amount
FROM    import_batches b
LEFT JOIN orders o      ON o.batch_id = b.id
LEFT JOIN order_items i ON i.batch_id = b.id
GROUP BY b.id, b.batch_label, b.status, b.file_total,
         b.pdf_total, b.parsed_total, o.order_no, o.order_date;

CREATE VIEW v_sku_sales AS
SELECT  g.sku,
        g.product_name,
        g.category,
        COUNT(DISTINCT i.batch_id) AS batch_count,
        COALESCE(SUM(i.qty), 0)    AS total_qty,
        COALESCE(SUM(i.amount), 0) AS total_amount,
        g.stock_qty,
        g.safety_stock
FROM    goods g
LEFT JOIN order_items i ON i.sku = g.sku
GROUP BY g.sku, g.product_name, g.category, g.stock_qty, g.safety_stock;
