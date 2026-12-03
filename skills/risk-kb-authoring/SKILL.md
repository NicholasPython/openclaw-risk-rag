---
name: risk-kb-authoring
description: 为 RiskRAG 知识库新增或更新风险检查项标准条目（等保要求或法律法规/行业标准）。按固定 Markdown 格式写入 knowledge_base 并执行增量入库，再用 MCP 检索验证；条目变更后可一键重导出检查表。
---

# RiskRAG 知识库条目编写与入库

## 适用场景
当需要为 RiskRAG 增加新的等保/合规检查项、从法律法规或行业标准转化检查项、或修订已有条目的判定标准与整改建议时，使用本 Skill。

## 目录与前置
- 知识库源目录：`C:\RiskRAG\knowledge_base\`（每条检查项一个 `.md` 文件）
- 向量库：`C:\RiskRAG\db_storage\risk_standards.lance`（LanceDB，bge-m3 向量 + FTS BM25 + RRF 混合检索）
- 法规原文留存目录：`C:\RiskRAG\laws\`（原始 docx/pdf 与提取出的 .txt）
- 入库脚本：`C:\RiskRAG\mcp_server\ingest.py`，用 `C:\RiskRAG\mcp_server\.venv\Scripts\python.exe` 执行
- 检查表导出脚本：`C:\RiskRAG\tools\export_checklist.py`（直接读 knowledge_base 生成检查表，无需逐条 MCP 调用）
- 嵌入模型依赖本地 Ollama 的 `bge-m3`；脚本会在 Ollama 未启动时自动拉起，端口 11434

## 条目编号约定
按安全域或依据来源分配前缀，编号在各前缀内连续：

| 前缀 | 安全域 / 依据 |
| --- | --- |
| `SEC-xxx` | 数据安全 |
| `SYS-xxx` | 安全计算环境 |
| `NET-xxx` | 安全通信网络 |
| `BND-xxx` | 安全区域边界 |
| `CTR-xxx` | 安全管理中心 |
| `PHY-xxx` | 安全物理环境 |
| `MGT-xxx` | 安全管理 |
| `CSL-xxx` | 《中华人民共和国网络安全法》 |
| `DSL-xxx` | 《中华人民共和国数据安全法》 |
| `REG-xxx` | 《中华人民共和国计算机信息系统安全保护条例》 |
| `NIC-xxx` | 《计算机信息网络国际联网安全保护管理办法》 |
| `CIC-xxx` | 《关键信息基础设施安全保护条例（征求意见稿）》 |
| `SCR-xxx` | 《网络安全审查办法》 |
| `GAS-xxx` | GA 1277.1 互联网交互式服务安全管理要求 |
| `TEL-xxx` | YD/T 3802 电信网和互联网数据安全通用要求 |
| `TAS-xxx` | YD/T 3956 电信领域数据安全评估规范 |
| `TKD-xxx` | YD/T 3867 电信领域重要数据识别指南 |
| `GRD-xxx` | GB/T 22240 网络安全等级保护定级指南 |
| `MIIT-xxx` | 工信部 OpenClaw("龙虾") 开源智能体安全风险防范函 |

文件名为 `<check_id>_<中文主题>.md`。写入前先用 `list_risk_standards` 查现有编号，避免重复。

## 文件格式（必须严格遵循）

```markdown
---
check_id: SEC-016
domain: 数据安全
standard: 等保2.0三级
---
### 检查项：<一句话问句形式的检查项标题>
- **判定标准**：<可核查的客观条件，含具体数值或机制要求>
- **常见风险点**：<2 个及以上真实易发风险点，分号分隔>
- **标准回答话术**：<含 [系统名称]、[X] 等占位符的核查结论句式>
- **整改建议**：<可落地的整改动作>
```

要求：
- YAML frontmatter 必须含 `check_id`、`domain`、`standard` 三个键。
- `domain` 始终填等保安全域（数据安全 / 安全计算环境 / 安全通信网络 / 安全区域边界 / 安全管理中心 / 安全物理环境 / 安全管理），让法规类与等保类条目能在同一安全域下并排呈现。
- `standard` 等保类填 `等保2.0三级`，法规类填带书名号的完整依据名称（版本、发布机关、生效状态一并写明）。
- 正文首行必须是 `### 检查项：` 开头的标题，解析器取该行作为 title。
- 四个字段名必须逐字为 `判定标准`、`常见风险点`、`标准回答话术`、`整改建议`。
- 判定标准要拆成可独立核查的要素（数量、周期、机制），便于报告阶段逐要素打勾。
- 占位符用方括号（`[系统名称]`、`[X]天`、`[KMS/密码机]`），供报告阶段用材料中的真实值替换。
- 文件编码 UTF-8 无 BOM。

