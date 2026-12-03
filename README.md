# OpenClaw RiskRAG — 本地私有化风险评估 RAG 知识库

基于 **OpenClaw + FastMCP + LanceDB + Ollama (`bge-m3`)** 构建的本地私有化数据安全与合规风险评估 RAG 知识库，支持**三库隔离（法规标准 / 内部制度 / 主体佐证）**、**中文混合检索（Vector + 2–3 字 n-gram BM25 + RRF 重排）**、**DASTC 风险量化评分**以及 **OpenClaw Skill 自动回填风险评估报告**。

## 核心特性

- **五层完全解耦**：知识库 Markdown 数据层、LanceDB 嵌入式存储层、FastMCP 本地检索层、OpenClaw Skill 业务规范层、大模型路由层（支持 Magpie 统一路由）相互隔离，增删改检查项或更换模型零影响主服务。
- **三表隔离架构**：
  - `regulations`：通用与行业合规检查项（已内置 246 份标准检查项，覆盖等保 2.0 三级、网安法、关基保护、电信领域数据安全规范等）。
  - `policies`：企业内部管理制度切块库，支持按主体与制度名过滤。
  - `evidence`：落地佐证材料库，内置**主体硬隔离**（防止跨主体/子公司证明混用）。
- **纯本地中文混合检索**：本地 Ollama `bge-m3`（1024 维）语义召回 + LanceDB 原生 2–3 字 n-gram BM25 全文检索 + `RRFReranker (K=60)` 融合排序，支持 `check_id` / `domain` / `data_level` 精确预过滤。
- **确定性合规评分与反幻觉填表**：内置 `calculate_dastc_score` 评分工具与 `risk-report-filler` Skill，缺佐证强制标注 `[待补充]`，杜绝编造合规数据。

## 项目目录结构

```text
openclaw-risk-rag/
├── knowledge_base/                  # 通用合规检查项（201 份，1 检查项 = 1 独立 .md）
├── knowledge_base_telecom/          # 电信领域数据安全专项检查项（45 份）
├── mcp_server/
│   ├── ingest.py                    # 全量 / SHA-256 增量入库脚本（支持三表分流）
│   ├── server.py                    # FastMCP 混合检索与 DASTC 评分服务（6 个工具）
│   ├── check_ingest_coverage.py     # 入库覆盖率核对脚本
│   └── check_ingest_freshness.py    # 索引新鲜度校验脚本
├── tools/
│   ├── export_checklist.py          # 风险评估检查表导出工具
│   └── extract_xlsx.py              # Excel 调研表解析工具
├── templates/
│   └── DASTC_电信领域数据安全风险评估报告模板.md
├── skills/
│   ├── risk-report-filler/SKILL.md  # OpenClaw 风险评估报告自动回填 Skill
│   └── risk-kb-authoring/SKILL.md   # 知识库检查项编写规范 Skill
├── config/
│   └── openclaw.mcp.example.json    # OpenClaw MCP 挂载配置示例
├── docs/
│   └── architecture.md              # 整体架构、详细设计与 RRF 工作原理
└── projects/
    ├── target_system_docs/          # 放入待评估系统调研材料（不入 Git）
    └── output_reports/              # 自动回填生成的评估报告（不入 Git）
```

## 快速部署（Windows 10 / macOS）

### 1. 创建虚拟环境并安装依赖

```powershell
python -m venv mcp_server\.venv
.\mcp_server\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

### 2. 部署本地 Ollama 与中文向量模型

```powershell
ollama pull bge-m3
ollama list
```

### 3. 执行首次建库（生成 `db_storage/`）

```powershell
.\mcp_server\.venv\Scripts\python.exe .\mcp_server\ingest.py
```

日常增删改 `knowledge_base/*.md` 后重新执行同一条命令即可自动增量同步（基于 SHA-256 内容哈希）。

### 4. 挂载到 OpenClaw 并启用 Skill

```powershell
openclaw mcp add risk-rag `
  --command "C:\RiskRAG\mcp_server\.venv\Scripts\python.exe" `
  --arg "C:\RiskRAG\mcp_server\server.py" `
  --env "PYTHONUTF8=1"

openclaw mcp doctor
openclaw mcp probe risk-rag
```

将 `skills/risk-report-filler/` 与 `skills/risk-kb-authoring/` 复制到 `~/.openclaw/workspace/skills/` 即可在 OpenClaw 对话中触发批量核查与自动填表。

## 暴露的 MCP 工具列表

| 工具名 | 作用 |
| --- | --- |
| `search_regulations` | 多维预过滤 + RRF 混合检索合规检查项（`regulations`） |
| `search_policies` | 检索内部数据安全管理制度条款（`policies`） |
| `search_evidence` | 带主体硬隔离的落地佐证检索（`evidence`） |
| `calculate_dastc_score` | DASTC 风险评估综合得分确定性计算 |
| `search_risk_standard` | 向后兼容检查项检索入口 |
| `list_risk_standards` | 列出全量有效检查项清单 |

## 架构与原理文档

详见 [docs/architecture.md](docs/architecture.md)。

## License

MIT
