# OpenClaw RiskRAG 整体架构、详细设计与工作原理

## 一、五层解耦 + 三库分离架构

```mermaid
flowchart TB
    subgraph L1["1. 接入与编排层（OpenClaw 主体）"]
        UI["交互入口：OpenClaw TUI / Control UI / IM Channel"]
        GW["OpenClaw Gateway (127.0.0.1:18789)"]
        SK["业务规范层 Skill：risk-report-filler / risk-kb-authoring"]
        UI --> GW
        GW <--> SK
    end

    subgraph L2["2. 模型路由层（可选 Magpie 网关）"]
        MP["Magpie Router (OpenAI Compatible /v1)"]
        LLM["上游大模型池 + 自动容灾回退"]
        MP --> LLM
    end

    subgraph L3["3. 本地检索与计算层（mcp_server/）"]
        MCP["FastMCP Server (server.py · 6 Tools)"]
        ING["增量入库引擎 (ingest.py · SHA-256 Diff)"]
    end

    subgraph L4["4. 本地向量化与嵌入式存储层"]
        OL["本地 Ollama (127.0.0.1:11434 · bge-m3 1024维)"]
        DB["LanceDB 嵌入式库 (db_storage/)：regulations / policies / evidence"]
    end

    subgraph L5["5. 多源数据层与评估工作区"]
        KB["标准与证据源：knowledge_base + knowledge_base_telecom + templates"]
        IN["项目输入：projects/target_system_docs/"]
        OUT["报告输出：projects/output_reports/"]
    end

    GW <-->|"OpenAI Compatible API"| MP
    GW <-->|"MCP stdio (JSON-RPC)"| MCP
    MCP -->|"Query Embedding"| OL
    MCP <-->|"Hybrid Search (Vector + BM25 + RRF) + DASTC 评分"| DB
    KB -->|"分类路由 + 解析 YAML"| ING
    ING -->|"Document Embedding"| OL
    ING -->|"增量写入三表 + 重建 FTS"| DB
    SK -.->|"读取调研材料"| IN
    SK -.->|"回填生成评估报告"| OUT
```

---

## 二、LanceDB 三表隔离设计

| 表名 | 核心字段 | 职责与隔离策略 |
| --- | --- | --- |
| **`regulations`** | `check_id`, `domain`, `standard`, `status`, `category`, `sub_category`, `data_level`, `title`, `content`, `search_text`, `source_file`, `content_hash`, `updated_at`, `vector` | 合规检查项主表；支持多维元数据预过滤并默认屏蔽 `deprecated` 检查项 |
| **`policies`** | `chunk_id`, `policy_name`, `section`, `entity`, `content`, `search_text`, `source_file`, `content_hash`, `updated_at`, `vector` | 内部管理制度切块表；支持按制度名称与适用主体检索条款 |
| **`evidence`** | `evidence_id`, `title`, `entity`, `evidence_type`, `scope_boundary`, `content`, `search_text`, `source_file`, `content_hash`, `updated_at`, `vector` | 落地佐证库；默认仅检索当前评估主体与集团通用底座，严格隔离其他关联主体证据 |

- **中文 BM25 全文索引**：使用 LanceDB 原生 `base_tokenizer="ngram"`（`ngram_min_length=2`, `ngram_max_length=3`），无需外部中文词典即可同时精准命中中文术语与 `SEC-012` / `TC-LIFE-001` 等编号。
- **自适应向量索引**：单表 `< 256` 行直接执行精确向量检索，`>= 256` 行自动构建 `cosine` ANN 索引。

---

## 三、混合检索与 RRF 重排原理

在线检索同时执行 **bge-m3 稠密语义检索** 与 **2–3 字 n-gram BM25 词法检索**，并通过 **Reciprocal Rank Fusion (RRF)** 融合两路排名：

$$\text{RRF}(d) = \frac{1}{k + r_{\text{vec}}(d)} + \frac{1}{k + r_{\text{fts}}(d)}, \quad k = 60$$

其中 $r_{\text{vec}}(d)$ 与 $r_{\text{fts}}(d)$ 分别为文档 $d$ 在两路召回中的名次（从 1 开始），既保留了语义泛化能力，又确保编号与专有名词的高精确度。
