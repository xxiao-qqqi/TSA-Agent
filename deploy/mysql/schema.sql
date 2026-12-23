-- =============================================================================
-- TSA-Agent 数据层 MySQL 表结构（MySQL 8.0+）
-- 用途：支撑 11 家公司 × 2020-2024 年的年报/公告/财务指标/供应链/评测 QA 入库
-- 执行：mysql -uroot -p < deploy/mysql/schema.sql
-- 说明：字符集统一 utf8mb4，chunk 全文使用 ngram 分词支持中文全文检索（可选）。
-- =============================================================================

CREATE DATABASE IF NOT EXISTS tsa_agent
  DEFAULT CHARACTER SET utf8mb4
  DEFAULT COLLATE utf8mb4_0900_ai_ci;

USE tsa_agent;

-- -----------------------------------------------------------------------------
-- 1. 文档元信息：对应 IngestReport / ReportMeta，覆盖年报与违规公告
-- -----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS reports (
  report_id     VARCHAR(32)  NOT NULL COMMENT 'tsa-{sha256前12位}',
  stock_code    CHAR(6)      NOT NULL COMMENT '6位股票代码',
  company       VARCHAR(64)  NOT NULL COMMENT '公司简称',
  doc_type      VARCHAR(24)  NOT NULL DEFAULT 'annual_report' COMMENT 'annual_report/violation/chain/financial',
  year          SMALLINT     NULL COMMENT '报告期年份（非披露年份）',
  source_file   VARCHAR(255) NOT NULL COMMENT '原始文件名',
  source_path   VARCHAR(500) NULL COMMENT 'data/raw 下相对路径',
  source_url    VARCHAR(500) NULL COMMENT '巨潮下载地址',
  sha256        CHAR(64)     NOT NULL,
  page_count    INT          NOT NULL DEFAULT 0,
  parsed_pages  INT          NOT NULL DEFAULT 0,
  skipped_pages JSON         NULL,
  engine        VARCHAR(32)  NULL COMMENT 'pdf 解析引擎',
  parsed_at     DATETIME     NULL,
  created_at    DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP,
  updated_at    DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  PRIMARY KEY (report_id),
  UNIQUE KEY uk_reports_sha256 (sha256),
  KEY idx_reports_code_year (stock_code, year),
  KEY idx_reports_doc_type (doc_type),
  KEY idx_reports_company_doc (company(32), doc_type)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci
  COMMENT='文档元信息表（年报/公告）';

-- -----------------------------------------------------------------------------
-- 2. 检索 chunk：对应 DocumentChunk，全文供 ngram 全文索引（可选通道）
-- -----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS chunks (
  chunk_id     VARCHAR(32)  NOT NULL,
  report_id    VARCHAR(32)  NOT NULL,
  stock_code   CHAR(6)      NOT NULL DEFAULT '',
  company      VARCHAR(64)  NOT NULL DEFAULT '',
  doc_type     VARCHAR(24)  NOT NULL DEFAULT 'annual_report',
  year         SMALLINT     NULL,
  page         INT          NULL COMMENT '从 1 开始的页码',
  section      VARCHAR(128) NOT NULL DEFAULT '' COMMENT '章节标题',
  chunk_index  INT          NOT NULL DEFAULT 0,
  char_start   INT          NOT NULL DEFAULT 0,
  char_end     INT          NOT NULL DEFAULT 0,
  text         MEDIUMTEXT   NOT NULL,
  metadata     JSON         NULL,
  created_at   DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (chunk_id),
  KEY idx_chunks_report (report_id, chunk_index),
  KEY idx_chunks_filter (stock_code, year, doc_type),
  KEY idx_chunks_company (company(32), year),
  FULLTEXT KEY ft_chunks_text (text) WITH PARSER ngram
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci
  COMMENT='检索 chunk 表';

-- -----------------------------------------------------------------------------
-- 3. 结构化财务指标：akshare 长表（stock_code, year, indicator, value, unit）
-- -----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS financial_indicators (
  id           BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  stock_code   CHAR(6)      NOT NULL,
  company      VARCHAR(64)  NOT NULL DEFAULT '',
  year         SMALLINT     NOT NULL COMMENT '报告期年份',
  period       CHAR(8)      NOT NULL COMMENT 'YYYYMMDD，如 20241231',
  category     VARCHAR(32)  NOT NULL DEFAULT '' COMMENT '常用指标/成长能力/财务风险/营运能力',
  indicator    VARCHAR(64)  NOT NULL COMMENT '指标名称',
  value        DECIMAL(24,6) NULL,
  unit         VARCHAR(16)  NOT NULL DEFAULT '',
  source       VARCHAR(64)  NOT NULL DEFAULT '',
  fetched_at   DATETIME     NULL,
  created_at   DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (id),
  UNIQUE KEY uk_fin_code_year_ind (stock_code, year, indicator),
  KEY idx_fin_year (year),
  KEY idx_fin_indicator (indicator)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci
  COMMENT='结构化财务指标（长表）';

-- -----------------------------------------------------------------------------
-- 4. 供应链交易记录：整合 CSMAR 原表（清洗后）与年报解析补充
--    side 区分上游供应商 / 下游客户
-- -----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS supply_chain_records (
  id                        BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  side                      ENUM('supplier','customer') NOT NULL COMMENT '供应商/客户侧',
  year                      SMALLINT     NOT NULL,
  stock_code                CHAR(6)      NOT NULL COMMENT '本公司股票代码',
  stock_name                VARCHAR(64)  NOT NULL DEFAULT '',
  industry_code_std         VARCHAR(16)  NOT NULL DEFAULT '' COMMENT '统一行业代码（如 C38）',
  industry_name_std         VARCHAR(128) NOT NULL DEFAULT '',
  province                  VARCHAR(32)  NOT NULL DEFAULT '',
  city                      VARCHAR(32)  NOT NULL DEFAULT '',
  listing_status            VARCHAR(32)  NOT NULL DEFAULT '',
  counterparty              VARCHAR(200) NOT NULL COMMENT '交易对手名称',
  counterparty_stock_codes  VARCHAR(128) NOT NULL DEFAULT '' COMMENT '标准化后对手方 A 股代码（逗号分隔）',
  counterparty_hk_codes     VARCHAR(64)  NOT NULL DEFAULT '' COMMENT '港股代码',
  related_codes_raw         VARCHAR(128) NOT NULL DEFAULT '' COMMENT '源表关联方代码原值',
  related_codes             VARCHAR(128) NOT NULL DEFAULT '' COMMENT '标准化后关联方代码',
  related_hk_codes          VARCHAR(64)  NOT NULL DEFAULT '',
  amount_wan                DECIMAL(20,4) NULL COMMENT '采购额/销售额（万元）',
  ratio                     DECIMAL(10,6) NULL COMMENT '占采购/销售总额比例（小数）',
  is_internal_related       TINYINT(1)   NOT NULL DEFAULT 0 COMMENT '对手方为本公司/关联方子公司',
  counterparty_listed       TINYINT(1)   NOT NULL DEFAULT 0 COMMENT '对手方是否 A 股上市',
  is_related_party          TINYINT(1)   NOT NULL DEFAULT 0 COMMENT '是否关联交易',
  source_type               VARCHAR(32)  NOT NULL DEFAULT 'csmar_original'
                            COMMENT 'csmar_original / annual_report_parsed / manual',
  source_row                INT          NULL COMMENT 'CSMAR 源表 Excel 行号',
  source_file               VARCHAR(255) NOT NULL DEFAULT '',
  page                      INT          NULL COMMENT '年报解析页码',
  extraction_note           VARCHAR(255) NOT NULL DEFAULT '',
  created_at                DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (id),
  UNIQUE KEY uk_sc_side_year_code_cp (side, year, stock_code, counterparty),
  KEY idx_sc_code_year (stock_code, year),
  KEY idx_sc_counterparty (counterparty(64)),
  KEY idx_sc_amount (year, amount_wan)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci
  COMMENT='供应链上下游交易记录';

-- -----------------------------------------------------------------------------
-- 5. 公告/文档下载台账：年度报告与违规/问询类临时公告的抓取记录
-- -----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS announcements (
  id              BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  doc_type        VARCHAR(24)  NOT NULL COMMENT 'annual_report / violation_announcement',
  stock_code      CHAR(6)      NOT NULL,
  company         VARCHAR(64)  NOT NULL DEFAULT '',
  year            SMALLINT     NULL COMMENT '年报=报告期年份；违规公告=公告年份',
  tier            TINYINT      NULL COMMENT '违规公告等级 1/2/3',
  title           VARCHAR(500) NOT NULL,
  announcement_date DATE        NULL,
  announcement_id VARCHAR(64)  NULL COMMENT '巨潮公告 ID',
  url             VARCHAR(500) NULL,
  local_path      VARCHAR(500) NULL,
  file_size       BIGINT       NULL COMMENT '字节',
  sha256          CHAR(64)     NULL,
  status          VARCHAR(16)  NOT NULL DEFAULT 'downloaded',
  error           VARCHAR(255) NOT NULL DEFAULT '',
  downloaded_at   DATETIME     NULL,
  created_at      DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (id),
  UNIQUE KEY uk_ann_type_id (doc_type, announcement_id),
  KEY idx_ann_code_year (stock_code, year),
  KEY idx_ann_type (doc_type)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci
  COMMENT='年报/公告下载台账';

-- -----------------------------------------------------------------------------
-- 6. 评测 QA 种子集：对应 QAItem + 证据 chunk 关联
-- -----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS benchmark_qa (
  qa_id          VARCHAR(32)  NOT NULL,
  question       VARCHAR(1000) NOT NULL,
  answer         TEXT         NOT NULL,
  question_type  VARCHAR(16)  NOT NULL DEFAULT 'factual' COMMENT 'factual/numeric/comparative/reasoning',
  difficulty     VARCHAR(8)   NOT NULL DEFAULT 'medium' COMMENT 'easy/medium/hard',
  source         VARCHAR(64)  NOT NULL DEFAULT '',
  evidence_chunk_ids JSON      NULL,
  metadata       JSON         NULL,
  created_at     DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (qa_id),
  KEY idx_qa_type (question_type, difficulty)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci
  COMMENT='评测 QA 样本表';

CREATE TABLE IF NOT EXISTS qa_evidence (
  qa_id     VARCHAR(32) NOT NULL,
  chunk_id  VARCHAR(32) NOT NULL,
  PRIMARY KEY (qa_id, chunk_id),
  KEY idx_qe_chunk (chunk_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci
  COMMENT='QA 与证据 chunk 的关联表';

-- -----------------------------------------------------------------------------
-- 7. 实验运行记录：保存消融/评测指标，便于答辩对比（可选写入）
-- -----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS experiment_runs (
  id          BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  run_id      VARCHAR(64)  NOT NULL,
  experiment  VARCHAR(64)  NOT NULL COMMENT '如 rq1_ablation / rq2_temporal / rq3_multi_expert',
  config      JSON         NULL,
  metrics     JSON         NULL,
  notes       VARCHAR(500) NOT NULL DEFAULT '',
  created_at  DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (id),
  UNIQUE KEY uk_exp_run_id (run_id),
  KEY idx_exp_name (experiment)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci
  COMMENT='实验运行记录';