## 法规与标准类条目的额外要求
- 先把原文提取为纯文本存到 `C:\RiskRAG\laws\`，原始文件一并留存，便于逐条核对。
  - docx 是 zip 包，正文在 `word/document.xml`：解压后把 `</w:p>` 换成换行、去掉标签、`html.unescape` 即可。
  - pdf 文本可由附件直接提取，或用 Python 解析后落盘。
  - 若 PDF 正文提取为乱码（字体子集映射缺失），**不得凭记忆编写条目**，只标注未纳入并说明原因。
- **先读原文再写条目**，条款号必须与原文一致。
- `判定标准` 字段开头写明依据与条款号，格式：`依据《X法》第N条第M款：<义务转述>。`
- 一条检查项对应一组可核查的义务；条款含多项独立义务时拆成多条，分别编号。
- 标注适用条件，例如关键信息基础设施专有义务要在判定标准或风险点中写明仅在认定为关基时适用。
- 法律责任条款（罚则）一般不单独建条目，而是作为对应义务条目「常见风险点」中的后果说明。
- 征求意见稿/送审稿/报批稿必须在 `standard` 中显式标注非现行有效。

## 执行步骤
1. **查重**：`list_risk_standards(domain)` 确认目标安全域下已有编号与标题。
2. **写文件**：按上述格式写入 `C:\RiskRAG\knowledge_base\`。
3. **入库**：`python.exe C:\RiskRAG\mcp_server\ingest.py`（默认增量 upsert，按 `content_hash` 判断新增/变更/删除；全量重建加 `--full`）。
   - 入库输出以 `[OK] Incremental ingest complete. Total rows in 'risk_standards': N` 为成功标志。
   - Windows PowerShell 会把 Python 的 stderr 警告（如 `DeprecatedWarning`）当成错误并返回退出码 1，只要末尾有 `[OK]` 即视为成功。
   - 少于 256 行时走精确向量检索加 FTS BM25，无需 ANN 索引，属正常。
4. **验证**：通过 MCP 工具确认，不要只看入库日志。
   - `list_risk_standards()` 检查总数与新条目是否可见。
   - `search_risk_standard(query="<业务口语描述>", top_k=3)` 确认语义检索命中正确条目，至少抽查 5 条。
   - `search_risk_standard(query="...", check_id="<新编号>")` 确认精确过滤能取到完整字段与正确的 standard。
5. **重导出检查表**：`python.exe C:\RiskRAG\tools\export_checklist.py "<输出文件名>.md"`，条目数变化后必须重新生成，避免同目录出现两份口径。

## 批量写入时的自检
批量写入大文件最容易出错的是 `standard` 字段串位（同一批里前缀用错依据）。写入后必须复核：
- 逐文件打印 frontmatter 的 `standard:` 行，确认与该条目的依据一致。
- 统计各 `standard` 的条目数，与预期分布比对（例如 TAS 15 条、TKD 8 条）。
发现串位时用定向替换只改 frontmatter 那一行（保留正文与 UTF-8 无 BOM），不要整篇重写。

## 注意
- 不要手改 LanceDB 数据文件，一切变更走 Markdown 加 `ingest.py`。
- 检索命中的判定标准、风险点、话术、整改建议必须原样引用到报告中，不得自行发挥替代知识库原文。
- 新增条目后同步更新 `MEMORY.md` 中知识库现状的条目数量与覆盖度描述。
